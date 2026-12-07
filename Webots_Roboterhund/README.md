# Roboterhund für Webots

Das Modell wurde aus dem 3D-Gesamtmodell `Hunderoboter_Komplett.html` exportiert. Geometrie, Gelenke, Massen und die Haltungskinematik sind dieselben wie beim konstruierten Roboter. Das Modell wurde nicht in Webots selbst getestet: Prüft es zuerst mit der Testwelt.

## Inhalt

| Datei | Zweck |
|---|---|
| `Gelenke.md` | Alle Gelenke: Lage, Drehsinn, Bereich und wie man sie ansteuert |
| `protos/Roboterhund.proto` | Der Roboter als Webots-PROTO (Webots R2025a, sollte ab R2023b laufen) |
| `protos/meshes/*.obj, *.mtl` | Aussehen der 27 Starrkörper mit Farben |
| `worlds/hund_test.wbt` | Testwelt: Boden 3 × 3 m und der Roboter |
| `controllers/hund_demo/hund_demo.py` | Demo: SITZ mit Wedeln, PLATZ, STEHEN, 1 m fahren, 90° drehen, Kopf nicken |
| `controllers/hund_demo/hund_haltung.py` | Klasse `Haltung`: stellt alle Beingelenke aus der Tabelle ein |
| `controllers/hund_demo/hund_haltung.json` | Gelenkwinkel über dem Kurbelwinkel ψ = 0…168° (61 Stellungen) |
| `stl/Roboterhund_STEHEN.stl`, `_SITZ.stl`, `_PLATZ.stl` | Ganzer Roboter je Haltung als ein Netz, in mm, x vorne, z oben. Für CAD, Slicer, Blender, Bericht. Nicht für Webots nötig. |
| `stl/einzelteile/*.stl` | Die 27 Starrkörper einzeln, in mm, Ursprung im Gelenkdrehpunkt |

## Ausprobieren

1. In Webots `worlds/hund_test.wbt` öffnen und die Simulation starten.
2. Der Hund läuft mit dem Controller `hund_demo` den Ablauf einmal durch.

## In euren Simulator übernehmen

1. Den Ordner `protos` in euer Webots-Projekt kopieren.
2. In der Welt `EXTERNPROTO "../protos/Roboterhund.proto"` eintragen und den alten Roboter durch `Roboterhund { controller "<extern>" }` ersetzen, wenn die `webots_bridge` als externer Controller läuft. Sonst bleibt `controller` euer bisheriger Name.
3. `hund_haltung.py` und `hund_haltung.json` neben den Controller bzw. in die Bridge legen. Haltungswechsel in der Bridge mit `Haltung(robot).fahre("SITZ")` oder schrittweise mit `setze(vorne, hinten)` pro Zeitschritt.

## Geräte

| Name | Typ | Bedeutung |
|---|---|---|
| `rad_l`, `rad_r` | RotationalMotor | Hinterräder (FIT0186): max. 26,3 rad/s, 1,77 Nm. Geschwindigkeitssteuerung: `setPosition(inf)`, `setVelocity(ω)`. Positiv = vorwärts. |
| `rad_l_encoder`, `rad_r_encoder` | PositionSensor | Radwinkel in rad, Auflösung wie der echte Encoder (2797 Schritte/U) |
| `vl_rad_sensor`, `vr_rad_sensor` | PositionSensor | Omni-Räder vorne, frei drehend |
| `<bein>_oberschenkel`, `_zwischenrad`, `_unterschenkel`, `_kurbel`, `_koppel` | RotationalMotor | Haltungsgelenke, `<bein>` = `vl`, `vr`, `hl`, `hr`. Nur über `hund_haltung.py` stellen. |
| `kopf_servo` | RotationalMotor | Kopf nicken, ±0,9 rad |
| `schwanz_servo` | RotationalMotor | Schwanz wedeln, ±0,8 rad |
| `kamera` | Camera | Vorne im Kopf, 640 × 480, nickt mit |
| `bno055`, `bno055_gyro`, `bno055_acc` | InertialUnit, Gyro, Accelerometer | Lage des BNO055 hinten auf dem Deck |
| `status_led` | LED | Status-LED auf dem Rücken |
| `lautsprecher` | Speaker | Lautsprecher im Körper |

Koordinaten: x vorne, y links, z oben, Ursprung in der Mitte des Rahmens. Der Robot-Ursprung steht in STEHEN 0,21 m über dem Boden.

## Vereinfachungen

- **Haltungsantrieb:** Im echten Roboter dreht ein Servo pro Achse die Kurbel, alles andere folgt über Koppel und Zahnräder. Webots kann diese geschlossene Kette nicht direkt rechnen. Deshalb hat jedes Gelenk einen eigenen Positionsmotor, und `hund_haltung.py` stellt alle zusammen aus der Kinematik des 3D-Modells ein. Die Bewegung stimmt, die Kräfte im Servo werden nicht abgebildet.
- **Omni-Räder:** Als normale Räder mit sehr kleiner Reibung (`contactMaterial "omni"`, μ = 0,05). Dafür braucht die Welt den Eintrag `ContactProperties { material2 "omni" coulombFriction [ 0.05 ] }`. Die Hinterräder (`"rad"`) haben μ = 0,8.
- **Kollision:** Nur die vier Räder und ein Quader um Schale und Rahmen. Die Beinplatten haben keinen Kollisionskörper.
- **Massen:** Aus der Massenbilanz, gesamt 3,48 kg. Kopf, Schwanz, Kurbeln, Koppeln und Zwischenräder sind im Rumpf eingerechnet und bewegen sich kinematisch.
- **Mikrofon:** Webots hat kein Mikrofon-Gerät. Sprachbefehle müssen weiter über eure Bridge eingespeist werden.

## Neu erzeugen

Ändert sich das 3D-Modell, im Ordner `Skripte` `python komplett_webots.py` ausführen. Das Skript öffnet das 3D-Modell headless in Edge, liest Geometrie und Kinematik aus und schreibt diesen Ordner neu.
