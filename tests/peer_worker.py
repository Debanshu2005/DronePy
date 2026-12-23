"""Subprocess harness for the real UDP peer transport, with no aircraft connection."""

import asyncio
import json
import sys
from pathlib import Path

from dronepy.peer_consensus import PeerNetwork, Replica
from dronepy.peer_epoch import Epoch, private_key, public_key, read_json


async def main(node, root_arg):
    root = Path(root_arg)
    operator = public_key((root / "operator.pub").read_text())
    epoch = Epoch(read_json(root / "epoch.json"), operator)
    allowed = set(epoch.peers)
    jobs = set()

    def send(target, payload):
        if target in allowed:
            task = asyncio.create_task(network.send(target, payload))
            jobs.add(task)
            task.add_done_callback(jobs.discard)

    replica = Replica(node, epoch, root / f"{node}.sqlite", send)
    network = PeerNetwork(node, epoch, private_key(root / f"{node}.key"),
                          lambda sender, payload: replica.receive(sender, payload) if sender in allowed else None)
    await network.adapter.start()
    command = asyncio.create_task(asyncio.to_thread(sys.stdin.readline))
    try:
        print('RESULT "ready"', flush=True)
        while True:
            replica.tick()
            if command.done():
                line = command.result()
                if not line:
                    return
                data = json.loads(line)
                try:
                    if "allow" in data:
                        allowed.clear()
                        allowed.update(data["allow"])
                    if "propose" in data:
                        replica.propose({"action": data["propose"]})
                    result = {"role": replica.role, "term": replica.term, "commit": replica.commit,
                              "entries": [entry["command"]["action"] for entry in replica.committed]}
                except ValueError as exc:
                    result = {"error": str(exc)}
                print("RESULT " + json.dumps(result), flush=True)
                command = asyncio.create_task(asyncio.to_thread(sys.stdin.readline))
            await asyncio.sleep(0.03)
    finally:
        await network.adapter.stop()
        replica.close()


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
