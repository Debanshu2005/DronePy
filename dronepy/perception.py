"""DroneSwarm ONNX detection, calibrated projection and team track fusion."""

import math
from dataclasses import dataclass, field

from .flight.flight_manager import Point
from .vendor import DRONESWARM_ROOT, droneswarm


@dataclass(frozen=True)
class CameraPose:
    latitude: float
    longitude: float
    height_agl_m: float
    captured_at: float
    hfov_deg: float = 90.0
    mount_pitch_deg: float = 90.0
    roll_deg: float = 0.0
    pitch_deg: float = 0.0
    yaw_deg: float = 0.0


class GarbageDetector:
    def __init__(self, confidence=0.55):
        detector = droneswarm("perception.detector").GarbageDetector
        self.source = detector(weights_path=str(DRONESWARM_ROOT / "models" / "garbage.onnx"),
                               confidence=confidence, device="cpu")
        if not self.source.load():
            status = self.source.get_status()
            self.source.close()
            raise RuntimeError(f"DroneSwarm detector failed to load: {status}")

    async def detect(self, image):
        if image is None or len(image.shape) != 3 or image.shape[2] != 3:
            raise ValueError("Expected a readable BGR frame")
        observations = await self.source.detect(image)
        status, detail = self.source.get_status()
        if status != "OK":
            raise RuntimeError(f"DroneSwarm detection failed: {detail}")
        return observations

    def close(self):
        self.source.close()


def project_frame(detections, image_shape, pose, frame_timestamp):
    """Return no shared coordinates for missing, stale or invalid calibration."""
    if pose is None:
        return []
    if (not all(math.isfinite(value) for value in (pose.latitude, pose.longitude, pose.height_agl_m, pose.captured_at,
                                                   pose.hfov_deg, pose.mount_pitch_deg, pose.roll_deg, pose.pitch_deg,
                                                   pose.yaw_deg, frame_timestamp))
            or not -85 <= pose.latitude <= 85 or not -180 <= pose.longitude <= 180
            or not 0 < pose.height_agl_m <= 120 or not 1 <= pose.hfov_deg < 170
            or abs(pose.captured_at - frame_timestamp) > 0.25):
        return []
    height, width = image_shape[:2]
    project = droneswarm("perception.geolocate").pixel_to_lat_lon
    projected = []
    for detection in detections:
        x0, y0, x1, y1 = detection.bbox_xyxy
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height and 0 <= detection.confidence <= 1):
            continue
        coordinates = project((x0 + x1) / 2, (y0 + y1) / 2, width, height, pose.hfov_deg, pose.mount_pitch_deg,
                              pose.roll_deg, pose.pitch_deg, pose.yaw_deg, pose.height_agl_m, 0,
                              pose.latitude, pose.longitude)
        if coordinates is not None:
            lat, lon, agl = coordinates
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                projected.append((detection.label, detection.confidence, lat, lon, agl))
    return projected


@dataclass
class SharedTrack:
    id: str
    label: str
    anchor: Point
    point: Point
    confidence: float
    sightings: int = 1
    drones: set[str] = field(default_factory=set)


class SharedDetections:
    """Session-scoped, one-to-one association of georeferenced ground objects."""

    def __init__(self, sessions, radius_m=0.85, ambiguity_m=0.25):
        if not 0 < ambiguity_m < radius_m <= 5:
            raise ValueError("Invalid detection association thresholds")
        self.sessions = dict(sessions)
        self.radius_m = radius_m
        self.ambiguity_m = ambiguity_m
        self.serializer = droneswarm("shared.communication.serializers").JsonSerializer()
        self.protocol = droneswarm("shared.protocol.messages")
        self.tracks = []
        self.frames = {}
        self.matches = []

    def message(self, drone, session, frame_id, frame_timestamp, projected):
        return self.serializer.serialize(self.protocol.DetectionMessage(
            sender_id=drone, timestamp=frame_timestamp, frame_id=frame_id, drone_session_id=session,
            detections=[self.protocol.DetectionItem(id=str(index), label=label, confidence=confidence,
                                                    lat=latitude, lon=longitude, altitude_agl=agl, hits=1, status="new")
                        for index, (label, confidence, latitude, longitude, agl) in enumerate(projected)],
        ))

    def receive(self, payload):
        if len(payload) > 65536:
            raise ValueError("Oversized detection message")
        message = self.serializer.deserialize(payload)
        if not isinstance(message, self.protocol.DetectionMessage):
            raise ValueError("Expected a DroneSwarm detection message")
        drone, session = message.sender_id, message.drone_session_id
        if not session or self.sessions.get(drone) != session or not math.isfinite(message.timestamp):
            raise ValueError("Detection sender is outside the current run")
        key = (drone, session)
        if message.frame_id <= self.frames.get(key, -1):
            return ()
        if any(not item.label or not 0 <= item.confidence <= 1 or not -90 <= item.lat <= 90
               or not -180 <= item.lon <= 180 for item in message.detections):
            raise ValueError("Invalid projected detection")
        self.frames[key] = message.frame_id
        available = {track.id: track for track in self.tracks}
        events = []
        for item in sorted(message.detections, key=lambda item: (-item.confidence, item.id)):
            point = Point(item.lat, item.lon)
            candidates = sorted((point.distance(track.point), track.id) for track in available.values()
                                if item.label == track.label and point.distance(track.anchor) <= self.radius_m
                                and point.distance(track.point) <= self.radius_m)
            if candidates and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] >= self.ambiguity_m):
                distance, track_id = candidates[0]
                track = available.pop(track_id)
                count = track.sightings
                track.point = Point((track.point.latitude * count + point.latitude) / (count + 1),
                                    (track.point.longitude * count + point.longitude) / (count + 1))
                track.confidence = max(track.confidence, item.confidence)
                track.sightings += 1
                track.drones.add(drone)
                status = "matched"
            else:
                track = SharedTrack(f"item-{len(self.tracks) + 1}", item.label, point, point, item.confidence, drones={drone})
                self.tracks.append(track)
                status = "ambiguous" if candidates else "new"
                distance = None
            event = {"drone": drone, "frame": message.frame_id, "box_id": item.id, "track": track.id,
                     "association": status, "distance_m": distance}
            self.matches.append(event)
            events.append(event)
        return tuple(events)
