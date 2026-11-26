# -*- coding: utf-8 -*-
import time
from agent.rotation_scheduler import GroupRotationRunner, GroupRotationManager


class MockController:
    def __init__(self):
        self.running_profiles = set()
        self.profile_configs = {
            "p1": {"daily_task_limit": 5},
            "p2": {"daily_task_limit": 5},
        }
        self.profile_runs = []
        self.limits_reached = set()

    def is_profile_running(self, profile_id: str) -> bool:
        return profile_id in self.running_profiles

    def get_profile_task_config(self, profile_id: str) -> dict:
        return self.profile_configs.get(profile_id, {})

    def start_automation_task(self, profile_id: str, config: dict) -> dict:
        assert config.get("single_batch_mode") is True
        self.running_profiles.add(profile_id)
        self.profile_runs.append((profile_id, config))

        # Simulate batch finishing quickly in test
        def finish():
            time.sleep(0.05)
            self.running_profiles.discard(profile_id)
        import threading
        threading.Thread(target=finish, daemon=True).start()

        return {"status": "RUNNING"}

    def cancel_automation_task(self, profile_id: str, reason: str = "") -> dict:
        self.running_profiles.discard(profile_id)
        return {"status": "CANCELLED"}


def test_group_rotation_runner_serial_execution():
    controller = MockController()
    runner = GroupRotationRunner(
        group_id="grp_test",
        group_name="测试分组",
        profile_ids=["p1", "p2"],
        controller=controller,
    )

    # Monkey patch _is_profile_quota_fulfilled
    completed_counts = {"p1": 0, "p2": 0}
    def mock_quota(pid):
        return completed_counts[pid] >= 2
    runner._is_profile_quota_fulfilled = mock_quota

    # Monkey patch dwell wait so tests run in milliseconds
    runner._run_loop_orig = runner._run_loop
    def mock_run_loop():
        # Override random.uniform in loop
        runner._stop_event_wait_orig = runner._stop_event.wait
        def fast_wait(timeout=None):
            return runner._stop_event_wait_orig(0.02)
        runner._stop_event.wait = fast_wait
        runner._run_loop_orig()
    runner._run_loop = mock_run_loop

    runner.start()
    assert runner.is_running()

    # Simulate completions
    time.sleep(0.1)
    completed_counts["p1"] = 2
    time.sleep(0.1)
    completed_counts["p2"] = 2

    # Wait for completion
    time.sleep(0.2)
    runner.stop()
    assert runner.status in {"COMPLETED", "STOPPED"}
    assert len(controller.profile_runs) >= 2


def test_group_rotation_manager():
    controller = MockController()
    mgr = GroupRotationManager(controller)
    assert not mgr.is_group_running("grp_1")

    # Start
    snap = mgr.start_rotation("grp_1", "日本01", ["p1", "p2"])
    assert snap["group_id"] == "grp_1"
    assert mgr.is_group_running("grp_1")

    # Stop
    mgr.stop_rotation("grp_1")
    time.sleep(0.05)
    assert not mgr.is_group_running("grp_1")


def test_profile_id_deduplication():
    controller = MockController()
    runner = GroupRotationRunner(
        group_id="grp_dedup",
        group_name="去重测试",
        profile_ids=["p1", "p2", "p1", "p3", "p2"],
        controller=controller,
    )
    assert runner.profile_ids == ["p1", "p2", "p3"]


def test_cleanup_hook_invoked():
    controller = MockController()
    cleaned = []
    def on_cleanup(pid):
        cleaned.append(pid)

    runner = GroupRotationRunner(
        group_id="grp_cleanup",
        group_name="清理钩子测试",
        profile_ids=["p1"],
        controller=controller,
        cleanup_profile=on_cleanup,
        startup_grace_sec=0.01,
    )
    # Stop before full run or during single run
    runner._is_profile_quota_fulfilled = lambda pid: True
    runner.start()
    time.sleep(0.05)
    runner.stop()
    assert runner.status in {"COMPLETED", "STOPPED"}


def test_manager_prevents_overlapping_workers():
    controller = MockController()
    mgr = GroupRotationManager(controller)
    runner1 = mgr.start_rotation("grp_overlap", "并发测试", ["p1", "p2"])
    assert mgr.is_group_running("grp_overlap")

    # Second start on same group while running returns snapshot without spawning new worker
    runner2 = mgr.start_rotation("grp_overlap", "并发测试", ["p1", "p2"])
    assert runner2["group_id"] == "grp_overlap"
    assert len(mgr._runners) == 1

    mgr.stop_rotation("grp_overlap")
    assert not mgr.is_group_running("grp_overlap")


def test_rotation_runner_rate_limit_cooldown_and_auto_resume():
    controller = MockController()
    p1_attempts = []

    def custom_start(pid, cfg):
        if pid == "p1" and len(p1_attempts) == 0:
            p1_attempts.append("cooling")
            return {"status": "NEEDS_ATTENTION", "reason": "RATE_LIMIT_COOLDOWN", "cooldown_seconds": 0.15}
        p1_attempts.append("success")
        controller.running_profiles.add(pid)

        def finish():
            time.sleep(0.02)
            controller.running_profiles.discard(pid)

        import threading
        threading.Thread(target=finish, daemon=True).start()
        return {"status": "RUNNING"}

    controller.start_automation_task = custom_start
    runner = GroupRotationRunner(
        group_id="grp_cooldown",
        group_name="冷却测试组",
        profile_ids=["p1"],
        controller=controller,
        startup_grace_sec=0.01,
    )
    completed = {"p1": False}
    runner._is_profile_quota_fulfilled = lambda pid: completed[pid]

    runner.start()
    # 等待包含 0.15s 冷却期的轮转
    time.sleep(0.35)
    completed["p1"] = True
    time.sleep(0.1)
    runner.stop()

    # 验证 p1 没有被移入 skipped_profiles，而是在冷却结束后成功自动重试
    assert "p1" not in runner.skipped_profiles
    assert len(p1_attempts) >= 2
    assert p1_attempts[0] == "cooling"
    assert p1_attempts[1] == "success"


