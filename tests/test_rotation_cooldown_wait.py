from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agent import rotation_scheduler


@pytest.fixture
def cooldown_context(monkeypatch):
    controller = SimpleNamespace(
        get_profile_task_config=Mock(return_value={}),
        start_automation_task=Mock(),
        is_profile_running=Mock(return_value=False),
        cancel_automation_task=Mock(),
    )
    runner = rotation_scheduler.GroupRotationRunner("group-1", "Operations", ["p1", "p2"], controller)
    runner._is_profile_quota_fulfilled = Mock(return_value=False)
    runner._get_profile_progress = Mock(return_value={})
    monkeypatch.setattr(rotation_scheduler, "time", SimpleNamespace(monotonic=lambda: 100.0))
    waits = []

    def wait_and_stop(timeout):
        waits.append(timeout)
        runner._stop_event.set()
        return True

    monkeypatch.setattr(runner._stop_event, "wait", wait_and_stop)
    return runner, waits


@pytest.mark.parametrize("remaining, expected", [(0.02, 0.02), (24.5, 24.5), (60.0, 60.0), (180.0, 60.0)])
def test_all_pending_profiles_wait_for_earliest_cooldown(cooldown_context, remaining, expected):
    runner, waits = cooldown_context
    runner.cooldown_profiles = {"p1": 100.0 + remaining, "p2": 400.0, "outside-group": 100.001}
    runner._run_loop()
    assert waits == pytest.approx([expected])
    runner.controller.start_automation_task.assert_not_called()
    assert f"{remaining:.1f} seconds remaining" in runner.last_message
    assert runner.status == "STOPPED"
    assert runner.round_index == 0


def test_completed_and_skipped_profiles_do_not_shorten_wait(cooldown_context):
    runner, waits = cooldown_context
    runner.profile_ids += ["done", "skipped"]
    runner.skipped_profiles.add("skipped")
    runner._is_profile_quota_fulfilled.side_effect = lambda profile: profile == "done"
    runner.cooldown_profiles = {"p1": 145.0, "p2": 190.0, "done": 101.0, "skipped": 102.0}
    runner._run_loop()
    assert waits == [45.0]


def test_new_cooldowns_use_long_wait_without_short_intermediate_sleep(cooldown_context):
    runner, waits = cooldown_context
    runner.controller.start_automation_task.return_value = {
        "status": "NEEDS_ATTENTION", "reason": "429", "cooldown_seconds": 180,
    }
    runner._run_loop()
    assert runner.controller.start_automation_task.call_count == 2
    assert waits == [60.0]
    assert runner.skipped_profiles == set()


def test_non_cooldown_failures_preserve_existing_wait(cooldown_context):
    runner, waits = cooldown_context
    runner.controller.start_automation_task.return_value = {"status": "FAILED", "reason": "Unavailable configuration"}
    runner._run_loop()
    assert runner.skipped_profiles == {"p1", "p2"}
    assert waits == [10.0]


@pytest.mark.parametrize("first_expiry", [None, 99.0, 100.0])
def test_available_or_expired_profile_runs_without_cooldown_wait(cooldown_context, first_expiry):
    runner, waits = cooldown_context
    runner.cooldown_profiles = {"p2": 300.0}
    if first_expiry is not None:
        runner.cooldown_profiles["p1"] = first_expiry

    def run_and_stop(profile):
        runner._stop_event.set()
        return False

    runner._run_one_profile = Mock(side_effect=run_and_stop)
    runner._run_loop()
    runner._run_one_profile.assert_called_once_with("p1")
    assert "p1" not in runner.cooldown_profiles
    assert waits == []


def test_wait_expiry_releases_next_profile(cooldown_context, monkeypatch):
    runner, waits = cooldown_context
    clock = [100.0]
    monkeypatch.setattr(rotation_scheduler.time, "monotonic", lambda: clock[0])
    runner.cooldown_profiles = {"p1": 125.0, "p2": 180.0}

    def advance_clock(timeout):
        waits.append(timeout)
        clock[0] += timeout
        return False

    def run_and_stop(profile):
        runner._stop_event.set()
        return False

    monkeypatch.setattr(runner._stop_event, "wait", advance_clock)
    runner._run_one_profile = Mock(side_effect=run_and_stop)
    runner._run_loop()
    assert waits == [25.0]
    runner._run_one_profile.assert_called_once_with("p1")
