"""Offline operator authorization for a fixed-membership flight epoch."""

import argparse
import hashlib
import json
import math
import os
import sqlite3
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .flight.command_handler import unique_object


CLOCK_ALLOWANCE = 2
RECOVERY_GAP = 2 * CLOCK_ALLOWANCE + 10


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_object)


def public_key(value):
    return Ed25519PublicKey.from_public_bytes(bytes.fromhex(value))


def private_key(path):
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(Path(path).read_text(encoding="ascii").strip()))


def signature(key, value):
    return key.sign(canonical(value)).hex()


def verify(key, value, proof):
    try:
        key.verify(bytes.fromhex(proof), canonical(value))
    except (InvalidSignature, TypeError, ValueError) as exc:
        raise ValueError("Invalid signature") from exc


class Epoch:
    def __init__(self, envelope, operator_public):
        self.envelope = envelope
        self.data = envelope["epoch"]
        verify(operator_public, self.data, envelope["signature"])
        self.id = hashlib.sha256(canonical(self.data)).hexdigest()
        self.generation = self.data["generation"]
        self.start, self.end = self.data["start"], self.data["end"]
        self.peers = self.data["peers"]
        self.recovery = self.data.get("recovery")
        if (type(self.generation) is not int or self.generation < 1
                or not all(type(t) in (int, float) and math.isfinite(t) for t in (self.start, self.end))
                or not 20 <= self.end - self.start <= 3600 or type(self.peers) is not dict or not 1 <= len(self.peers) <= 4):
            raise ValueError("Invalid epoch bounds or membership")
        if (self.generation == 1) != (self.recovery is None):
            raise ValueError("Recovery evidence is required for every replacement epoch")
        self.keys = {name: public_key(peer["key"]) for name, peer in self.peers.items()}
        if len({peer["key"] for peer in self.peers.values()}) != len(self.peers):
            raise ValueError("Each peer requires its own key")
        if len({(peer["host"], peer["port"]) for peer in self.peers.values()}) != len(self.peers):
            raise ValueError("Each peer requires its own endpoint")
        for name, peer in self.peers.items():
            if not name or not isinstance(peer["host"], str) or not 1024 <= peer["port"] <= 65535:
                raise ValueError("Invalid peer name or UDP endpoint")

    def live(self, now):
        return self.start + CLOCK_ALLOWANCE <= now < self.end - CLOCK_ALLOWANCE


def certify(operator, peers, duration, now, previous=None, *, confirmed=(), plan_digest=None, unfinished=()):
    recovery = None
    if previous is not None:
        if now < previous.end + RECOVERY_GAP:
            raise ValueError("The previous epoch's cutoff and recovery gap must elapse")
        missing = set(previous.peers) - set(peers)
        if not missing or not set(peers) < set(previous.peers) or set(confirmed) != set(previous.peers):
            raise ValueError("Confirm all previous aircraft are grounded or clear and select a strict subset")
        if any(peers[name]["key"] != previous.peers[name]["key"] for name in peers):
            raise ValueError("Recovery cannot substitute a different identity")
        if not isinstance(plan_digest, str) or len(bytes.fromhex(plan_digest)) != 32 or not unfinished:
            raise ValueError("Specify the exact recovered plan digest and its unfinished strips")
        if len(set(unfinished)) != len(unfinished):
            raise ValueError("Unfinished strips must be unique")
        recovery = {"previous_epoch": previous.id, "previous_end": previous.end, "cleared": sorted(confirmed),
                    "plan_digest": plan_digest, "unfinished": sorted(unfinished)}
    data = {"generation": previous.generation + 1 if previous else 1, "start": now, "end": now + duration,
            "peers": peers, "recovery": recovery}
    return Epoch({"epoch": data, "signature": signature(operator, data)}, operator.public_key()).envelope


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    keygen = sub.add_parser("keygen")
    keygen.add_argument("path", type=Path)
    issue = sub.add_parser("issue")
    issue.add_argument("--operator-key", required=True)
    issue.add_argument("--peers", required=True)
    issue.add_argument("--seconds", type=int, default=900)
    issue.add_argument("--previous")
    issue.add_argument("--confirm-clear", nargs="+", default=[])
    issue.add_argument("--plan-digest")
    issue.add_argument("--unfinished", nargs="+", default=[])
    issue.add_argument("--output", type=Path, required=True)
    approve = sub.add_parser("approve")
    approve.add_argument("--operator-key", required=True)
    approve.add_argument("proposal", type=Path)
    approve.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "keygen":
        key = Ed25519PrivateKey.generate()
        descriptor = os.open(args.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="ascii") as file:
            file.write(key.private_bytes_raw().hex() + "\n")
        print(key.public_key().public_bytes_raw().hex())
        return
    key = private_key(args.operator_key)
    if args.command == "approve":
        proposal = read_json(args.proposal)
        if proposal.get("action") not in {"plan", "clear"}:
            raise ValueError("Only a displayed plan or clearance can be approved")
        with args.output.open("x", encoding="utf-8") as file:
            json.dump({"proposal": proposal, "signature": signature(key, proposal)}, file, indent=2)
        return
    previous = Epoch(read_json(args.previous), key.public_key()) if args.previous else None
    result = certify(key, read_json(args.peers), args.seconds, time.time(), previous,
                     confirmed=args.confirm_clear, plan_digest=args.plan_digest, unfinished=args.unfinished)
    # Retrying an interrupted write can reproduce the same certificate only.
    ledger = Path(args.operator_key).with_suffix(".epochs.sqlite")
    db = sqlite3.connect(ledger)
    try:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS issued (previous TEXT PRIMARY KEY, certificate TEXT NOT NULL)")
            parent = previous.id if previous else "genesis"
            row = db.execute("SELECT certificate FROM issued WHERE previous=?", (parent,)).fetchone()
            if row:
                old = json.loads(row[0])
                if any(old["epoch"][field] != result["epoch"][field] for field in ("generation", "peers", "recovery")):
                    raise ValueError("A different successor for this epoch has already been signed")
                result = old
            else:
                db.execute("INSERT INTO issued VALUES (?,?)", (parent, canonical(result).decode()))
        with args.output.open("x", encoding="utf-8") as file:
            json.dump(result, file, indent=2)
    finally:
        db.close()


if __name__ == "__main__":
    main()
