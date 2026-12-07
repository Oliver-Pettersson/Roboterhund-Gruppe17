"""Haltungsantrieb des Roboterhunds in Webots.

Im echten Roboter dreht ein Servo pro Achse die Kurbel um psi = 0..168 Grad; Kurbel, Koppel, Oberschenkel,
Zwischenrad und Unterschenkel folgen zwangslaeufig. In Webots hat jedes dieser Gelenke einen eigenen
Positionsmotor. Diese Klasse stellt sie gemeinsam aus der Tabelle hund_haltung.json ein, die aus der
Kinematik des 3D-Modells stammt. So bewegt sich der simulierte Hund genau wie der konstruierte.

Stellwert je Achse: 0 = STEHEN (psi 0 Grad), 1 = PLATZ (psi 168 Grad).
  STEHEN = (vorne 0, hinten 0), SITZ = (vorne 0, hinten 1), PLATZ = (vorne 1, hinten 1)
"""
import json
import os

_DATEN = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hund_haltung.json"), encoding="utf-8"))
TEILE = ("oberschenkel", "zwischenrad", "unterschenkel", "kurbel", "koppel")
BEINE = ("vl", "vr", "hl", "hr")
HALTUNGEN = {"STEHEN": (0.0, 0.0), "SITZ": (0.0, 1.0), "PLATZ": (1.0, 1.0)}
SERVO_ZEIT = 168.0 / 60.0 * 0.192        # s fuer den ganzen Weg ohne Last (SER0064 bei 7.4 V)


def _wert(reihe, u):
    x = max(0.0, min(1.0, u)) * (len(reihe) - 1)
    i = min(len(reihe) - 2, int(x))
    f = x - i
    return reihe[i] + (reihe[i + 1] - reihe[i]) * f


class Haltung:
    def __init__(self, robot):
        self.robot = robot
        self.dt = int(robot.getBasicTimeStep())
        self.motoren = {b: {t: robot.getDevice("%s_%s" % (b, t)) for t in TEILE} for b in BEINE}
        self.vorne = self.hinten = 0.0
        self.setze(0.0, 0.0)

    def setze(self, vorne, hinten):
        """Stellt beide Achsen sofort (Motoren fahren mit ihrer Hoechstgeschwindigkeit hin)."""
        for b, mo in self.motoren.items():
            u = vorne if b[0] == "v" else hinten
            for t, m in mo.items():
                m.setPosition(_wert(_DATEN["gelenke"][b][t], u))
        self.vorne, self.hinten = vorne, hinten

    def fahre(self, ziel, dauer=None):
        """Faehrt weich in eine Haltung ('STEHEN', 'SITZ', 'PLATZ' oder (vorne, hinten)). Blockiert bis zum Ende."""
        v1, h1 = HALTUNGEN[ziel] if isinstance(ziel, str) else ziel
        v0, h0 = self.vorne, self.hinten
        weg = max(abs(v1 - v0), abs(h1 - h0))
        dauer = SERVO_ZEIT * weg * 1.3 if dauer is None else dauer
        n = max(1, int(dauer * 1000 / self.dt))
        for k in range(1, n + 1):
            s = k / n
            s = s * s * (3 - 2 * s)
            self.setze(v0 + (v1 - v0) * s, h0 + (h1 - h0) * s)
            if self.robot.step(self.dt) == -1:
                return False
        return True
