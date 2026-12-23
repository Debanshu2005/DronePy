# Authenticated peer fleet

Run one `dronepy.peer_fleet` process per simulator vehicle. Each peer has its own state journal, UDP endpoint, key, and simulator connection. The new entry point contains no central assignment authority. The older `dronepy.fleet` command is the centralized simulator console.

## Provision and start an epoch

Install the `peer` extra and the simulator extra you use. For ArduCopter, run `python -m pip install ".[peer,sitl]"`. Each vehicle needs its own loopback SITL TCP port. Keep the operator signing key and its issuance ledger together on the operator machine. Peers receive only the operator's public key. Give each peer its own private key and durable state path. Provisioned machines must have clocks synchronized to within two seconds of the operator clock. A detected wall-clock jump faults that peer's epoch.

```powershell
python -m dronepy.peer_epoch keygen operator.key | Set-Content -Encoding ascii operator.pub
python -m dronepy.peer_epoch keygen drone-1.key
python -m dronepy.peer_epoch keygen drone-2.key
```

Create a `peers.json` object keyed by vehicle name. Each entry contains `host`, `port`, and `key`, where `key` is the public key printed at generation. Use a different UDP port and public key for each process. The operator signs the fixed membership and time window once per epoch.

```powershell
python -m dronepy.peer_epoch issue --operator-key operator.key --peers peers.json --seconds 900 --output epoch.json
python -m dronepy.peer_fleet --node drone-1 --epoch epoch.json --operator-public operator.pub --peer-key drone-1.key --state drone-1.sqlite --places places.sitl.example.json --sitl-port 25763
```

Start the second peer with its own values after the signed window opens. Any peer can have a local model endpoint configured with `--slm-port`. Only the elected lead accepts `propose survey practice field`. The operator reviews the printed actions and exact proposal file, then signs that file. The operator signs the approved plan once and retains it for recovery.

```powershell
python -m dronepy.peer_epoch approve --operator-key operator.key drone-1.proposal.json first-approved.json
```

Enter `confirm first-approved.json` on the lead. Peers verify the operator signature, apply the same committed strip geometry, and use their own safety gate for launch, route, and landing. To clear a particular expired lease, enter `clear STRIP LEASE landed` or use `left_area`, review and sign the generated clearance file with the same `approve` command, then submit it with `confirm`. `status` shows the membership epoch, term, commit index, approved plan digest for recovery, and strip states.

## Replace a lost majority

1. Use `status` and the retained signed plan to identify unfinished strips. If completion was uncertain, treat the strip as unfinished.
2. Wait until the signed old epoch ends plus **14 seconds**, even if the old network appears dead. Physically verify all old participants are down or clear of the new flight area, including the survivors before restart. Record these confirmations in the issuance command. The operator's durable issuance ledger allows only one successor for a given old epoch.
3. Create `survivors.json` with only the remaining peers and use the `approval_digest` printed by the old fleet. Keep each survivor's same identity key.

```powershell
python -m dronepy.peer_epoch issue --operator-key operator.key --peers survivors.json --previous epoch.json --seconds 900 --confirm-clear drone-1 drone-2 --plan-digest APPROVAL_DIGEST --unfinished strip-2 --output recovered-epoch.json
```

4. Restart the survivors with `--epoch recovered-epoch.json` and their existing journal paths. The new lead enters `recover first-approved.json`. Review and sign its new proposal and confirm it as above. Peers verify the old approved plan digest and the exact retained strips. An old epoch cannot join the new membership or authorize work there.

## Why recovery remains safe across a partition

Inside an epoch, peers persist one vote per term and require a strict majority to commit. A worker flies only a committed lease and needs fresh, committed permits that answer its own session challenge. An isolated former lead may still consider itself the lead, but it cannot authorize another flight or extend a permit. A new term fences older permits. Lease reservations remain until completion or signed clearance after expiry. These rules assume trusted peers with unique identities and crash or partition faults.

Across epochs, every peer enforces the signed hard cutoff independently. An isolated peer does not need to receive a revocation. The new epoch starts after the old cutoff and recovery gap. The operator's separate physical clearance covers aircraft that may still be landing or no longer reachable after authorization expires. A peer rejects messages for another epoch and a survivor cannot roll its journal back to a previous epoch. The authentication uses per-peer Ed25519 signatures with recipient, epoch, freshness, and replay checks. The operator key signs both epochs and plan approvals.

The flight mode is simulator-only. Peer flight accepts a named survey and runs the exact approved strips. Lease allocation keeps disjoint horizontal recovery envelopes, and live position checks retain the 15 m horizontal and 5 m vertical conflict thresholds. AirSim operation remains unverified.
