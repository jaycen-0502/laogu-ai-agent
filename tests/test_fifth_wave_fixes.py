# -*- coding: utf-8 -*-
"""Regression tests for fifth-wave P0/P1/P2 fixes."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from agent import authenticity_learner as al_mod
from agent.history_pool import PersistentHistoryPool
from agent.rotation_scheduler import GroupRotationRunner
from agent.x_automation_engine import AutomationConfig, XAutomationEngine


def test_rotation_runner_reads_nested_daily_progress():
    class FakeSafety:
        def snapshot(self, profile_id):
            return {
                "daily": {"processed_count": 50, "follows": 50},
                "risk": {"status": "READY"},
            }

    fake_ctrl = SimpleNamespace(
        get_profile_task_config=lambda pid: {"daily_task_limit": 50, "daily_follows_limit": 0},
        registry=SimpleNamespace(get=lambda pid: SimpleNamespace(profile_name="AccountA")),
        automation_safety=FakeSafety(),
    )
    import threading

    runner = GroupRotationRunner.__new__(GroupRotationRunner)
    runner.controller = fake_ctrl
    runner._lock = threading.RLock()
    runner.progress_by_profile = {}

    prog = runner._get_profile_progress("prof-1")
    assert prog["current"] == 50
    assert prog["target"] == 50
    assert prog["percent"] == 100
    assert prog["is_done"] is True


def test_authenticity_learner_preserves_pending_when_callback_returns_none(tmp_path):
    db_file = tmp_path / "learning.db"
    with patch.object(al_mod, "LEARNING_DB_PATH", db_file):
        al_mod.AuthenticityLearner.init_db()
        conn = sqlite3.connect(db_file)
        past = (datetime.now(timezone.utc) - timedelta(hours=60)).strftime("%Y-%m-%d %H:%M:%S")
        anchor = al_mod.ADULT_LIFE_ANCHORS[0]
        conn.execute(
            """
            INSERT INTO interaction_feedback
            (profile_tag, target_handle, action_type, status, interacted_at, check_after, extracted_features)
            VALUES (?, ?, ?, 'pending', ?, ?, ?)
            """,
            ("acc1", "unknown_user", "follow", past, past, json.dumps([anchor])),
        )
        conn.execute(
            """
            INSERT INTO interaction_feedback
            (profile_tag, target_handle, action_type, status, interacted_at, check_after, extracted_features)
            VALUES (?, ?, ?, 'pending', ?, ?, ?)
            """,
            ("acc1", "confirmed_user", "follow", past, past, json.dumps([anchor])),
        )
        conn.commit()
        w_before = conn.execute(
            "SELECT weight FROM learned_features WHERE feature_word = ?", (anchor,)
        ).fetchone()[0]
        conn.close()

        def cb(handle: str):
            if handle == "confirmed_user":
                return True
            return None

        settled = al_mod.AuthenticityLearner.check_and_reinforce_feedback(cb)
        assert settled == 1

        conn = sqlite3.connect(db_file)
        st_unknown = conn.execute(
            "SELECT status FROM interaction_feedback WHERE target_handle = 'unknown_user'"
        ).fetchone()[0]
        st_confirmed = conn.execute(
            "SELECT status FROM interaction_feedback WHERE target_handle = 'confirmed_user'"
        ).fetchone()[0]
        w_after = conn.execute(
            "SELECT weight FROM learned_features WHERE feature_word = ?", (anchor,)
        ).fetchone()[0]
        conn.close()

        assert st_unknown == "pending"
        assert st_confirmed == "followed_back"
        assert w_after == w_before + 3


def test_engine_check_followback_status_handles_confirmed_cached_and_unknown():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222")
    engine._confirmed_followers_set.add("alice_jp")
    engine.user_cache["bob_jp"] = {"followed_by": False}

    assert engine._check_followback_status("@Alice_JP") is True
    assert engine._check_followback_status("bob_jp") is False
    assert engine._check_followback_status("never_seen") is None


def test_cdp_gps_seed_uses_stable_tag_instead_of_cdp_port():
    geo_calls = []

    async def _run_once(cdp_url: str):
        engine = XAutomationEngine(cdp_url=cdp_url)
        engine.tag = "TokyoCoffee01"
        cfg = AutomationConfig(
            cdp_timezone_override_enabled=True,
            cdp_override_timezone="Asia/Tokyo",
            cdp_geolocation_override_enabled=True,
        )

        class FakeCDP:
            async def send(self, method, params=None):
                if method == "Emulation.setGeolocationOverride":
                    geo_calls.append(params)

        class FakeContext:
            async def new_cdp_session(self, page):
                return FakeCDP()

        page = SimpleNamespace(context=FakeContext())
        await engine._ensure_cdp_locale_and_timezone_override(page, cfg)

    asyncio.run(_run_once("http://127.0.0.1:9222"))
    asyncio.run(_run_once("http://127.0.0.1:9555"))
    assert len(geo_calls) == 2
    assert geo_calls[0] == geo_calls[1]


def test_natural_roaming_uses_isolated_sub_page_and_restores_main_page():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222")
    cfg = AutomationConfig(natural_roaming_enabled=True, keyword="東京カフェ")

    roam_page = MagicMock()
    roam_page.close = AsyncMock()
    context = MagicMock()
    context.new_page = AsyncMock(return_value=roam_page)
    main_page = MagicMock()
    main_page.context = context
    main_page.bring_to_front = AsyncMock()

    with (
        patch.object(engine, "_prepare_sub_page", new=AsyncMock()) as mock_prep,
        patch.object(engine, "_browse_home_feed", new=AsyncMock(return_value=2)) as mock_browse,
        patch.object(engine, "navigate_to_keyword_search", new=AsyncMock()) as mock_nav,
    ):
        likes = asyncio.run(engine._execute_natural_roaming(main_page, cfg))

    assert likes == 2
    mock_prep.assert_awaited_once_with(roam_page, cfg)
    mock_browse.assert_awaited_once_with(roam_page, cfg)
    mock_nav.assert_not_awaited()
    roam_page.close.assert_awaited_once()
    main_page.bring_to_front.assert_awaited_once()


def test_evaluate_time_window_supports_target_iana_timezone():
    # 01:00 UTC is 10:00 in Asia/Tokyo (morning window), 20:00 previous day in America/New_York (evening EST)
    utc_moment = datetime(2026, 11, 26, 1, 0, tzinfo=timezone.utc)
    ok_tokyo, label_tokyo, _ = XAutomationEngine.evaluate_time_window(
        0, 50, now=utc_moment, tz_name="Asia/Tokyo"
    )
    ok_ny, label_ny, _ = XAutomationEngine.evaluate_time_window(
        0, 50, now=utc_moment, tz_name="America/New_York"
    )
    assert ok_tokyo is True and "上午" in label_tokyo
    assert ok_ny is True and "晚间" in label_ny

    # Invalid tz_name safely falls back to UTC+8 without raising
    ok_fallback, _, _ = XAutomationEngine.evaluate_time_window(
        0, 50, now=utc_moment, tz_name="Invalid/Zone_Name"
    )
    assert ok_fallback is True


def test_history_pool_uses_mtime_cache_and_compact_json(tmp_path):
    pool_file = tmp_path / "pool.json"
    pool = PersistentHistoryPool(pool_file)
    pool.mark_visited("acc1", "TargetOne")

    raw_text = pool_file.read_text(encoding="utf-8")
    assert "\n" not in raw_text  # compact single-line JSON without indent=2

    with patch.object(pool, "_clean_and_load", wraps=pool._clean_and_load) as spy_load:
        assert pool.is_visited("acc1", "targetone") is True
        assert pool.is_visited("acc1", "other") is False
        assert spy_load.call_count == 0
