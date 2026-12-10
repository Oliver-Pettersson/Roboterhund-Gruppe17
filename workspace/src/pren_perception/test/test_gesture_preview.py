"""Tests fuer das gerenderte Gesten-Vorschaubild."""

from types import SimpleNamespace

import numpy as np
from pren_perception.gesture.hand_gesture_classifier import GestureResult, HandGesture, NO_GESTURE
from pren_perception.gesture.preview import render_gesture_preview


def _dummy_hand():
    return [SimpleNamespace(x=0.2 + 0.02 * i, y=0.3 + 0.02 * i) for i in range(21)]


def test_render_gesture_preview_returns_expected_rgb_shape():
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    rgb = render_gesture_preview(frame, [_dummy_hand()], NO_GESTURE)

    assert rgb.shape == (240, 320, 3)
    assert rgb.dtype == np.uint8
    # Handpunkte und Statuszeile zeichnen sichtbare Pixel auf den schwarzen Hintergrund.
    assert rgb.sum() > 0


def test_render_gesture_preview_distinguishes_confirmed_and_muted_states():
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    active = render_gesture_preview(
        frame, [], GestureResult(HandGesture.OPEN_PALM, 0.95, 'Offene Hand'),
        confirmed_label='SITZ',
    )
    muted = render_gesture_preview(frame, [], NO_GESTURE, muted=True)

    assert not np.array_equal(active[:28], muted[:28])
