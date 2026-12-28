"""Tests for the KeyboardSimulator orchestrator."""

import threading
import time
from unittest.mock import MagicMock, call

import pytest

from keyboard_simulator.simulator import KeyboardSimulator, SimulatorHooks
from keyboard_simulator.tasks import SimulationPlan, TypingTask


@pytest.fixture
def mock_backend():
    """Provides a mock AbstractKeyboardBackend."""
    backend = MagicMock()
    backend.type_character = MagicMock()
    return backend


@pytest.fixture
def simple_plan():
    """Provides a simple SimulationPlan for testing."""
    task = TypingTask(description="test", payload="abc")
    return SimulationPlan(
        delay_between_keystrokes=0.01,
        countdown_before_start=0,
        tasks=[task],
    )


def test_run_plan_executes_tasks(mock_backend, simple_plan):
    """Verify that run_plan calls backend.type_character for each character."""
    simulator = KeyboardSimulator(backend=mock_backend)
    simulator.run_plan(simple_plan)

    calls = [
        call("a", simple_plan.delay_between_keystrokes),
        call("b", simple_plan.delay_between_keystrokes),
        call("c", simple_plan.delay_between_keystrokes),
    ]
    mock_backend.type_character.assert_has_calls(calls, any_order=False)
    assert mock_backend.type_character.call_count == 3


def test_stop_event_terminates_execution(mock_backend):
    """Test that setting the stop_event gracefully stops the simulation."""
    typed_three = threading.Event()

    def slow_type(_char: str, delay: float) -> None:
        if mock_backend.type_character.call_count >= 3:
            typed_three.set()
        time.sleep(delay)

    mock_backend.type_character.side_effect = slow_type

    task = TypingTask(description="long task", payload="abcdefghijklmnopqrstuvwxyz")
    plan = SimulationPlan(delay_between_keystrokes=0.03, countdown_before_start=0, tasks=[task])
    simulator = KeyboardSimulator(backend=mock_backend)

    simulation_thread = threading.Thread(target=simulator.run_plan, args=(plan,))
    simulation_thread.start()

    assert typed_three.wait(timeout=2.0)
    simulator.stop()
    simulation_thread.join(timeout=2.0)

    assert mock_backend.type_character.call_count < 10
    assert not simulation_thread.is_alive()


def test_pause_and_resume(mock_backend, simple_plan):
    """Test that pause and resume control the flow of execution."""
    first_char_typed = threading.Event()
    simulator = KeyboardSimulator(backend=mock_backend)

    def pause_after_first(_char: str, _delay: float) -> None:
        if mock_backend.type_character.call_count == 1:
            simulator.pause()
            first_char_typed.set()

    mock_backend.type_character.side_effect = pause_after_first

    simulation_thread = threading.Thread(target=simulator.run_plan, args=(simple_plan,))
    simulation_thread.start()

    assert first_char_typed.wait(timeout=2.0)
    time.sleep(0.15)
    assert mock_backend.type_character.call_count == 1

    simulator.resume()
    simulation_thread.join(timeout=2.0)
    assert mock_backend.type_character.call_count == 3


def test_hooks_are_called(mock_backend):
    """Verify that on_countdown and on_status hooks are triggered correctly."""
    mock_on_countdown = MagicMock()
    mock_on_status = MagicMock()
    hooks = SimulatorHooks(on_countdown=mock_on_countdown, on_status=mock_on_status)

    task = TypingTask(description="test", payload="a")
    plan = SimulationPlan(delay_between_keystrokes=0.01, countdown_before_start=2, tasks=[task])

    simulator = KeyboardSimulator(backend=mock_backend, hooks=hooks)
    simulator.run_plan(plan)

    mock_on_countdown.assert_has_calls([call(2), call(1)])
    mock_on_status.assert_has_calls([call("running"), call("completed")])
