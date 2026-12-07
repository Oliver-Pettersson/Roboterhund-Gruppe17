"""Nicht-blockierende Haltungssteuerung fuer das Roboterhund-Modell in Webots."""

import json
from pathlib import Path
from typing import Dict, Optional, Sequence, Tuple

from pren_interfaces.msg import Posture

LEG_NAMES = ('vl', 'vr', 'hl', 'hr')
LEG_PARTS = ('oberschenkel', 'zwischenrad', 'unterschenkel', 'kurbel', 'koppel')
POSTURE_TARGETS = {
    Posture.STAND: (0.0, 0.0),
    Posture.SIT: (0.0, 1.0),
    Posture.LIE: (1.0, 1.0),
}
SERVO_STROKE_DURATION_S = 1.0
STAND_TOLERANCE = 0.02
DEFAULT_TABLE_PATH = Path(__file__).resolve().parent / 'hund_haltung.json'

KinematicsTable = Dict[str, Dict[str, Sequence[float]]]


def interpolate_series(values: Sequence[float], u: float) -> float:
    """Interpoliert linear in einer Gelenkwinkel-Tabelle fuer u in [0, 1]."""
    clamped = max(0.0, min(1.0, u))
    scaled = clamped * (len(values) - 1)
    index = min(len(values) - 2, int(scaled))
    fraction = scaled - index
    return float(values[index] + (values[index + 1] - values[index]) * fraction)


def load_kinematics_table(path: Path = DEFAULT_TABLE_PATH) -> KinematicsTable:
    """Laedt die Gelenkwinkel-Tabelle aus hund_haltung.json."""
    with path.open(encoding='utf-8') as handle:
        return json.load(handle)['gelenke']


class PostureController:
    """Interpoliert Vorder- und Hinterachse weich zur gewuenschten Koerperhaltung."""

    def __init__(self,
                 table: Optional[KinematicsTable] = None,
                 stroke_duration_s: float = SERVO_STROKE_DURATION_S):
        self._table = table if table is not None else load_kinematics_table()
        self._stroke_duration_s = stroke_duration_s
        self._current = (0.0, 0.0)
        self._start = (0.0, 0.0)
        self._target = (0.0, 0.0)
        self._elapsed_s = 0.0
        self._duration_s = 0.0

    @property
    def axes(self) -> Tuple[float, float]:
        """Aktuelle normierte Achsstellungen (vorne, hinten) in [0, 1]."""
        return self._current

    @property
    def is_standing(self) -> bool:
        """Melde, ob das Ziel STEHEN ist und alle Beine nahezu aufrecht stehen."""
        return self._target == (0.0, 0.0) and max(self._current) <= STAND_TOLERANCE

    @property
    def is_at_target(self) -> bool:
        """Melde, ob die Zielhaltung erreicht wurde."""
        return self._current == self._target

    def set_target(self, posture: int) -> None:
        """Setzt eine neue Zielhaltung (STAND, SIT oder LIE) fuer die Interpolation."""
        target = POSTURE_TARGETS.get(posture)
        if target is None or target == self._target:
            return
        self._start = self._current
        self._target = target
        self._elapsed_s = 0.0
        travel = max(abs(target[0] - self._start[0]), abs(target[1] - self._start[1]))
        self._duration_s = self._stroke_duration_s * travel

    def step(self, dt_s: float) -> Dict[str, float]:
        """Fuehrt einen Zeitschritt aus und liefert alle 20 Beingelenkwinkel in rad."""
        self._elapsed_s += max(0.0, dt_s)
        if self._duration_s <= 0.0 or self._elapsed_s >= self._duration_s:
            self._current = self._target
        else:
            t = self._elapsed_s / self._duration_s
            smooth = t * t * (3.0 - 2.0 * t)
            front = self._start[0] + (self._target[0] - self._start[0]) * smooth
            rear = self._start[1] + (self._target[1] - self._start[1]) * smooth
            self._current = (front, rear)
        return self.joint_positions()

    def joint_positions(self) -> Dict[str, float]:
        """Berechnet die 20 Gelenkwinkel in rad fuer die aktuelle Achsstellung."""
        front, rear = self._current
        positions: Dict[str, float] = {}
        for leg in LEG_NAMES:
            u = front if leg.startswith('v') else rear
            leg_table = self._table[leg]
            for part in LEG_PARTS:
                positions[f'{leg}_{part}'] = interpolate_series(leg_table[part], u)
        return positions

    def reset(self) -> Dict[str, float]:
        """Setzt den Regler sofort auf STEHEN zurueck und gibt die Gelenkwinkel zurueck."""
        self._current = (0.0, 0.0)
        self._start = (0.0, 0.0)
        self._target = (0.0, 0.0)
        self._elapsed_s = 0.0
        self._duration_s = 0.0
        return self.joint_positions()
