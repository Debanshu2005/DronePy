import unittest

from dronepy.perception import CameraPose, SharedDetections, project_frame
from dronepy.vendor import droneswarm


class PerceptionTests(unittest.TestCase):
    def test_projection_requires_fresh_calibration(self):
        Detection = droneswarm("perception.types").Detection
        detection = Detection((310, 170, 330, 190), 0.9, "garbage")
        pose = CameraPose(12, 77, 10, 1)
        self.assertEqual(project_frame([detection], (360, 640, 3), pose, 2), [])
        result, = project_frame([detection], (360, 640, 3), pose, 1)
        self.assertAlmostEqual(result[2], 12)
        self.assertAlmostEqual(result[3], 77)

    def test_shared_observations_deduplicate_and_replay_is_ignored(self):
        shared = SharedDetections({"d1": "s1", "d2": "s2"})
        first = shared.message("d1", "s1", 1, 0, [("bag", 0.8, 12, 77, 10)])
        second = shared.message("d2", "s2", 1, 0, [("bag", 0.9, 12.000001, 77, 10)])
        self.assertEqual(shared.receive(first)[0]["association"], "new")
        self.assertEqual(shared.receive(second)[0]["association"], "matched")
        self.assertEqual(shared.receive(second), ())
        track, = shared.tracks
        self.assertEqual(track.drones, {"d1", "d2"})
        self.assertEqual(track.sightings, 2)
        with self.assertRaisesRegex(ValueError, "outside"):
            shared.receive(shared.message("d2", "old", 2, 0, []))

    def test_multiple_detections_from_same_frame_are_not_fused(self):
        shared = SharedDetections({"d1": "s1"})
        observations = [("bag", 0.8, 12, 77, 10), ("bag", 0.9, 12.000001, 77, 10)]
        shared.receive(shared.message("d1", "s1", 1, 0, observations))
        self.assertEqual(len(shared.tracks), 2)
