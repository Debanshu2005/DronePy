"""Evaluate the vendored detector on recorded images, without running AirSim."""

import argparse
import asyncio
import json
from pathlib import Path

from dronepy.perception import CameraPose, GarbageDetector, SharedDetections, project_frame
from dronepy.vendor import DRONESWARM_ROOT, droneswarm


GOLDEN = DRONESWARM_ROOT / "assets" / "perception" / "golden"


def association_examples():
    offsets = droneswarm("perception.geolocate").meters_to_lat_lon
    examples = []
    for title, distance, same_item in (("same_item_20cm_drift", 0.2, True),
                                       ("distinct_items_2m_apart", 2.0, False),
                                       ("distinct_items_40cm_apart", 0.4, False),
                                       ("same_item_1.3m_pose_error", 1.3, True)):
        fusion = SharedDetections({"a": "a1", "b": "b1"})
        lat, lon = offsets(0, distance, 12.0, 77.0)
        fusion.receive(fusion.message("a", "a1", 1, 1, [("garbage", 0.90, 12.0, 77.0, 10)]))
        fusion.receive(fusion.message("b", "b1", 1, 1, [("garbage", 0.85, lat, lon, 10)]))
        same_track = len(fusion.tracks) == 1
        outcome = "correct" if same_item == same_track else "false match" if same_track else "missed match"
        examples.append({"case": title, "distance_m": distance, "tracks": len(fusion.tracks), "outcome": outcome})
    return examples


async def run(output):
    import cv2
    import numpy as np

    manifest = json.loads((GOLDEN / "manifest.json").read_text(encoding="utf-8"))
    detector = GarbageDetector(confidence=manifest["confidence"])
    images = []
    try:
        for entry in manifest["frames"]:
            name = entry["file"]
            image = cv2.imread(str(GOLDEN / name))
            detections = await detector.detect(image)
            present = name != "airsim_empty_shadow.jpg"
            outcome = "correct" if present == bool(detections) else "false positive" if detections else "miss"
            images.append({"file": name, "garbage_present": present, "detections": len(detections), "outcome": outcome,
                           "max_raw_confidence": detector.source.last_timing["max_raw_conf"]})

        # A controlled second view of the recorded image. Shift its pixels and
        # calibrate the matching lateral camera move using the upstream projector.
        image = cv2.imread(str(GOLDEN / "uavvaste_2.jpg"))
        shift_px = 12
        height, width = image.shape[:2]
        transformed = cv2.warpAffine(image, np.float32([[1, 0, shift_px], [0, 1, 0]]), (width, height))
        project = droneswarm("perception.geolocate").pixel_to_lat_lon
        first_center = project(width / 2, height / 2, width, height, 90, 90, 0, 0, 0, 10, 0, 12, 77)
        second_center = project(width / 2 + shift_px, height / 2, width, height, 90, 90, 0, 0, 0, 10, 0, 12, 77)
        pose_a = CameraPose(12, 77, 10, 100)
        pose_b = CameraPose(12 + first_center[0] - second_center[0], 77 + first_center[1] - second_center[1], 10, 100)
        first, second = await detector.detect(image), await detector.detect(transformed)
        # Select the same labeled instance by translated box center. This test
        # checks cross-view association, independently of other objects in the frame.
        target = max(first, key=lambda item: item.confidence)
        center = ((target.bbox_xyxy[0] + target.bbox_xyxy[2]) / 2 + shift_px,
                  (target.bbox_xyxy[1] + target.bbox_xyxy[3]) / 2)
        matches = [item for item in second if item.label == target.label]
        def box_distance(item):
            return ((item.bbox_xyxy[0] + item.bbox_xyxy[2]) / 2 - center[0]) ** 2 + ((item.bbox_xyxy[1] + item.bbox_xyxy[3]) / 2 - center[1]) ** 2
        nearest = min(matches, key=box_distance, default=None)
        fusion = SharedDetections({"drone-1": "a1", "drone-2": "a2"})
        for drone, session, frame, pose, detections in (("drone-1", "a1", image, pose_a, [target]),
                                                        ("drone-2", "a2", transformed, pose_b,
                                                         [nearest] if nearest is not None and box_distance(nearest) <= 25**2 else [])):
            observations = project_frame(detections, frame.shape, pose, 100)
            fusion.receive(fusion.message(drone, session, 1, 100, observations))
        view_result = {"image": "uavvaste_2.jpg", "pixel_shift": shift_px, "tracks": len(fusion.tracks),
                       "drone_counts": [len(track.drones) for track in fusion.tracks], "events": fusion.matches}
    finally:
        detector.close()

    report = {"confidence_threshold": manifest["confidence"], "recorded_images": images,
              "projected_two_view_case": view_result, "known_identity_associations": association_examples()}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if view_result["drone_counts"] != [2]:
        raise AssertionError("The same recorded item did not fuse across both calibrated views")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(run(parser.parse_args().output))
