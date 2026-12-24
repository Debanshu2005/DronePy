"""Explicit simulator selection with a shared flight-controller interface."""

import json
from dataclasses import dataclass
from pathlib import Path

from .command_handler import FlightRejected, unique_object


@dataclass(frozen=True)
class SimulatorConfig:
    backend: str
    port: int
    places: Path
    vehicle: str | None = None
    slm_port: int | None = None
    px4_listener: Path | None = None

    @classmethod
    def load(cls, path):
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
            if type(data) is not dict or data.keys() - {"backend", "port", "places", "vehicle", "slm_port", "px4_listener"}:
                raise FlightRejected("Unknown simulator configuration field")
            backend, port, places = data["backend"], data["port"], data["places"]
            vehicle, slm_port = data.get("vehicle"), data.get("slm_port")
            if backend not in ("ardupilot", "px4", "airsim"):
                raise FlightRejected("Select an explicit simulator backend: ardupilot, px4, or airsim")
            if type(port) is not int or not 1024 <= port <= 65535:
                raise FlightRejected("Expected a loopback simulator port from 1024 to 65535")
            if not isinstance(places, str) or not places.strip():
                raise FlightRejected("Expected a saved-places file")
            if backend == "airsim":
                if not isinstance(vehicle, str) or not vehicle.strip():
                    raise FlightRejected("AirSim requires an explicit vehicle name")
            elif vehicle is not None:
                raise FlightRejected("Vehicle names are supported only for AirSim")
            listener = data.get("px4_listener")
            if backend == "px4":
                if not isinstance(listener, str) or not listener.strip():
                    raise FlightRejected("PX4 requires the local SITL build's px4_listener path")
                listener = path.parent / listener
            elif listener is not None:
                raise FlightRejected("px4_listener is supported only for PX4")
            if slm_port is not None and (type(slm_port) is not int or not 1024 <= slm_port <= 65535):
                raise FlightRejected("Expected a loopback model port from 1024 to 65535")
            return cls(backend, port, path.parent / places, vehicle, slm_port, listener)
        except (OSError, ValueError, KeyError) as exc:
            raise FlightRejected(f"Invalid simulator configuration: {exc}") from exc

    def connect(self):
        if self.backend == "ardupilot":
            from .arducopter import ArduCopterSITL

            return ArduCopterSITL(self.port)
        if self.backend == "airsim":
            from .airsim_backend import AirSimSITL

            return AirSimSITL(self.port, self.vehicle)
        if self.backend == "px4":
            from .px4 import PX4SITL

            return PX4SITL(self.port, self.px4_listener)
        raise FlightRejected("Select an explicit simulator backend")
