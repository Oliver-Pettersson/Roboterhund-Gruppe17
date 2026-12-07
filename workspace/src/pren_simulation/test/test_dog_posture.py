"""Tests fuer die nicht-blockierende Haltungssteuerung des Roboterhunds."""

from pren_interfaces.msg import Posture
from pren_simulation.dog_posture import (
    interpolate_series,
    LEG_NAMES,
    LEG_PARTS,
    PostureController,
    SERVO_STROKE_DURATION_S,
)
import pytest


def test_interpolate_series_clamps_and_interpolates():
    values = [0.0, 1.0, 3.0]
    assert interpolate_series(values, -0.5) == pytest.approx(0.0)
    assert interpolate_series(values, 0.0) == pytest.approx(0.0)
    assert interpolate_series(values, 0.25) == pytest.approx(0.5)
    assert interpolate_series(values, 0.5) == pytest.approx(1.0)
    assert interpolate_series(values, 0.75) == pytest.approx(2.0)
    assert interpolate_series(values, 1.0) == pytest.approx(3.0)
    assert interpolate_series(values, 1.5) == pytest.approx(3.0)


def test_initial_state_is_standing_with_all_twenty_joints_zero():
    controller = PostureController()
    positions = controller.joint_positions()

    assert controller.axes == (0.0, 0.0)
    assert controller.is_standing
    assert controller.is_at_target
    assert len(positions) == len(LEG_NAMES) * len(LEG_PARTS)
    assert all(angle == pytest.approx(0.0) for angle in positions.values())


def test_stand_to_sit_moves_only_rear_legs_smoothly():
    controller = PostureController()
    controller.set_target(Posture.SIT)

    mid = controller.step(SERVO_STROKE_DURATION_S * 0.5)
    assert 0.45 < controller.axes[1] < 0.55
    assert controller.axes[0] == pytest.approx(0.0)
    assert mid['vl_oberschenkel'] == pytest.approx(0.0)
    assert mid['hl_oberschenkel'] < -0.05

    end = controller.step(SERVO_STROKE_DURATION_S)
    assert controller.axes == (0.0, 1.0)
    assert controller.is_at_target
    assert not controller.is_standing
    assert end['vl_oberschenkel'] == pytest.approx(0.0)
    assert end['vr_kurbel'] == pytest.approx(0.0)
    assert end['hl_oberschenkel'] == pytest.approx(-0.59173, abs=1e-4)
    assert end['hr_kurbel'] == pytest.approx(2.93216, abs=1e-4)


def test_sit_to_lie_and_lie_to_stand_transitions():
    controller = PostureController()
    controller.set_target(Posture.SIT)
    controller.step(SERVO_STROKE_DURATION_S)

    controller.set_target(Posture.LIE)
    lie_mid = controller.step(SERVO_STROKE_DURATION_S * 0.5)
    assert controller.axes[1] == pytest.approx(1.0)
    assert 0.45 < controller.axes[0] < 0.55
    assert lie_mid['vl_oberschenkel'] < -0.05

    lie_end = controller.step(SERVO_STROKE_DURATION_S)
    assert controller.axes == (1.0, 1.0)
    assert not controller.is_standing
    assert lie_end['vl_oberschenkel'] == pytest.approx(-0.59173, abs=1e-4)
    assert lie_end['hl_oberschenkel'] == pytest.approx(-0.59173, abs=1e-4)

    controller.set_target(Posture.STAND)
    assert not controller.is_standing
    controller.step(SERVO_STROKE_DURATION_S * 0.5)
    assert not controller.is_standing

    stand_end = controller.step(SERVO_STROKE_DURATION_S)
    assert controller.axes == (0.0, 0.0)
    assert controller.is_standing
    assert stand_end['vl_oberschenkel'] == pytest.approx(0.0)
    assert stand_end['hl_oberschenkel'] == pytest.approx(0.0)


def test_mid_transition_target_switch_starts_from_current_pose():
    controller = PostureController()
    controller.set_target(Posture.LIE)
    controller.step(SERVO_STROKE_DURATION_S * 0.5)
    midpoint = controller.axes
    assert midpoint[0] == pytest.approx(0.5, abs=1e-6)

    controller.set_target(Posture.SIT)
    # Halber Weg vorne (0.5 -> 0.0) dauert halbe Stellzeit.
    controller.step(SERVO_STROKE_DURATION_S * 0.25)
    assert controller.axes[0] == pytest.approx(0.25, abs=1e-6)
    assert controller.axes[1] > 0.5

    controller.step(SERVO_STROKE_DURATION_S * 0.3)
    assert controller.axes == (0.0, 1.0)
    assert controller.is_at_target


def test_reset_snaps_immediately_to_standing():
    controller = PostureController()
    controller.set_target(Posture.LIE)
    controller.step(SERVO_STROKE_DURATION_S)
    assert not controller.is_standing

    positions = controller.reset()
    assert controller.axes == (0.0, 0.0)
    assert controller.is_standing
    assert controller.is_at_target
    assert all(angle == pytest.approx(0.0) for angle in positions.values())
