"""
Bedienfenster fuer Simulation, Wahrnehmung und Tests.

Zeigt den Zustand des Hundes, das gespiegelte Gesten-Kamerabild sowie
Mikrofonpegel und Schwellwert und erlaubt manuelle Befehle und Stummschaltung.
"""

import math
import threading
import tkinter as tk
from tkinter import ttk
from typing import Optional

from nav_msgs.msg import Odometry
import numpy as np
from pren_interfaces.msg import BoneDetection, DogCommand, RobotState
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from std_msgs.msg import Bool, Empty, Float32

COMMAND_BUTTONS = [
    ('HIER', DogCommand.HIER),
    ('BRAV', DogCommand.BRAV),
    ('SITZ', DogCommand.SITZ),
    ('SUCH', DogCommand.SUCH),
    ('PLATZ', DogCommand.PLATZ),
    ('AUF', DogCommand.AUF),
]
COMMAND_NAMES = {value: name for name, value in COMMAND_BUTTONS}
DEFAULT_VOICE_THRESHOLD = 750.0
MAX_VOICE_SCALE = 2500.0
PREVIEW_WIDTH = 320
PREVIEW_HEIGHT = 240


def describe_state(state: RobotState) -> str:
    """Einzeiliger Text zum Zustand des Hundes."""
    lock = ' (gesperrt)' if state.busy else ''
    return f'{state.state}{lock}: {state.activity}'


def describe_last_command(state: RobotState) -> str:
    """Letzter angenommener Befehl mit Quelle."""
    if state.last_command == 0:
        return 'noch keiner'
    name = COMMAND_NAMES.get(state.last_command, str(state.last_command))
    return f'{name} ({state.last_command_source})'


def describe_bone(detection: BoneDetection) -> str:
    """Kurzer Text zur Knochenerkennung."""
    if not detection.detected:
        return 'nicht im Blick'
    return f'{detection.distance_m:.2f} m, {math.degrees(detection.bearing_rad):.0f} Grad'


def describe_voice_level(level: float, threshold: float, muted: bool) -> str:
    """Kurzer Text zu Mikrofonpegel, Schwelle und Stummschaltung."""
    if muted:
        return 'Stummgeschaltet'
    active = ' (AKTIV)' if level >= threshold else ''
    return f'{level:.0f} / {threshold:.0f}{active}'


def image_to_ppm(msg: Image) -> Optional[bytes]:
    """Konvertiert eine ROS-Image-Nachricht (rgb8/bgr8) in binaere PPM-Daten fuer Tk."""
    if msg.width <= 0 or msg.height <= 0 or msg.encoding not in ('rgb8', 'bgr8'):
        return None
    expected = msg.height * msg.width * 3
    raw = np.frombuffer(msg.data, dtype=np.uint8)
    if msg.step and msg.step >= msg.width * 3 and raw.size >= msg.height * msg.step:
        rgb = raw[:msg.height * msg.step].reshape(msg.height, msg.step)[:, :msg.width * 3]
        rgb = rgb.reshape(msg.height, msg.width, 3)
    elif raw.size >= expected:
        rgb = raw[:expected].reshape(msg.height, msg.width, 3)
    else:
        return None
    if msg.encoding == 'bgr8':
        rgb = rgb[:, :, ::-1]
    header = f'P6 {msg.width} {msg.height} 255\n'.encode('ascii')
    return header + np.ascontiguousarray(rgb).tobytes()


class ControlPanelNode(Node):
    """ROS-Seite des Bedienfensters."""

    def __init__(self):
        super().__init__('control_panel')
        self._command_pub = self.create_publisher(DogCommand, '/pren/dog_command', 10)
        self._reset_pub = self.create_publisher(Empty, '/pren/reset', 10)
        self._voice_mute_pub = self.create_publisher(Bool, '/pren/voice/mute', 10)
        self._voice_threshold_pub = self.create_publisher(Float32, '/pren/voice/threshold', 10)
        self._gesture_mute_pub = self.create_publisher(Bool, '/pren/gesture/mute', 10)

        self.state = RobotState()
        self.bone = BoneDetection()
        self.position = (0.0, 0.0)
        self.voice_level = 0.0
        self.voice_threshold = DEFAULT_VOICE_THRESHOLD
        self.voice_muted = False
        self.gesture_muted = False
        self.preview_ppm: Optional[bytes] = None

        self.create_subscription(RobotState, '/pren/robot_state', self._on_state, 10)
        self.create_subscription(BoneDetection, '/pren/bone_detection', self._on_bone, 10)
        self.create_subscription(Odometry, '/odom', self._on_odometry, 10)
        self.create_subscription(Float32, '/pren/voice/level', self._on_voice_level, 10)
        self.create_subscription(Image, '/pren/gesture/preview', self._on_preview, 1)

    def send_command(self, command: int) -> None:
        """Sendet einen Befehl mit Quelle GUI."""
        self._command_pub.publish(
            DogCommand(command=command, source=DogCommand.SOURCE_GUI, confidence=1.0))

    def send_reset(self) -> None:
        """Setzt Simulation und Verhalten zurueck."""
        self._reset_pub.publish(Empty())

    def set_voice_muted(self, muted: bool) -> None:
        """Schaltet die Spracherkennung stumm oder aktiv."""
        self.voice_muted = bool(muted)
        self._voice_mute_pub.publish(Bool(data=self.voice_muted))

    def set_voice_threshold(self, threshold: float) -> None:
        """Sendet eine neue Rauschfilter-Schwelle an den Sprach-Node."""
        self.voice_threshold = max(0.0, float(threshold))
        self._voice_threshold_pub.publish(Float32(data=self.voice_threshold))

    def set_gesture_muted(self, muted: bool) -> None:
        """Pausiert oder aktiviert die Gestenerkennung."""
        self.gesture_muted = bool(muted)
        self._gesture_mute_pub.publish(Bool(data=self.gesture_muted))

    def _on_state(self, msg: RobotState) -> None:
        self.state = msg

    def _on_bone(self, msg: BoneDetection) -> None:
        self.bone = msg

    def _on_odometry(self, msg: Odometry) -> None:
        self.position = (msg.pose.pose.position.x, msg.pose.pose.position.y)

    def _on_voice_level(self, msg: Float32) -> None:
        self.voice_level = float(msg.data)

    def _on_preview(self, msg: Image) -> None:
        ppm = image_to_ppm(msg)
        if ppm is not None:
            self.preview_ppm = ppm


class ControlPanelWindow:
    """Tkinter-Fenster mit Kamera-Vorschau, Sprachpegel, Befehlen und Statusanzeige."""

    REFRESH_MS = 66

    def __init__(self, root: tk.Tk, node: ControlPanelNode):
        self._root = root
        self._node = node
        self._photo: Optional[tk.PhotoImage] = None
        self._last_ppm: Optional[bytes] = None
        root.title('PREN Bedienfeld')
        root.resizable(False, False)

        container = ttk.Frame(root, padding=12)
        container.pack(fill=tk.BOTH, expand=True)

        # Linke Spalte: Live-Kamera mit Handpunkten + Gesten-Pause
        gesture_frame = ttk.LabelFrame(container, text='Kamera / Gesten', padding=8)
        gesture_frame.grid(row=0, column=0, sticky='n', padx=(0, 10))
        preview_box = tk.Frame(gesture_frame, width=PREVIEW_WIDTH, height=PREVIEW_HEIGHT,
                               bg='#1a1a1a')
        preview_box.pack_propagate(False)
        preview_box.pack()
        self._preview_label = tk.Label(
            preview_box, text='Warte auf Kamera / Gesten ...', bg='#1a1a1a', fg='#d0d0d0')
        self._preview_label.pack(fill=tk.BOTH, expand=True)
        self._gesture_btn = ttk.Button(
            gesture_frame, text='Gesten pausieren', command=self._toggle_gesture_mute)
        self._gesture_btn.pack(fill=tk.X, pady=(8, 0))

        # Rechte Spalte: Sprache, manuelle Befehle, Zustand
        right = ttk.Frame(container)
        right.grid(row=0, column=1, sticky='n')

        voice_frame = ttk.LabelFrame(right, text='Sprache (HIER, BRAV, SITZ, SUCH)', padding=8)
        voice_frame.pack(fill=tk.X, pady=(0, 8))
        self._voice_bar = ttk.Progressbar(voice_frame, maximum=MAX_VOICE_SCALE)
        self._voice_bar.pack(fill=tk.X)
        self._voice_text = tk.StringVar(value='0 / 750')
        ttk.Label(voice_frame, textvariable=self._voice_text).pack(anchor='w', pady=(4, 4))

        thr_row = ttk.Frame(voice_frame)
        thr_row.pack(fill=tk.X)
        ttk.Label(thr_row, text='Schwelle:').pack(side=tk.LEFT)
        self._threshold_scale = ttk.Scale(
            thr_row, from_=0.0, to=MAX_VOICE_SCALE, command=self._on_threshold_slide)
        self._threshold_scale.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0))
        self._threshold_scale.set(DEFAULT_VOICE_THRESHOLD)

        self._voice_btn = ttk.Button(
            voice_frame, text='Mikrofon stumm', command=self._toggle_voice_mute)
        self._voice_btn.pack(fill=tk.X, pady=(6, 0))

        buttons = ttk.LabelFrame(right, text='Befehl senden', padding=8)
        buttons.pack(fill=tk.X)
        for index, (label, command) in enumerate(COMMAND_BUTTONS):
            ttk.Button(buttons, text=label, width=9,
                       command=lambda c=command: node.send_command(c)).grid(
                row=index // 3, column=index % 3, padx=3, pady=3)

        ttk.Button(right, text='Reset (Startfeld, neuer Knochen)',
                   command=node.send_reset).pack(fill=tk.X, pady=8)

        status = ttk.LabelFrame(right, text='Zustand', padding=8)
        status.pack(fill=tk.BOTH, expand=True)
        self._lines = {key: tk.StringVar() for key in ('state', 'command', 'bone', 'position')}
        for key, title in (('state', 'Hund'), ('command', 'Letzter Befehl'),
                           ('bone', 'Knochen'), ('position', 'Position')):
            row = ttk.Frame(status)
            row.pack(fill=tk.X)
            ttk.Label(row, text=f'{title}:', width=14).pack(side=tk.LEFT)
            ttk.Label(row, textvariable=self._lines[key]).pack(side=tk.LEFT)

        self._topmost_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            right, text='Immer im Vordergrund', variable=self._topmost_var,
            command=lambda: root.attributes('-topmost', self._topmost_var.get()),
        ).pack(anchor='w', pady=(6, 0))

        self._refresh()

    def _toggle_gesture_mute(self) -> None:
        muted = not self._node.gesture_muted
        self._node.set_gesture_muted(muted)
        self._gesture_btn.configure(text='Gesten fortsetzen' if muted else 'Gesten pausieren')

    def _toggle_voice_mute(self) -> None:
        muted = not self._node.voice_muted
        self._node.set_voice_muted(muted)
        self._voice_btn.configure(text='Mikrofon aktivieren' if muted else 'Mikrofon stumm')

    def _on_threshold_slide(self, value: str) -> None:
        self._node.set_voice_threshold(float(value))

    def _refresh(self) -> None:
        node = self._node
        ppm = node.preview_ppm
        if ppm is not None and ppm is not self._last_ppm:
            self._photo = tk.PhotoImage(data=ppm)
            self._preview_label.configure(image=self._photo, text='')
            self._last_ppm = ppm

        self._voice_bar['value'] = 0.0 if node.voice_muted else min(
            MAX_VOICE_SCALE, node.voice_level)
        self._voice_text.set(
            describe_voice_level(node.voice_level, node.voice_threshold, node.voice_muted))

        self._lines['state'].set(describe_state(node.state))
        self._lines['command'].set(describe_last_command(node.state))
        self._lines['bone'].set(describe_bone(node.bone))
        self._lines['position'].set(f'x={node.position[0]:.2f} m, y={node.position[1]:.2f} m')
        self._root.after(self.REFRESH_MS, self._refresh)


def main(args=None):
    """Startet das Bedienfenster."""
    rclpy.init(args=args)
    node = ControlPanelNode()
    threading.Thread(target=rclpy.spin, args=(node,), daemon=True).start()
    root = tk.Tk()
    ControlPanelWindow(root, node)
    try:
        root.mainloop()
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
