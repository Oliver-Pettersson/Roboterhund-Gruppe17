"""Demo-Steuerung Roboterhund: zeigt Haltungen, Fahren, Kopf und Schwanz.

Ablauf: STEHEN -> SITZ (wedeln) -> PLATZ -> STEHEN -> 1 m geradeaus -> 90 Grad am Ort drehen -> Kopf nicken.
Als Vorlage fuer die webots_bridge: Geraetenamen und Einheiten stehen in README.md.
"""
import math

from controller import Robot

from hund_haltung import Haltung

R_RAD = 0.030      # m
SPUR = 0.162       # m, Hinterachse

robot = Robot()
dt = int(robot.getBasicTimeStep())
haltung = Haltung(robot)

rad_l, rad_r = robot.getDevice("rad_l"), robot.getDevice("rad_r")
for m in (rad_l, rad_r):
    m.setPosition(float("inf"))
    m.setVelocity(0.0)
enc_l, enc_r = robot.getDevice("rad_l_encoder"), robot.getDevice("rad_r_encoder")
enc_l.enable(dt); enc_r.enable(dt)
imu = robot.getDevice("bno055"); imu.enable(dt)
kamera = robot.getDevice("kamera"); kamera.enable(4 * dt)
kopf = robot.getDevice("kopf_servo")
schwanz = robot.getDevice("schwanz_servo")
led = robot.getDevice("status_led")


def warte(s):
    for _ in range(int(s * 1000 / dt)):
        if robot.step(dt) == -1:
            raise SystemExit


def fahre(v, w, s):
    """v in m/s vorwaerts, w in rad/s nach links, s Sekunden."""
    rad_l.setVelocity((v - w * SPUR / 2) / R_RAD)
    rad_r.setVelocity((v + w * SPUR / 2) / R_RAD)
    warte(s)
    rad_l.setVelocity(0.0); rad_r.setVelocity(0.0)


def wedeln(s):
    t0 = robot.getTime()
    while robot.getTime() - t0 < s:
        schwanz.setPosition(0.55 * math.sin((robot.getTime() - t0) * 11))
        if robot.step(dt) == -1:
            raise SystemExit
    schwanz.setPosition(0.0)


led.set(1)
warte(1.0)
print("SITZ"); haltung.fahre("SITZ"); wedeln(2.0)
print("PLATZ"); haltung.fahre("PLATZ"); warte(1.0)
print("STEHEN"); haltung.fahre("STEHEN"); warte(0.5)
print("geradeaus 1 m"); fahre(0.36, 0.0, 1.0 / 0.36)
print("90 Grad links am Ort"); fahre(0.0, 1.0, math.pi / 2)
print("Kopf nicken")
for z in (0.4, -0.4, 0.0):
    kopf.setPosition(z); warte(0.6)
rpy = imu.getRollPitchYaw()
print("Encoder l/r %.2f / %.2f rad, Gier %.1f Grad" % (enc_l.getValue(), enc_r.getValue(), math.degrees(rpy[2])))
while robot.step(dt) != -1:
    pass
