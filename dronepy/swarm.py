"""Local swarm authority, route reservations and interoperable plan messages."""

import hashlib
import json
import math
import time
from dataclasses import asdict, dataclass
from enum import StrEnum

from .flight.command_handler import FlightRejected, FunctionCall
from .flight.flight_manager import Area, Point
from .vendor import droneswarm, has_quorum, membership_view


HORIZONTAL_M = 15.0
VERTICAL_M = 5.0
POSITION_MAX_AGE_S = 2.0
RECOVERY_MARGIN_S = 5.0


class AssignmentError(ValueError):
    pass


class StripState(StrEnum):
    READY = "READY"
    LEASED = "LEASED"
    ACTIVE = "ACTIVE"
    RECOVERING = "RECOVERING"
    UNRESOLVED = "UNRESOLVED"
    DONE = "DONE"


@dataclass(frozen=True)
class Position:
    point: Point
    altitude_m: float


@dataclass(frozen=True)
class Strip:
    name: str
    entry: Point
    exit: Point
    altitude_m: float


@dataclass(frozen=True)
class SurveyPlan:
    members: tuple[str, ...]
    strips: tuple[Strip, ...]

    @classmethod
    def split(cls, area, members, altitude_m):
        members = tuple(sorted(set(members)))
        if not members or not math.isfinite(altitude_m) or not 2 <= altitude_m <= 120:
            raise AssignmentError("A survey needs named vehicles and a valid altitude")
        height = area.southwest.distance(Point(area.northeast.latitude, area.southwest.longitude))
        route = Area(area.southwest, area.northeast, min(area.spacing_m, height / (len(members) + 0.5))).route()
        return cls(members, tuple(Strip(f"strip-{index}", entry, exit, altitude_m)
                                  for index, (entry, exit) in enumerate(zip(route[::2], route[1::2]), 1)))

    def serialize(self):
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"), allow_nan=False)

    @property
    def plan_id(self):
        return hashlib.sha256(self.serialize().encode()).hexdigest()


@dataclass(frozen=True)
class Lease:
    number: int
    term: int
    worker: str
    session: str
    strip: str
    expires_at: float
    return_by: float
    route: tuple[Position, ...]


@dataclass
class StripRecord:
    strip: Strip
    state: StripState = StripState.READY
    lease: Lease | None = None


@dataclass(frozen=True)
class Peer:
    session: str
    position: Position
    home: Point
    battery: float
    heard: float


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _point_segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    squared = dx * dx + dy * dy
    fraction = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / squared)) if squared else 0
    return math.hypot(p[0] - a[0] - fraction * dx, p[1] - a[1] - fraction * dy)


def _segment_distance(a, b, c, d):
    if _cross(a, b, c) * _cross(a, b, d) < 0 and _cross(c, d, a) * _cross(c, d, b) < 0:
        return 0.0
    return min(_point_segment(a, c, d), _point_segment(b, c, d), _point_segment(c, a, b), _point_segment(d, a, b))


def routes_separated(first, second):
    """Reserve every segment, including climbs and recovery, until clearance."""
    offset = droneswarm("core.formation_manager").global_offset_local_m
    origin = first[0].point

    def project(route):
        return [(offset(origin.latitude, origin.longitude, p.point.latitude, p.point.longitude), p.altitude_m) for p in route]

    first, second = project(first), project(second)
    for (a, za), (b, zb) in zip(first, first[1:]):
        for (c, zc), (d, zd) in zip(second, second[1:]):
            vertical_gap = max(min(za, zb) - max(zc, zd), min(zc, zd) - max(za, zb))
            if vertical_gap < VERTICAL_M and _segment_distance(a, b, c, d) < HORIZONTAL_M:
                return False
    return True


def recovery_envelopes_separated(first, second):
    """Keep launch, strip and straight emergency return in disjoint envelopes."""
    offset = droneswarm("core.formation_manager").global_offset_local_m
    origin = first[0].point

    def bounds(route):
        north, east = zip(*(offset(origin.latitude, origin.longitude, item.point.latitude, item.point.longitude)
                            for item in route))
        return (min(north), max(north)), (min(east), max(east))

    gaps = [max(0, low1 - high2, low2 - high1)
            for (low1, high1), (low2, high2) in zip(bounds(first), bounds(second))]
    return math.hypot(*gaps) >= HORIZONTAL_M + 2


def strip_route(position, strip):
    climb = Position(position.point, strip.altitude_m)
    entry, exit = Position(strip.entry, strip.altitude_m), Position(strip.exit, strip.altitude_m)
    return (position, climb, entry, exit, Position(strip.exit, 0), exit, climb,
            entry, climb, Position(position.point, 0))


class SwarmAuthority:
    """One trusted local authority stores terms and leases outside the lead worker.

    Workers can submit heartbeats and do not have access to the operator channel.
    A caller supplies mutually reachable components from its simulator transport.
    No new leases can be granted if this authority is unavailable.
    """

    def __init__(self, plan, clock=time.monotonic):
        self.plan = plan
        self.clock = clock
        self.peers = {}
        self.retired_sessions = set()
        self.acks = set()
        self.records = {strip.name: StripRecord(strip) for strip in plan.strips}
        self.term = 0
        self.leader = None
        self.lease_number = 0
        self.components = (frozenset(plan.members),)
        self.operator_log = []
        self.serializer = droneswarm("shared.communication.serializers").JsonSerializer()
        self.protocol = droneswarm("shared.protocol.messages")
        self._membership = droneswarm("core.coordination.membership")

    def connect(self, node, session):
        if node not in self.plan.members or not session or (node, session) in self.retired_sessions:
            raise AssignmentError("Unknown or retired swarm session")
        old = self.peers.pop(node, None)
        if old is not None and old.session != session:
            self.retired_sessions.add((node, old.session))
            self.acks.discard((node, old.session))
        self.peers[node] = (old if old is not None and old.session == session else
                            Peer(session, Position(Point(0, 0), 0), Point(0, 0), 0, -math.inf))
        self.refresh()
        return self.serializer.serialize(self.protocol.MissionUploadMessage(
            sender_id="authority", target_id=node, timestamp=time.time(), mission_id=self.plan.plan_id,
            mission_json=self.plan.serialize(),
        ))

    def acknowledge(self, node, session, payload):
        self._session(node, session)
        msg = self.serializer.deserialize(payload)
        if (not isinstance(msg, self.protocol.MissionUploadMessage) or msg.target_id != node
                or msg.mission_id != self.plan.plan_id or msg.mission_json != self.plan.serialize()):
            raise AssignmentError("Peer did not receive the approved plan")
        self.acks.add((node, session))

    def _session(self, node, session):
        if node not in self.peers or self.peers[node].session != session:
            raise AssignmentError("Unknown or superseded swarm session")

    def heartbeat(self, node, session, position, home, battery):
        self._session(node, session)
        if not 0 <= battery <= 100 or not math.isfinite(position.altitude_m) or any(
            not -90 <= point.latitude <= 90 or not -180 <= point.longitude <= 180 for point in (position.point, home)
        ):
            raise AssignmentError("Invalid peer telemetry")
        self.peers[node] = Peer(session, position, home, battery, self.clock())

    def set_partition(self, components):
        groups = tuple(frozenset(group) for group in components)
        if set().union(*groups) != set(self.plan.members) or sum(map(len, groups)) != len(self.plan.members):
            raise AssignmentError("Partition must describe every member exactly once")
        self.components = groups
        self.refresh()

    def _live_group(self, node):
        group = next(group for group in self.components if node in group)
        now = self.clock()
        return {name for name in group if name in self.peers and now - self.peers[name].heard <= POSITION_MAX_AGE_S
                and (name, self.peers[name].session) in self.acks}

    def _eligible(self, node):
        live = self._live_group(node)
        if node not in live:
            return False
        view = membership_view({}, self.clock)
        for peer in live - {node}:
            view.nodes[peer] = self._membership.MemberNode(peer, self.clock)
        return has_quorum(node, self.plan.members, view)

    def refresh(self):
        for record in self.records.values():
            if record.state in {StripState.LEASED, StripState.ACTIVE, StripState.RECOVERING} and self.clock() >= record.lease.expires_at:
                record.state = StripState.UNRESOLVED
        if self.leader and self._eligible(self.leader[0]) and self.peers[self.leader[0]].session == self.leader[1]:
            return self.leader
        node = next((name for name in self.plan.members if self._eligible(name)), None)
        leader = (node, self.peers[node].session) if node is not None else None
        if leader != self.leader:
            self.term += 1
            self.leader = leader
        return leader

    @staticmethod
    def _route(peer, strip):
        return strip_route(peer.position, strip)

    def assign(self, leader, session, term, *, flight_seconds=60, percent_per_m=0.04, reserve=20):
        self.refresh()
        if (leader, session) != self.leader or term != self.term:
            raise AssignmentError("Current majority lead and term required")
        if not math.isfinite(flight_seconds) or flight_seconds <= RECOVERY_MARGIN_S:
            raise AssignmentError("Assignment duration must leave a recovery margin")
        reserved = [record.lease for record in self.records.values() if record.lease is not None]
        busy = {lease.worker for lease in reserved}
        candidates = self._live_group(leader) - busy
        taken = []
        for record in self.records.values():
            if record.state != StripState.READY:
                continue
            bids = []
            for worker in candidates:
                peer = self.peers[worker]
                route = self._route(peer, record.strip)
                distance = sum(a.point.distance(b.point) for a, b in zip(route, route[1:]))
                energy = (distance + record.strip.exit.distance(peer.home)) * percent_per_m
                if peer.battery >= reserve + energy and all(recovery_envelopes_separated(route, lease.route) for lease in reserved):
                    bid = self.protocol.TaskBidMessage(sender_id=worker, target_id=leader, timestamp=time.time(),
                                                       task_id=record.strip.name, bid_value=energy + (100 - peer.battery))
                    bids.append((bid.bid_value, worker, route))
            if not bids:
                continue
            _, worker, route = min(bids)
            self.lease_number += 1
            expires = self.clock() + flight_seconds
            lease = Lease(self.lease_number, term, worker, self.peers[worker].session, record.strip.name, expires,
                          expires - RECOVERY_MARGIN_S, route)
            record.lease = lease
            record.state = StripState.LEASED
            reserved.append(lease)
            taken.append(lease)
            candidates.remove(worker)
        return tuple(taken)

    def can_fly(self, lease, *, activate=True):
        self.refresh()
        record = self.records[lease.strip]
        if record.lease != lease or record.state not in {StripState.LEASED, StripState.ACTIVE}:
            return False
        if (self.leader is None or self.clock() >= lease.return_by
                or lease.worker not in self._live_group(self.leader[0])
                or self.peers[lease.worker].session != lease.session):
            record.state = StripState.RECOVERING
            return False
        if activate:
            record.state = StripState.ACTIVE
        return True

    def complete(self, lease):
        self.refresh()
        record = self.records[lease.strip]
        self._session(lease.worker, lease.session)
        peer = self.peers[lease.worker]
        if (record.lease != lease or record.state != StripState.ACTIVE or self.clock() >= lease.expires_at
                or self.clock() - peer.heard > POSITION_MAX_AGE_S or peer.position.altitude_m > 0.5
                or peer.position.point.distance(record.strip.exit) > 2):
            raise AssignmentError("Completion requires the active worker to land at the strip exit")
        record.state, record.lease = StripState.DONE, None

    def operator_clear(self, strip, number, disposition):
        self.refresh()
        record = self.records[strip]
        if (record.state != StripState.UNRESOLVED or record.lease.number != number
                or disposition not in {"landed", "left_area"}):
            raise AssignmentError("Operator clearance requires an expired matching lease and a disposition")
        self.operator_log.append((self.clock(), strip, number, disposition))
        record.state, record.lease = StripState.READY, None

    def withdraw_unstarted(self, lease):
        self.refresh()
        record = self.records[lease.strip]
        if record.lease == lease and record.state == StripState.LEASED:
            record.state, record.lease = StripState.READY, None

    def stop_active(self, lease):
        record = self.records[lease.strip]
        if record.lease == lease and record.state in {StripState.LEASED, StripState.ACTIVE}:
            record.state = StripState.RECOVERING


def monitor_positions(positions):
    """Use DroneSwarm's collision evaluator and retain direct simulation distances."""
    protocol = droneswarm("shared.protocol.messages")
    avoidance = droneswarm("core.collision_avoidance")
    config = droneswarm("shared.config.models").CollisionAvoidanceConfig(
        min_horizontal_distance=HORIZONTAL_M, min_vertical_distance=VERTICAL_M,
        warning_distance=HORIZONTAL_M, ground_altitude_m=0.0,
    )
    evaluator = avoidance.StandardCollisionAvoidance(config)
    telemetry = {name: protocol.TelemetryData(latitude=p.point.latitude, longitude=p.point.longitude,
                                              altitude=p.altitude_m, gps_valid=True, flight_mode="GUIDED")
                 for name, p in positions.items()}
    metrics = []
    for index, (name, first) in enumerate(positions.items()):
        for other, second in tuple(positions.items())[index+1:]:
            horizontal = first.point.distance(second.point)
            vertical = abs(first.altitude_m - second.altitude_m)
            threat = evaluator.evaluate_threats(telemetry[name], {other: telemetry[other]})[0]
            metrics.append((name, other, horizontal, vertical, threat))
    return metrics


class SwarmFlight:
    """A worker executes only an approved lease through the single-drone gate."""

    def __init__(self, authority, manager, node, session):
        self.authority = authority
        self.manager = manager
        self.node = node
        self.session = session
        self.lease = None

    def preview(self, lease):
        if (lease.worker, lease.session) != (self.node, self.session) or not self.authority.can_fly(lease, activate=False):
            raise AssignmentError("Worker has no current lease")
        strip = self.authority.records[lease.strip].strip
        entry_id, exit_id = f"{self.authority.plan.plan_id[:12]}:{strip.name}:entry", f"{self.authority.plan.plan_id[:12]}:{strip.name}:exit"
        self.manager.settings.places.update({entry_id: strip.entry, exit_id: strip.exit})
        calls = (FunctionCall("takeoff", strip.altitude_m), FunctionCall("goto_place", entry_id),
                 FunctionCall("goto_place", exit_id), FunctionCall("land"))
        plan = self.manager.prepare(calls)
        if plan.home.distance(lease.route[0].point) > 1:
            raise FlightRejected("Current launch position differs from the reserved corridor")
        return plan

    def start(self, lease, approved_plan):
        current = self.preview(lease)
        if (self.lease is not None or current.steps != approved_plan.steps
                or current.home.distance(approved_plan.home) > 1 or not self.authority.can_fly(lease)):
            raise AssignmentError("Confirm the current strip preview")
        self.manager.start(approved_plan)
        self.lease = lease

    def tick(self):
        if self.lease is not None and not self.authority.can_fly(self.lease):
            self.lease = None
            self.manager.interrupt("land")
        self.manager.tick()
        if self.lease and not self.manager.active and not self.manager.watching:
            self.authority.complete(self.lease)
            self.lease = None
