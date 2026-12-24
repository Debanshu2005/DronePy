"""Flight-controller contract shared by the simulator backends."""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .flight_manager import FlightSettings, Step, Telemetry


class FlightBackend(Protocol):
    telemetry: "Telemetry"
    heartbeat_enabled: bool

    def poll(self) -> None: ...
    def require_failsafes(self, settings: "FlightSettings") -> None: ...
    def command(self, step: "Step") -> bool: ...
    def close(self) -> None: ...
