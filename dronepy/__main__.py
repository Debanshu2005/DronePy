from __future__ import annotations

import argparse
import json

from .planner.interfaces import NullPlanner
from .runtime import DroneRuntime
from .schemas import MissionRequest


def main() -> None:
    parser = argparse.ArgumentParser(description="DronePy runtime scaffold")
    parser.add_argument("request", nargs="?", help="Mission request text")
    parser.add_argument("--config", default="config.json", help="Path to the DronePy config file")
    parser.add_argument("--dry-run", action="store_true", help="Plan and safety-check without execution")
    parser.add_argument("--sitl-port", type=int, help="Enable Stage 1 flight via a local ArduCopter SITL TCP port")
    parser.add_argument("--places", help="Saved-places JSON file for the Stage 1 SITL runtime")
    parser.add_argument(
        "--planner-only",
        action="store_true",
        help="Run only the planner with a config-derived mock profile",
    )
    args = parser.parse_args()

    if args.sitl_port is not None:
        if not args.places or args.dry_run or args.planner_only:
            parser.error("--sitl-port requires --places and cannot be combined with --dry-run or --planner-only")
        from .flight.cli import run_sitl
        from .flight.command_handler import FlightRejected

        try:
            run_sitl(args.sitl_port, args.places, args.request)
        except (FlightRejected, OSError, ImportError) as exc:
            parser.exit(1, f"SITL: {exc}\n")
        except KeyboardInterrupt:
            return
        return
    if args.places:
        parser.error("--places requires --sitl-port")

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
