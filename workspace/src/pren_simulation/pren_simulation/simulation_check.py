"""
Automatischer Abnahmetest gegen die laufende Simulation.

Spielt alle Befehle ueber /pren/dog_command ein (Quelle "gui") und prueft die Reaktion:
    * SITZ, PLATZ, AUF aendern die Haltung, BRAV gibt ein Lob-Signal, HIER faehrt 0,5 m.
    * SUCH: Knochen finden, genau einmal bellen, zurueck ins Startfeld, dort sitzen und
      den Abschlusston geben (MISSION_COMPLETE), Dauer messen.
    * Waehrend SUCH werden andere Befehle ignoriert.
Die Suche wird mehrmals mit jeweils neu platziertem Knochen wiederholt.

Aufruf (Simulation muss laufen):
    ros2 run pren_simulation simulation_check --ros-args -p search_runs:=5
Exit-Code 0 = alles bestanden.
"""

from dataclasses import dataclass
import math
import sys
import time
from typing import Callable, Dict, List

from nav_msgs.msg import Odometry
from pren_interfaces.msg import DogCommand, DogSignal, Posture, RobotState
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from sensor_msgs.msg import JointState
from std_msgs.msg import Empty

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)


@dataclass
class CheckResult:
    """Ergebnis einer einzelnen Pruefung."""

    name: str
    passed: bool
    detail: str = ''


class SimulationCheck(Node):
    """Sendet Befehle und beobachtet Zustand, Haltung, Signale und Position."""

    def __init__(self):
        super().__init__('simulation_check')
        self.declare_parameter('search_runs', 3)
        self.declare_parameter('search_timeout_s', 90.0)
        self._command_pub = self.create_publisher(DogCommand, '/pren/dog_command', 10)
        self._reset_pub = self.create_publisher(Empty, '/pren/reset', 10)
        self.state = RobotState()
        self.posture = None
        self.signals: List[int] = []
        self.position = (math.nan, math.nan)
        self.yaw = math.nan
        self.joints: Dict[str, float] = {}
        self.create_subscription(RobotState, '/pren/robot_state', self._on_state, 10)
        self.create_subscription(Posture, '/pren/posture', self._on_posture, LATCHED)
        self.create_subscription(DogSignal, '/pren/dog_signal', self._on_signal, 10)
        self.create_subscription(Odometry, '/odom', self._on_odometry, 10)
        self.create_subscription(JointState, '/joint_states', self._on_joints, 10)
        self.results: List[CheckResult] = []

    # ------------------------------------------------------------ Hilfen

    def _on_state(self, msg):
        self.state = msg

    def _on_posture(self, msg):
        self.posture = msg.posture

    def _on_signal(self, msg):
        self.signals.append(msg.signal)

    def _on_odometry(self, msg):
        self.position = (msg.pose.pose.position.x, msg.pose.pose.position.y)
        ori = msg.pose.pose.orientation
        self.yaw = 2.0 * math.atan2(ori.z, ori.w)

    def _on_joints(self, msg):
        self.joints = dict(zip(msg.name, msg.position))

    def _joints_match(self, targets: Dict[str, float], tol: float = 0.08) -> bool:
        for name, expected in targets.items():
            actual = self.joints.get(name)
            if actual is None or abs(actual - expected) > tol:
                return False
        return True

    def _is_upright_at_start(self) -> bool:
        yaw_err = math.atan2(math.sin(self.yaw - math.pi), math.cos(self.yaw - math.pi))
        return math.hypot(*self.position) < 0.10 and abs(yaw_err) < 0.35

    def wait_until(self, condition: Callable[[], bool], timeout_s: float) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            rclpy.spin_once(self, timeout_sec=0.05)
            if condition():
                return True
        return False

    def wait(self, seconds: float) -> None:
        self.wait_until(lambda: False, seconds)

    def send(self, command: int) -> None:
        self._command_pub.publish(
            DogCommand(command=command, source=DogCommand.SOURCE_GUI, confidence=1.0))

    def record(self, name: str, passed: bool, detail: str = '') -> None:
        self.results.append(CheckResult(name, passed, detail))
        mark = 'OK  ' if passed else 'FEHL'
        self.get_logger().info(f'[{mark}] {name} {detail}')

    def reset_world(self) -> bool:
        self._reset_pub.publish(Empty())
        self.wait(2.0)
        return self.wait_until(lambda: self.state.state == 'STANDING'
                               and math.hypot(*self.position) < 0.1, 10.0)

    # ----------------------------------------------------------- Pruefungen

    def check_connection(self) -> bool:
        connected = self.wait_until(lambda: self.state.state != ''
                                    and not math.isnan(self.position[0]), 30.0)
        self.record('Verbindung zu Verhalten und Simulation', connected)
        return connected

    def check_postures(self) -> None:
        cases = (
            ('SITZ', DogCommand.SITZ, Posture.SIT, 'SITTING', {
                'vl_oberschenkel': 0.0,
                'hl_oberschenkel': -0.592,
                'hl_kurbel': 2.932,
                'hl_koppel': -3.140,
            }),
            ('PLATZ', DogCommand.PLATZ, Posture.LIE, 'LYING', {
                'vl_oberschenkel': -0.592,
                'hl_oberschenkel': -0.592,
                'hl_kurbel': 2.932,
                'hl_koppel': -3.140,
            }),
            ('AUF', DogCommand.AUF, Posture.STAND, 'STANDING', {
                'vl_oberschenkel': 0.0,
                'hl_oberschenkel': 0.0,
                'hl_kurbel': 0.0,
                'hl_koppel': 0.0,
            }),
        )
        for name, command, posture, state, targets in cases:
            self.send(command)
            ok = self.wait_until(
                lambda p=posture, s=state, t=targets: (
                    self.posture == p
                    and self.state.state == s
                    and self._joints_match(t)
                ),
                3.5,
            )
            if ok and name == 'SITZ':
                self.wait(1.5)
                ok = self._joints_match(targets) and self._is_upright_at_start()
            detail = (f'(vl={self.joints.get("vl_oberschenkel", math.nan):.3f}, '
                      f'hl={self.joints.get("hl_oberschenkel", math.nan):.3f}, '
                      f'koppel={self.joints.get("hl_koppel", math.nan):.3f})')
            self.record(f'{name} -> Haltung {state}', ok, detail)

    def check_praise(self) -> None:
        self.signals.clear()
        self.send(DogCommand.BRAV)
        min_tail = 0.0
        max_tail = 0.0
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            rclpy.spin_once(self, timeout_sec=0.02)
            tail = self.joints.get('schwanz_servo', 0.0)
            min_tail = min(min_tail, tail)
            max_tail = max(max_tail, tail)
            if DogSignal.PRAISE in self.signals and min_tail < -0.35 and max_tail > 0.35:
                break
        ok = DogSignal.PRAISE in self.signals and min_tail < -0.35 and max_tail > 0.35
        self.record('BRAV -> Lob-Signal', ok, f'(schwanz [{min_tail:.2f}, {max_tail:.2f}] rad)')

    def check_come_here(self) -> None:
        start = self.position
        self.send(DogCommand.HIER)
        self.wait_until(lambda: self.state.state == 'COMING', 2.0)
        finished = self.wait_until(lambda: self.state.state == 'STANDING', 10.0)
        travelled = math.dist(start, self.position)
        self.record('HIER -> faehrt auf Person zu', finished and 0.35 <= travelled <= 0.7,
                    f'({travelled:.2f} m)')

    def check_search(self, run: int) -> None:
        self.signals.clear()
        started = time.monotonic()
        self.send(DogCommand.SUCH)
        busy = self.wait_until(lambda: self.state.busy, 3.0)

        # Waehrend der Suche muss SITZ ignoriert werden.
        self.wait(2.0)
        self.send(DogCommand.SITZ)
        self.wait(0.5)
        locked = self.state.busy and self.state.state == 'SEARCHING'

        timeout = self.get_parameter('search_timeout_s').value
        done = self.wait_until(lambda: DogSignal.MISSION_COMPLETE in self.signals, timeout)
        duration = time.monotonic() - started
        barks = self.signals.count(DogSignal.BARK)
        # Ende sitzend mit Ton (Anforderung 5.8), danach keine Sperre mehr.
        sitting = self.wait_until(
            lambda: (self.posture == Posture.SIT
                     and self.state.state == 'SITTING'
                     and not self.state.busy
                     and self._joints_match({'vl_oberschenkel': 0.0, 'hl_oberschenkel': -0.592})),
            3.5,
        )
        x, y = self.position
        yaw_err = math.atan2(math.sin(self.yaw - math.pi), math.cos(self.yaw - math.pi))
        in_box = (abs(x) <= 0.07 and abs(y) <= 0.025
                  and abs(yaw_err) <= math.radians(6.0))
        finals = self.signals.count(DogSignal.MISSION_COMPLETE)
        self.record(f'SUCH Lauf {run}',
                    busy and locked and done and barks == 1 and in_box and sitting
                    and finals == 1,
                    f'({duration:.1f} s, {barks}x gebellt, pos=({x:+.3f},{y:+.3f}) m, '
                    f'yaw_err={math.degrees(yaw_err):+.1f} deg, '
                    f'{"sitzt" if sitting else "sitzt NICHT"}, {finals}x Abschlusston, '
                    f'Sperre {"aktiv" if locked else "FEHLT"})')

    def run_all(self) -> bool:
        if not self.check_connection():
            return False
        self.reset_world()
        self.check_postures()
        self.check_praise()
        self.check_come_here()
        for run in range(1, self.get_parameter('search_runs').value + 1):
            if run > 1:
                self.reset_world()
            self.check_search(run)
        passed = sum(result.passed for result in self.results)
        self.get_logger().info(f'Ergebnis: {passed}/{len(self.results)} Pruefungen bestanden.')
        return passed == len(self.results)


def main(args=None):
    """Fuehrt alle Pruefungen aus. Exit-Code 0, wenn alle bestanden sind."""
    rclpy.init(args=args)
    node = SimulationCheck()
    try:
        success = node.run_all()
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()
