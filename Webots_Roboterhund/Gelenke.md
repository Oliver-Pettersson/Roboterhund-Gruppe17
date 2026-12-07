# Gelenke des Roboterhunds

Dieses Dokument beschreibt alle Gelenke im Webots-Modell `Roboterhund.proto`: wo sie sitzen, wie sie sich drehen und wie ihr sie aus einem Controller oder der `webots_bridge` ansteuert. Alle Werte stammen aus dem 3D-Gesamtmodell.

## Koordinaten und Vorzeichen

- **Achsen:** x zeigt nach vorne, y nach links, z nach oben. Der Ursprung liegt in der Mitte des Rahmens auf Höhe der Längsprofile.
- **Einheiten:** Winkel in rad, Längen in diesem Dokument in mm. Im PROTO stehen die Längen in m.
- **Gelenkwinkel:** Bei allen Beingelenken ist der Winkel in STEHEN gleich 0. Die Tabelle `hund_haltung.json` gibt die Winkel relativ zu STEHEN an.
- **Drehsinn der Bein-, Kopf- und Kurbelgelenke:** Die Achse ist `0 -1 0`. Ein positiver Winkel hebt die Seite des Teils an, die vor dem Drehpunkt liegt; ein negativer Winkel senkt sie.
- **Räder:** Die Achse ist `0 1 0`. Ein positiver Winkel bzw. eine positive Geschwindigkeit fährt den Hund vorwärts.

## Aufbau eines Beins

Jedes der vier Beine hat dieselbe Kette. `<bein>` steht für `vl`, `vr`, `hl` oder `hr` (vorne/hinten, links/rechts).

```
Rumpf
├── <bein>_oberschenkel      Drehpunkt H (Hüfte)
│   ├── <bein>_zwischenrad   Zahnrad zwischen Ober- und Unterschenkel
│   └── <bein>_unterschenkel Knie
│       └── Rad              vorne Omni-Rad (frei), hinten Antriebsrad
└── <bein>_kurbel            Drehpunkt C0, vom Haltungsservo gedreht
    └── <bein>_koppel        verbindet Kurbel und Oberschenkel
```

Der Rahmen (L1) ist Teil des Rumpfs und hat kein Gelenk.

### Lage der Drehpunkte

Die Drehpunkte sind relativ zum Elternteil angegeben, in mm, in STEHEN. Rechts (`vr`, `hr`) hat y das umgekehrte Vorzeichen.

| Gelenk | Elternteil | Drehpunkt vorne (x, y, z) | Drehpunkt hinten (x, y, z) |
|---|---|---|---|
| `_oberschenkel` | Rumpf | 135, ±58, 0 | −135, ±58, 0 |
| `_zwischenrad` | Oberschenkel | −37,7, 0, −61,4 | gleich |
| `_unterschenkel` | Oberschenkel | −62,8, 0, −102,3 | gleich |
| Rad | Unterschenkel | 61,7, 0, −77,4 | gleich |
| `_kurbel` | Rumpf | 191,8, ±58, −75,6 | −78,2, ±58, −75,6 |
| `_koppel` | Kurbel | 17,3, 0, −2,6 | gleich |

Der Rumpf-Ursprung steht in STEHEN 211,7 mm über dem Boden.

### Bewegungsbereich

Der Bereich gilt von STEHEN (Kurbelwinkel ψ = 0°) bis PLATZ (ψ = 168°). Die Grenzen im PROTO sind um 0,05 rad grösser, damit die Motoren nicht anschlagen.

| Gelenk | STEHEN | PLATZ | Zusammenhang |
|---|---|---|---|
| `_kurbel` | 0 | +2,932 rad (168°) | Kurbelwinkel = ψ, vom Servo gestellt |
| `_koppel` | 0 | −3,140 rad | folgt aus der Viergelenkkette |
| `_oberschenkel` | 0 | −0,592 rad (−33,9°) | folgt aus der Viergelenkkette |
| `_zwischenrad` | 0 | −1,184 rad | immer 2 × Oberschenkel |
| `_unterschenkel` | 0 | +1,184 rad | immer −2 × Oberschenkel |

Vorder- und Hinterbeine haben dieselben Werte. Die Verzahnung gibt das Verhältnis 2 : 1 vor. Dadurch dreht der Unterschenkel gegenüber dem Rumpf um +0,592 rad, also genau entgegen dem Oberschenkel, und das Rad bleibt unter dem Bein.

### Zwischenstellungen

| ψ | Kurbel | Koppel | Oberschenkel | Zwischenrad | Unterschenkel | Hüfthöhe über Boden |
|---|---|---|---|---|---|---|
| 0° | 0 | 0 | 0 | 0 | 0 | 209,7 mm |
| 28° | 0,489 | −0,423 | −0,027 | −0,055 | 0,055 | 206,2 mm |
| 56° | 0,977 | −0,880 | −0,111 | −0,222 | 0,222 | 194,8 mm |
| 84° | 1,466 | −1,391 | −0,247 | −0,494 | 0,494 | 173,8 mm |
| 112° | 1,955 | −1,959 | −0,409 | −0,818 | 0,818 | 145,3 mm |
| 140° | 2,444 | −2,557 | −0,542 | −1,085 | 1,085 | 119,6 mm |
| 168° | 2,932 | −3,140 | −0,592 | −1,184 | 1,184 | 109,7 mm |

Die vollständige Tabelle mit 61 Stellungen (Schritt 2,8°) steht in `hund_haltung.json`.

## Haltungen ansteuern

Im echten Roboter gibt es pro Achse **einen** Haltungsservo (SER0064). Er dreht die Kurbel beider Beine einer Achse, und alle anderen Beingelenke folgen zwangsläufig. Webots kann diese geschlossene Kette nicht rechnen. Deshalb hat im Modell jedes Gelenk einen eigenen Motor, und alle fünf Gelenke eines Beins müssen immer zusammen aus der Tabelle gestellt werden.

**Stellt die Beingelenke nicht einzeln.** Verwendet die Klasse `Haltung` aus `hund_haltung.py`:

```python
from controller import Robot
from hund_haltung import Haltung

robot = Robot()
haltung = Haltung(robot)          # stellt STEHEN ein

haltung.fahre("SITZ")             # weich hinfahren, blockiert bis zum Ende
haltung.fahre("PLATZ", dauer=2.0) # mit fester Dauer in s
haltung.fahre((0.5, 0.5))         # beliebige Zwischenstellung (vorne, hinten)

# Ohne Blockieren, z. B. in der Hauptschleife der Bridge:
haltung.setze(vorne=0.3, hinten=1.0)   # einmal pro Zeitschritt aufrufen
```

Pro Achse gibt es einen Stellwert u von 0 bis 1:

| Haltung | vorne | hinten |
|---|---|---|
| STEHEN | 0 | 0 |
| SITZ | 0 | 1 |
| PLATZ | 1 | 1 |

Der Stellwert entspricht dem Servo im echten Roboter: **ψ = u × 168°**. Steuert die Bridge den echten Servo mit einem Winkel an, rechnet ihr in der Simulation `u = ψ / 168°`.

### Rohzugriff, falls ihr ohne `hund_haltung.py` arbeitet

```python
import json
T = json.load(open("hund_haltung.json"))["gelenke"]   # T[bein][teil] = 61 Werte

def stelle(robot, bein, u):
    i = u * 60                     # Index in der Tabelle
    k = min(59, int(i)); f = i - k
    for teil in ("kurbel", "koppel", "oberschenkel", "zwischenrad", "unterschenkel"):
        r = T[bein][teil]
        robot.getDevice(f"{bein}_{teil}").setPosition(r[k] + (r[k + 1] - r[k]) * f)
```

### Rückmeldung

Jedes Beingelenk hat einen Sensor `<bein>_<teil>_sensor` (PositionSensor). Vor dem Lesen muss er aktiviert werden:

```python
s = robot.getDevice("vl_kurbel_sensor"); s.enable(dt)
psi_vorne = s.getValue()          # rad, entspricht dem Servowinkel
```

## Räder

| Gerät | Rad | Art | Ansteuerung |
|---|---|---|---|
| `rad_l` | hinten links (`hl`) | RotationalMotor, max. 26,3 rad/s, 1,77 Nm | Geschwindigkeit |
| `rad_r` | hinten rechts (`hr`) | RotationalMotor, max. 26,3 rad/s, 1,77 Nm | Geschwindigkeit |
| `rad_l_encoder`, `rad_r_encoder` | hinten | PositionSensor, 2797 Schritte/U (0,00225 rad) | lesen |
| `vl_rad_sensor`, `vr_rad_sensor` | vorne, Omni-Räder | PositionSensor, frei drehend | nur lesen |

Raddurchmesser 60 mm (R = 30 mm), Spurweite 162 mm.

```python
l, r = robot.getDevice("rad_l"), robot.getDevice("rad_r")
for m in (l, r):
    m.setPosition(float("inf"))   # Geschwindigkeitsmodus
    m.setVelocity(0.0)

v, w = 0.2, 0.0                   # m/s vorwärts, rad/s Drehung (positiv = links)
SPUR, R = 0.162, 0.030
l.setVelocity((v - w * SPUR / 2) / R)
r.setVelocity((v + w * SPUR / 2) / R)

enc = robot.getDevice("rad_l_encoder"); enc.enable(dt)
weg_links = enc.getValue() * R    # m
```

## Kopf und Schwanz

| Gerät | Drehpunkt (mm) | Achse | Bereich | Bedeutung |
|---|---|---|---|---|
| `kopf_servo` | 150, 0, 108 | `0 -1 0` | ±0,9 rad | positiv = Nase hoch. Die Kamera `kamera` sitzt 100 mm vor dem Drehpunkt und nickt mit. |
| `schwanz_servo` | −165, 0, 60 | `0 0 1` | ±0,8 rad | positiv = Schwanzspitze nach rechts |

```python
robot.getDevice("kopf_servo").setPosition(0.3)      # rad
robot.getDevice("schwanz_servo").setPosition(-0.5)
```

Der Kopf hat einen Sensor `kopf_servo_sensor`, der Schwanz hat keinen.

## Alle Gelenkgeräte auf einen Blick

| Gerätename | Typ | Bereich (rad) | Ansteuerung |
|---|---|---|---|
| `<bein>_kurbel` | RotationalMotor | −0,05 … 2,98 | über `Haltung` |
| `<bein>_koppel` | RotationalMotor | −3,19 … 0,05 | über `Haltung` |
| `<bein>_oberschenkel` | RotationalMotor | −0,64 … 0,05 | über `Haltung` |
| `<bein>_zwischenrad` | RotationalMotor | −1,23 … 0,05 | über `Haltung` |
| `<bein>_unterschenkel` | RotationalMotor | −0,05 … 1,23 | über `Haltung` |
| `<bein>_<teil>_sensor` | PositionSensor | – | lesen |
| `rad_l`, `rad_r` | RotationalMotor | unbegrenzt | `setVelocity` |
| `rad_l_encoder`, `rad_r_encoder` | PositionSensor | – | lesen |
| `vl_rad_sensor`, `vr_rad_sensor` | PositionSensor | – | lesen |
| `kopf_servo` | RotationalMotor | −0,9 … 0,9 | `setPosition` |
| `kopf_servo_sensor` | PositionSensor | – | lesen |
| `schwanz_servo` | RotationalMotor | −0,8 … 0,8 | `setPosition` |

`<bein>` ist `vl`, `vr`, `hl` oder `hr`. Zusammen sind es 20 Beinmotoren, 2 Antriebsmotoren und 2 Servos für Kopf und Schwanz.
