import json
import subprocess
import sys
import unittest
from dataclasses import asdict

from dronepy.flight.flight_manager import Area, Point
from dronepy.fleet import Fleet
from dronepy.swarm import (AssignmentError, Position, StripState, SurveyPlan, SwarmAuthority,
                           monitor_positions, routes_separated)


_SIMULATED_WORKER = """
import json
import sys

for line in sys.stdin:
    lease = json.loads(line)
    entry, exit = lease['route'][2:4]
    point = {axis: (entry['point'][axis] + exit['point'][axis]) / 2 for axis in ('latitude', 'longitude')}
    print(json.dumps({'lease': lease['number'], 'position': point, 'altitude_m': entry['altitude_m']}), flush=True)
"""


class SwarmTests(unittest.TestCase):
    def setup_swarm(self, number):
        self.now = 0.0
        self.members = tuple(f"d{i}" for i in range(number))
        self.plan = SurveyPlan.split(Area(Point(0.001, 0.0002), Point(0.003, 0.0006), 45), self.members, 10)
        self.authority = SwarmAuthority(self.plan, lambda: self.now)
        self.sessions = {node: f"{node}-boot1" for node in self.members}
        for index, node in enumerate(self.members):
            self.connect(node)
            self.beat(node, Point(0.0011 + index * 0.0005, 0.0001))
        self.authority.refresh()

    def connect(self, node):
        session = self.sessions[node]
        payload = self.authority.connect(node, session)
        envelope = self.authority.serializer.deserialize(payload)
        self.assertEqual(envelope.mission_json, self.plan.serialize())
        self.authority.acknowledge(node, session, payload)

    def beat(self, node, point=None, altitude=0, battery=90):
        point = point or self.authority.peers[node].position.point
        self.authority.heartbeat(node, self.sessions[node], Position(point, altitude), point, battery)

    def assign(self):
        node, session = self.authority.leader
        return self.authority.assign(node, session, self.authority.term, flight_seconds=10)

    def start_simulated_worker(self, lease):
        process = subprocess.Popen([sys.executable, "-u", "-c", _SIMULATED_WORKER],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.stdin.close)

        def stop():
            if process.poll() is None:
                process.kill()
                process.wait(5)

        self.addCleanup(stop)
        self.assertTrue(self.authority.can_fly(lease))
        process.stdin.write(json.dumps(asdict(lease)) + "\n")
        process.stdin.flush()
        state = json.loads(process.stdout.readline())
        self.assertEqual(state["lease"], lease.number)
        self.assertGreater(state["altitude_m"], 0)
        point = Point(**state["position"])
        home = self.authority.peers[lease.worker].home
        self.authority.heartbeat(lease.worker, self.sessions[lease.worker], Position(point, state["altitude_m"]), home, 85)
        return process

    def test_solo_takes_all_strips_and_keeps_one_immutable_plan(self):
        self.setup_swarm(1)
        self.assertGreater(len(self.plan.strips), len(self.members))
        for strip in self.plan.strips:
            lease, = self.assign()
            self.assertEqual((lease.worker, lease.strip), ("d0", strip.name))
            self.assertTrue(self.authority.can_fly(lease))
            self.beat("d0", strip.exit)
            self.authority.complete(lease)
        self.assertTrue(all(record.state == StripState.DONE for record in self.authority.records.values()))

    def test_two_worker_process_loss_requires_clearance_and_does_not_break_quorum(self):
        self.setup_swarm(2)
        leases = self.assign()
        lost = next(lease for lease in leases if lease.worker == "d1")
        worker = self.start_simulated_worker(lost)
        try:
            worker.kill()
            self.assertIsNotNone(worker.wait(5))
            self.now = 3
            self.beat("d0")
            self.assertFalse(self.authority.can_fly(lost))
            self.assertIsNone(self.authority.leader)
            with self.assertRaisesRegex(AssignmentError, "majority"):
                self.authority.assign("d0", self.sessions["d0"], self.authority.term)
            with self.assertRaisesRegex(AssignmentError, "expired"):
                self.authority.operator_clear(lost.strip, lost.number, "landed")
            self.now = 11
            self.beat("d0")
            self.authority.refresh()
            self.assertEqual(self.authority.records[lost.strip].state, StripState.UNRESOLVED)
            self.authority.operator_clear(lost.strip, lost.number, "landed")
            self.assertEqual(self.authority.records[lost.strip].state, StripState.READY)
            self.assertIsNone(self.authority.leader)
            print("SWARM 2: killed airborne worker; expired lease required operator clearance; survivor remained isolated")
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait(5)

    def test_four_lead_loss_partition_rejoin_and_lost_strip_reassignment(self):
        self.setup_swarm(4)
        original_term = self.authority.term
        leases = self.assign()
        self.assertGreaterEqual(len(leases), 2)
        lost = next(lease for lease in leases if lease.worker == "d0")
        worker = self.start_simulated_worker(lost)
        try:
            worker.kill()
            self.assertIsNotNone(worker.wait(5))
            self.now = 3
            for node in self.members[1:]:
                self.beat(node)
            self.assertEqual(self.authority.refresh()[0], "d1")
            self.assertFalse(self.authority.can_fly(lost))
            self.authority.set_partition(({"d0", "d1"}, {"d2", "d3"}))
            self.assertIsNone(self.authority.leader)
            self.authority.set_partition((self.members,))
            self.assertEqual(self.authority.refresh()[0], "d1")
            self.assertFalse(self.authority.can_fly(lost))
            self.now = 11
            for node in self.members[1:]:
                self.beat(node)
            self.authority.refresh()
            self.assertEqual(self.authority.records[lost.strip].state, StripState.UNRESOLVED)
            self.assertNotIn(lost.strip, {lease.strip for lease in self.assign()})
            self.sessions["d0"] = "d0-boot2"
            self.connect("d0")
            self.beat("d0")
            with self.assertRaisesRegex(AssignmentError, "majority"):
                self.authority.assign("d0", "d0-boot1", original_term)
            with self.assertRaisesRegex(AssignmentError, "superseded"):
                self.authority.heartbeat("d0", "d0-boot1", lost.route[0], lost.route[0].point, 90)
            self.authority.operator_clear(lost.strip, lost.number, "left_area")
            self.assertIn(lost.strip, {lease.strip for lease in self.assign()})
            self.assertEqual(self.authority.refresh()[0], "d1")
            print("SWARM 4: killed airborne lead, elected replacement, lost quorum in partition, fenced old term on rejoin, reassigned with clearance")
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait(5)

    def test_four_simulated_positions_and_crossing_reservations(self):
        self.setup_swarm(4)
        leases = self.assign()
        self.assertGreaterEqual(len(leases), 2)
        for index, first in enumerate(leases):
            for second in leases[index + 1:]:
                self.assertTrue(routes_separated(first.route, second.route))
        for lease in leases:
            self.start_simulated_worker(lease)
        positions = {lease.worker: self.authority.peers[lease.worker].position for lease in leases}
        metrics = monitor_positions(positions)
        self.assertTrue(metrics)
        for left, right, horizontal, vertical, threat in metrics:
            self.assertTrue(horizontal >= 15 or vertical >= 5)
            self.assertEqual(threat, "NORMAL")
            print(f"SWARM positions {left}/{right}: horizontal={horizontal:.2f} m, vertical={vertical:.2f} m")
        a, b = Position(Point(0, 0), 8), Position(Point(0, 0.001), 8)
        c, d = Position(Point(-0.001, 0.0005), 8), Position(Point(0.001, 0.0005), 8)
        self.assertFalse(routes_separated((a, b), (c, d)))
        self.assertTrue(routes_separated((a, b), (Position(c.point, 15), Position(d.point, 15))))
        observed = monitor_positions({"a": Position(Point(0, 0.0005), 8), "b": Position(Point(0, 0.0005), 9)})
        self.assertEqual(observed[0][-1], "EMERGENCY")
        print("SWARM limits: crossing at 0 m vertical rejected; crossing at 7 m accepted; vertical gap 1 m at same point triggered EMERGENCY")

    def test_fleet_preview_confirms_each_worker_through_flight_gate(self):
        from dronepy.flight.flight_manager import FlightSettings
        from tests.test_flight_stage1 import MockAdapter

        adapter = MockAdapter()
        settings = FlightSettings.load("places.sitl.example.json")
        fleet = Fleet({"d0": adapter}, settings, "practice field", clock=lambda: adapter.now, report=lambda _: None)
        fleet.tick()
        (lease, preview), = fleet.survey('{"calls":[{"name":"survey_area","arguments":{"area":"practice field"}}]}')
        self.assertEqual(adapter.commands, [])
        self.assertEqual(preview.calls[-1].name, "land")
        fleet.confirm(lease.number)
        self.assertEqual([step.action for step in adapter.commands], ["guided"])
        fleet.emergency("land")
        self.assertEqual(adapter.commands[-1].action, "land")
        self.assertEqual(fleet.authority.records[lease.strip].state, StripState.RECOVERING)
