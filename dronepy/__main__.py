from __future__ import annotations

import argparse
import json
import sys

from .planner.interfaces import NullPlanner
from .runtime import DroneRuntime
from .schemas import MissionRequest


def main() -> None:
    if sys.argv[1:2] == ["tui"]:
        try:
            from .tui import run_tui
        except ModuleNotFoundError as exc:
            if exc.name != "textual":
                raise
            raise SystemExit('Install the terminal interface with python -m pip install ".[tui]"') from exc
        run_tui(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(description="DronePy runtime scaffold")
    parser.add_argument("request", nargs="?", help="Mission request text")
    parser.add_argument("--config", default="config.json", help="Path to the DronePy config file")
    parser.add_argument("--dry-run", action="store_true", help="Plan and safety-check without execution")
    parser.add_argument("--flight-config", help="JSON file selecting an explicit simulator backend")
    parser.add_argument("--sitl-port", type=int, help="Enable Stage 1 flight via a local ArduCopter SITL TCP port")
    parser.add_argument("--airsim-port", type=int, help="Enable flight via a local AirSim TCP port")
    parser.add_argument("--vehicle", help="Named AirSim SimpleFlight vehicle")
    parser.add_argument("--slm-port", type=int, help="Local llama.cpp server port for function-call planning")
    parser.add_argument("--places", help="Saved-places JSON file for the Stage 1 SITL runtime")
    parser.add_argument("--web-preview-dir", help="Save simulator flight previews as local HTML in this directory")
    parser.add_argument(
        "--planner-only",
        action="store_true",
        help="Run only the planner with a config-derived mock profile",
    )
    args = parser.parse_args()

    if args.flight_config is not None:
        if (args.sitl_port is not None or args.airsim_port is not None or args.vehicle or args.places
                or args.slm_port is not None or args.dry_run or args.planner_only):
            parser.error("--flight-config supplies all simulator options and requires flight mode")
        from .flight.cli import run_configured
        from .flight.command_handler import FlightRejected
        from .flight.simulator_config import SimulatorConfig

        try:
            run_configured(SimulatorConfig.load(args.flight_config), args.request, web_preview_dir=args.web_preview_dir)
        except (FlightRejected, OSError, ImportError) as exc:
            parser.exit(1, f"SITL: {exc}\n")
        except KeyboardInterrupt:
            return
        return

    if args.sitl_port is not None or args.airsim_port is not None:
        if not args.places or args.dry_run or args.planner_only:
            parser.error("A simulator requires --places and excludes --dry-run and --planner-only")
        if args.airsim_port is not None and (args.sitl_port is not None or not args.vehicle):
            parser.error("--airsim-port requires --vehicle and excludes --sitl-port")
        if args.airsim_port is None and args.vehicle:
            parser.error("--vehicle requires --airsim-port")
        if args.slm_port is not None and not 1024 <= args.slm_port <= 65535:
            parser.error("--slm-port must be between 1024 and 65535")
        from .flight.cli import run_airsim, run_sitl
        from .flight.command_handler import FlightRejected

        try:
            if args.airsim_port is not None:
                run_airsim(args.airsim_port, args.vehicle, args.places, args.request, args.slm_port,
                           web_preview_dir=args.web_preview_dir)
            else:
                run_sitl(args.sitl_port, args.places, args.request, args.slm_port, web_preview_dir=args.web_preview_dir)
        except (FlightRejected, OSError, ImportError) as exc:
            parser.exit(1, f"SITL: {exc}\n")
        except KeyboardInterrupt:
            return
        return
    if args.places or args.vehicle or args.slm_port is not None or args.web_preview_dir is not None:
        parser.error("--places, --vehicle, --slm-port and --web-preview-dir require a simulator")

    runtime = DroneRuntime(planner=NullPlanner(), config_path=args.config)
    if args.request:
        result = (
            runtime.preview_instruction(args.request)
            if args.planner_only
            else runtime.run_instruction(args.request, dry_run=args.dry_run)
        )
        print(json.dumps(result, indent=2, sort_keys=True))
        return

    while True:
        try:
            instruction = input("dronepy> ").strip()
        except EOFError:
            break
        if not instruction:
            continue
        result = (
            runtime.preview_instruction(instruction)
            if args.planner_only
            else runtime.run_instruction(instruction, dry_run=args.dry_run)
        )
        print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
