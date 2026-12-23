"""Load DroneOS from the pinned subtree without putting it on sys.path."""

import importlib
import importlib.util
import sys
import threading
from pathlib import Path


DRONESWARM_ROOT = Path(__file__).resolve().parents[1] / "third_party" / "DroneSwarm"
_PACKAGE = DRONESWARM_ROOT / "DroneOS" / "__init__.py"
_LOCK = threading.RLock()


def droneswarm(module):
    with _LOCK:
        package = sys.modules.get("DroneOS")
        if package is None:
            if not _PACKAGE.is_file():
                raise ImportError(f"DroneSwarm subtree missing: {_PACKAGE}")
            spec = importlib.util.spec_from_file_location("DroneOS", _PACKAGE)
            package = importlib.util.module_from_spec(spec)
            sys.modules["DroneOS"] = package
            try:
                spec.loader.exec_module(package)
            except BaseException:
                sys.modules.pop("DroneOS", None)
                raise
        elif getattr(package, "__file__", None) is None or Path(package.__file__).resolve() != _PACKAGE:
            raise ImportError("Another DroneOS checkout is already loaded in this process")
        return importlib.import_module(f"DroneOS.{module}")


def membership_view(config, clock):
    return droneswarm("core.coordination.membership").MembershipView(config, clock=clock)


def has_quorum(node, members, view):
    quorum = droneswarm("core.coordination.quorum")
    return quorum.compute_quorum(node, dict.fromkeys(members), view, True) is quorum.QuorumState.QUORUM
