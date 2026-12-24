"""Independent loopback SimpleFlight landing service for an AirSim flight session."""

import sys
from queue import Empty, Queue
from threading import Thread

from .airsim_backend import local_client, require_simpleflight


def monitor(pulses, recover, timeout=3):
    armed = False
    while True:
        try:
            packet = pulses.get(timeout=timeout)
        except Empty:
            if not armed:
                continue
            packet = None
        if packet is None:
            if armed:
                recover()
            return
        armed = packet == b"1"


def main(port, vehicle):
    client = local_client(int(port))
    require_simpleflight(client, vehicle)
    pulses = Queue()

    def receive():
        for packet in sys.stdin.buffer:
            pulses.put(packet.strip())
        pulses.put(None)

    def land():
        require_simpleflight(client, vehicle)
        client.enableApiControl(True, vehicle_name=vehicle)
        client.landAsync(vehicle_name=vehicle).join()
        if client.getMultirotorState(vehicle_name=vehicle).landed_state == 0:
            client.armDisarm(False, vehicle_name=vehicle)

    Thread(target=receive, daemon=True).start()
    print("ready", flush=True)
    monitor(pulses, land)


if __name__ == "__main__":
    main(*sys.argv[1:])
