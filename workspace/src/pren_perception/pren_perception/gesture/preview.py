"""Erzeugt ein kompaktes Vorschaubild mit Handpunkten und Gestenstatus."""

from typing import Sequence, Tuple

import cv2
import numpy as np
from pren_perception.gesture.hand_gesture_classifier import GestureResult, HandGesture

HAND_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
)


def render_gesture_preview(
    bgr_image: np.ndarray,
    hands: Sequence[Sequence],
    result: GestureResult,
    confirmed_label: str = '',
    muted: bool = False,
    size: Tuple[int, int] = (320, 240),
) -> np.ndarray:
    """Spiegelt das Kamerabild, zeichnet Handpunkte ein und gibt RGB zurueck."""
    width, height = size
    canvas = cv2.resize(cv2.flip(bgr_image, 1), (width, height))

    for hand in hands:
        points = [(int((1.0 - lm.x) * width), int(lm.y * height)) for lm in hand]
        for start, end in HAND_CONNECTIONS:
            if start < len(points) and end < len(points):
                cv2.line(canvas, points[start], points[end], (0, 220, 180), 2)
        for px, py in points:
            cv2.circle(canvas, (px, py), 3, (255, 255, 255), -1)

    if muted:
        text, color = 'Gesten: PAUSIERT', (180, 180, 180)
    elif confirmed_label:
        text, color = f'Befehl: {confirmed_label}', (80, 255, 120)
    elif result.gesture is not HandGesture.NONE:
        text, color = f'{result.description} ({result.confidence:.0%})', (0, 230, 255)
    else:
        text, color = 'Gesten aktiv (SITZ / PLATZ / AUF)', (230, 230, 230)

    cv2.rectangle(canvas, (0, 0), (width, 28), (20, 20, 20), -1)
    cv2.putText(canvas, text, (8, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.48, color, 1, cv2.LINE_AA)
    return cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
