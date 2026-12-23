"""Manual one-peer production CLI smoke test against a local ArduCopter binary."""

import argparse
import json
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from dronepy.peer_epoch import certify, signature
from tests.sitl_flight import PARAMETERS, PLACES, ROOT


def smoke(binary, port):
    with tempfile.TemporaryDirectory(prefix="dronepy-peer-sitl-") as temporary:
        root = Path(temporary)
        operator, peer = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("127.0.0.1", 0))
            udp_port = sock.getsockname()[1]
        node = "drone-1"
        manifest = {node: {"host": "127.0.0.1", "port": udp_port, "key": peer.public_key().public_bytes_raw().hex()}}
        (root / "epoch.json").write_text(json.dumps(certify(operator, manifest, 240, time.time() - 5)), encoding="utf-8")
        (root / "operator.pub").write_text(operator.public_key().public_bytes_raw().hex(), encoding="ascii")
        (root / "peer.key").write_text(peer.private_bytes_raw().hex(), encoding="ascii")
        sim_args = [str(binary), "--base-port", str(port), "--irlock-port", str(port + 5), "--model", "quad", "--home",
                    "-35.363261,149.165230,584,0", "--defaults", str(PARAMETERS), "--serial0", f"tcp:{port}"]
        log = root / "sim.log"
        with log.open("w", encoding="utf-8") as file, subprocess.Popen(sim_args, cwd=root, stdout=file,
                                                                       stderr=subprocess.STDOUT) as sim:
            try:
                time.sleep(2)
                args = [sys.executable, "-u", "-B", "-m", "dronepy.peer_fleet", "--node", node,
                        "--epoch", str(root / "epoch.json"), "--operator-public", str(root / "operator.pub"),
                        "--peer-key", str(root / "peer.key"), "--state", str(root / "peer.sqlite"),
                        "--places", str(PLACES), "--sitl-port", str(port)]
                with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True) as process:
                    try:
                        pilot(process, root, operator)
                    finally:
                        if process.poll() is None:
                            process.kill()
            except BaseException:
                print(log.read_text(encoding="utf-8", errors="replace")[-3000:])
                raise
            finally:
                if sim.poll() is None:
                    sim.terminate()


def pilot(process, root, operator):
    output = Queue()

    def read():
        for line in process.stdout:
            output.put(line)
        output.put(None)

    def send(command):
        process.stdin.write(command + "\n")
        process.stdin.flush()

    def observe(timeout, expected):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                line = output.get(timeout=0.2)
            except Empty:
                continue
            if line is None:
                raise AssertionError("Peer CLI exited early")
            print(line.rstrip(), flush=True)
            if expected in line:
                return
        raise AssertionError(f"Peer output did not show {expected}")

    Thread(target=read, daemon=True).start()
    observe(45, "UdpNetworkAdapter started")
    time.sleep(2)
    send("propose survey practice field")
    observe(12, "Review the exact plan")
    proposal = json.loads((root / "peer.proposal.json").read_text(encoding="utf-8"))
    approval = root / "approval.json"
    approval.write_text(json.dumps({"proposal": proposal, "signature": signature(operator, proposal)}), encoding="utf-8")
    send(f"confirm {approval}")
    observe(12, "Submitted operator approval")
    count = len(proposal["plan"]["strips"])
    for _ in range(count):
        observe(90, "Flight plan complete")
    for _ in range(15):
        send("status")
        try:
            observe(1, '"done": ' + json.dumps(sorted(strip["name"] for strip in proposal["plan"]["strips"])))
            break
        except AssertionError:
            pass
    else:
        raise AssertionError("Not all strips were committed as complete")
    send("quit")
    if process.wait(6):
        raise AssertionError("Peer CLI exit failed")
    print(f"PEER SITL PASS: operator-approved plan, {count} strips committed complete", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--port", type=int, default=29003)
    options = parser.parse_args()
    smoke(options.binary.resolve(), options.port)
