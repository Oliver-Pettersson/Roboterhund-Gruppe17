"""Tests fuer die Texte im Bedienfenster."""

import math

import numpy as np
from pren_interfaces.msg import BoneDetection, DogCommand, RobotState
from pren_simulation.control_panel import (
    describe_bone,
    describe_last_command,
    describe_state,
    describe_voice_level,
    image_to_ppm,
)
from sensor_msgs.msg import Image


def test_describe_state_marks_lock():
    text = describe_state(RobotState(state='SEARCHING', activity='Knochen anfahren', busy=True))
    assert text == 'SEARCHING (gesperrt): Knochen anfahren'


def test_describe_last_command():
    assert describe_last_command(RobotState()) == 'noch keiner'
    state = RobotState(last_command=DogCommand.PLATZ, last_command_source='gesture')
    assert describe_last_command(state) == 'PLATZ (gesture)'


def test_describe_bone():
    assert describe_bone(BoneDetection()) == 'nicht im Blick'
    seen = BoneDetection(detected=True, distance_m=1.5, bearing_rad=math.radians(10))
    assert describe_bone(seen) == '1.50 m, 10 Grad'


def test_describe_voice_level():
    assert describe_voice_level(500.0, 750.0, False) == '500 / 750'
    assert describe_voice_level(900.0, 750.0, False) == '900 / 750 (AKTIV)'
    assert describe_voice_level(900.0, 750.0, True) == 'Stummgeschaltet'


def test_image_to_ppm_supports_rgb8_and_bgr8():
    pixels = np.array([[[10, 20, 30], [40, 50, 60]]], dtype=np.uint8)
    rgb_msg = Image(width=2, height=1, encoding='rgb8', step=6, data=pixels.tobytes())
    assert image_to_ppm(rgb_msg) == b'P6 2 1 255\n' + pixels.tobytes()

    bgr_msg = Image(width=2, height=1, encoding='bgr8', step=6, data=pixels.tobytes())
    expected_rgb = pixels[:, :, ::-1].tobytes()
    assert image_to_ppm(bgr_msg) == b'P6 2 1 255\n' + expected_rgb
