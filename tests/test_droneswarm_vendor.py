import unittest
from pathlib import Path

from dronepy.vendor import DRONESWARM_ROOT, droneswarm, has_quorum, membership_view


class DroneSwarmVendorTests(unittest.TestCase):
    def test_subtree_import_and_unmodified_majority(self):
        module = droneswarm("core.coordination.quorum")
        self.assertTrue(Path(module.__file__).is_relative_to(DRONESWARM_ROOT))
        view = membership_view({}, lambda: 0)
        self.assertTrue(has_quorum("first", ("first",), view))
        self.assertFalse(has_quorum("first", ("first", "second"), view))
        view.update_from_peer("second", 0, 100, None, None, None)
        self.assertTrue(has_quorum("first", ("first", "second"), view))
