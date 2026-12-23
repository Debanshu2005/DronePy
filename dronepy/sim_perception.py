"""Optional AirSim camera worker. Flight supervision never waits for inference."""

import asyncio
import json
import time
from threading import Event, Lock, Thread

from .perception import CameraPose, GarbageDetector, SharedDetections, project_frame


class FleetPerception:
    def __init__(self, port, sessions):
        self.port = port
        self.sessions = sessions
        self.shared = SharedDetections(sessions)
        self.stop = Event()
        self.lock = Lock()
        self.error = None
        self.thread = Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        try:
            asyncio.run(self._capture())
        except Exception as exc:
            self.error = str(exc)

    async def _capture(self):
        import airsim
        import cv2
        import numpy as np

        from .flight.airsim_backend import local_client

        client = local_client(self.port)
        detector = GarbageDetector()
        frame = 0
        try:
            while not self.stop.is_set():
                for name, session in self.sessions.items():
                    if self.stop.is_set():
                        break
                    state = client.getMultirotorState(vehicle_name=name)
                    if state.landed_state == 0:
                        continue
                    gps = client.getGpsData(vehicle_name=name)
                    if not gps.is_valid or int(gps.gnss.fix_type) < 3:
                        continue
                    response, = client.simGetImages([airsim.ImageRequest("bottom_center", airsim.ImageType.Scene, False, True)],
                                                    vehicle_name=name)
                    if not response.image_data_uint8 or not response.time_stamp or not state.timestamp:
                        continue
                    raw = np.frombuffer(response.image_data_uint8, dtype=np.uint8)
                    image = cv2.imdecode(raw, cv2.IMREAD_COLOR)
                    if image is None:
                        continue
                    pitch, roll, yaw = airsim.to_eularian_angles(state.kinematics_estimated.orientation)
                    pose = CameraPose(state.gps_location.latitude, state.gps_location.longitude,
                                      -state.kinematics_estimated.position.z_val, state.timestamp / 1e9,
                                      roll_deg=roll * 180 / np.pi, pitch_deg=pitch * 180 / np.pi, yaw_deg=yaw * 180 / np.pi)
                    detections = await detector.detect(image)
                    frame += 1
                    timestamp = response.time_stamp / 1e9
                    observations = project_frame(detections, image.shape, pose, timestamp)
                    packet = self.shared.message(name, session, frame, timestamp, observations)
                    with self.lock:
                        self.shared.receive(packet)
                self.stop.wait(0.5)
        finally:
            detector.close()

    def summary(self):
        with self.lock:
            return json.dumps({"error": self.error, "tracks": [
                {"id": track.id, "label": track.label, "latitude": track.point.latitude,
                 "longitude": track.point.longitude, "drones": sorted(track.drones), "sightings": track.sightings}
                for track in self.shared.tracks
            ]}, indent=2)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=2)
