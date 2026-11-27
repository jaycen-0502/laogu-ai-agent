# -*- coding: utf-8 -*-
"""第六波高阶转化增强与多开错峰单测验证."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from PySide6.QtWidgets import QApplication


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_recent_message_guard_similarity_and_isolation() -> None:
    from agent.x_automation_engine import _RecentMessageGuard

    guard = _RecentMessageGuard(maxlen=40)
    guard.record("はじめまして！カフェの投稿とても素敵ですね✨", account_key="acct_a")

    # 完全重复或仅改动 1~2 个字符/标点的相似句（>= 0.72）应被拦截
    assert guard.is_too_similar("はじめまして！カフェの投稿とても素敵ですね😊", threshold=0.72, account_key="acct_a") is True
    # 表达完全不同的新句式应放行
    assert guard.is_too_similar("東京のお散歩写真すごく綺麗で思わずフォローしました！", threshold=0.72, account_key="acct_a") is False
    # 账号隔离：acct_b 不应被 acct_a 的历史记录误拦
    assert guard.is_too_similar("はじめまして！カフェの投稿とても素敵ですね✨", threshold=0.72, account_key="acct_b") is False

    # 全局队列（不传 account_key）验证 maxlen 上限与防复读
    for idx in range(45):
        guard.record(f"unique template message number {idx} with random tail {idx * 17}")
    assert len(guard._history) == 40


def test_recent_dm_guard_retries_and_records_on_send(monkeypatch) -> None:
    from agent import x_automation_engine as eng_mod

    guard = eng_mod._RecentMessageGuard(maxlen=40)
    guard.record("はじめまして！投稿素敵ですね✨", account_key="tag_retry")
    monkeypatch.setattr(eng_mod, "_RECENT_DM_GUARD", guard)

    calls: list[dict[str, object]] = []
    responses = [
        "はじめまして！投稿素敵ですね😊",  # 高相似触发第 1 次重抽
        "はじめまして！投稿素敵ですね！",  # 仍高相似触发第 2 次重抽
        "東京で美味しいラーメン巡りしてるんですね、素敵です🙌",  # 全新句式通过
    ]

    def fake_gen(*args, **kwargs):
        idx = len(calls)
        calls.append({"args": args, "kwargs": kwargs})
        return responses[min(idx, len(responses) - 1)]

    monkeypatch.setattr(eng_mod, "generate_ai_dm_icebreaker", fake_gen)

    engine = eng_mod.XAutomationEngine(cdp_url="http://127.0.0.1:9222")
    engine.tag = "tag_retry"
    engine._active_config = eng_mod.AutomationConfig.from_mapping(
        {"account_tag": "tag_retry", "ai_persona": {"temperature": 0.85}}
    )
    engine._allow_action = AsyncMock(return_value=True)
    engine._locate_dm_composer = AsyncMock(return_value=object())
    engine._send_dm_with_human_bursting = AsyncMock(return_value=True)
    engine._record_action = MagicMock()

    dm_btn = SimpleNamespace(
        get_attribute=AsyncMock(return_value=None),
    )
    page = SimpleNamespace(
        query_selector=AsyncMock(side_effect=[dm_btn, None]),
        wait_for_selector=AsyncMock(return_value=dm_btn),
    )
    monkeypatch.setattr(eng_mod, "safe_human_click", AsyncMock(return_value=True))
    monkeypatch.setattr(eng_mod.asyncio, "sleep", AsyncMock())

    loop = asyncio.new_event_loop()
    try:
        ok = loop.run_until_complete(engine._send_ai_dm_icebreaker(page, "target_bob"))
    finally:
        loop.close()

    assert ok is True
    assert len(calls) == 3
    # 重试时应提升温度并附带防复读提示
    assert float(calls[1]["args"][7]) > 0.85
    assert "不要重复" in str(calls[1]["args"][8])
    assert guard.is_too_similar("東京で美味しいラーメン巡りしてるんですね、素敵です🙌", account_key="tag_retry") is True


def test_source_conversion_ranking_and_telegram_report(tmp_path, monkeypatch) -> None:
    from agent import authenticity_learner as al_mod
    from agent.telegram_notifier import TelegramNotifier

    db_file = tmp_path / "legacy_learning.db"
    # 模拟老数据库表结构（不含 source_tag 列）以验证自动平滑迁移
    conn = sqlite3.connect(db_file)
    with conn:
        conn.execute(
            """
            CREATE TABLE interaction_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_tag TEXT NOT NULL,
                target_handle TEXT NOT NULL,
                action_type TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                interacted_at DATETIME NOT NULL,
                check_after DATETIME NOT NULL,
                extracted_features TEXT,
                settled_at DATETIME
            );
            """
        )
    conn.close()

    monkeypatch.setattr(al_mod, "LEARNING_DB_PATH", str(db_file))
    Learner = al_mod.AuthenticityLearner
    Learner.init_db()

    # 写入两组不同来源的互动记录
    for idx in range(4):
        Learner.record_interacted_candidate("acct1", f"creator_u{idx}", "follow", ["コーヒー"], source_tag="creator:@alice")
    for idx in range(2):
        Learner.record_interacted_candidate("acct1", f"kw_u{idx}", "follow", ["ラーメン"], source_tag="kw:tokyo")

    now_utc = datetime.now(timezone.utc)
    old_ts = (now_utc - timedelta(days=12)).strftime("%Y-%m-%d %H:%M:%S")
    # 插入超期（12天前）记录应被近7天窗口排除
    Learner.record_interacted_candidate("acct1", "stale_u", "follow", [], source_tag="kw:old_stale")

    conn = sqlite3.connect(db_file)
    with conn:
        # creator:@alice -> 3 followed_back, 1 ignored => 75.0%
        conn.execute("UPDATE interaction_feedback SET status='followed_back' WHERE target_handle IN ('creator_u0','creator_u1','creator_u2')")
        conn.execute("UPDATE interaction_feedback SET status='ignored' WHERE target_handle='creator_u3'")
        # kw:tokyo -> 1 followed_back, 1 ignored => 50.0%
        conn.execute("UPDATE interaction_feedback SET status='followed_back' WHERE target_handle='kw_u0'")
        conn.execute("UPDATE interaction_feedback SET status='ignored' WHERE target_handle='kw_u1'")
        # stale -> outside 7d window
        conn.execute("UPDATE interaction_feedback SET status='followed_back', interacted_at=? WHERE target_handle='stale_u'", (old_ts,))
    conn.close()

    ranking = Learner.get_source_conversion_ranking(days=7, limit=10)
    assert len(ranking) == 2
    assert ranking[0]["source_tag"] == "creator:@alice"
    assert ranking[0]["total_followed"] == 4
    assert ranking[0]["followed_back"] == 3
    assert ranking[0]["conversion_rate_pct"] == 75.0
    assert ranking[1]["source_tag"] == "kw:tokyo"
    assert ranking[1]["conversion_rate_pct"] == 50.0

    report = TelegramNotifier.build_summary_report([{"name": "号1", "handle": "u1", "follows": 4, "likes": 8, "scanned": 12}])
    assert "近7天高回关来源 Top 5" in report
    assert "creator:@alice" in report
    assert "75.0%" in report


def test_staggered_batch_launch_and_stop_cancellation() -> None:
    from desktop.main_window import MainWindow

    _app()
    ctrl = MagicMock()
    ctrl.settings = MagicMock()
    ctrl.settings.log_file = ""
    ctrl.settings.profile_snapshot_file = ""
    ctrl.server_agent_status.return_value = {}
    ctrl.accounts_data.return_value = []
    ctrl.get_blacklist_config.return_value = {"enabled": True, "blacklist_words": []}
    ctrl.get_telegram_config.return_value = {"enabled": True, "chat_id": "123456"}
    ctrl.list_profile_groups.return_value = []
    ctrl.runtime_config = MagicMock()
    ctrl.runtime_config.accounts_data = []
    win = MainWindow(ctrl)
    try:
        launched: list[str] = []

        # 单账号应 0 延迟立即启动且不产生等待定时器
        win.start_profiles_staggered(["p1"], launched.append, min_gap_sec=25, max_gap_sec=75)
        assert launched == ["p1"]
        assert len(win._stagger_timers) == 0

        # 多账号：第 1 个立即启动，第 2/3 个按 25~75 秒累计错峰排期
        launched.clear()
        scheduled_count = win.start_profiles_staggered(["a1", "a2", "a3"], launched.append, min_gap_sec=25, max_gap_sec=75)
        assert scheduled_count == 3
        assert launched == ["a1"]
        assert len(win._stagger_timers) == 2
        t1_ms = win._stagger_timers[0].interval()
        t2_ms = win._stagger_timers[1].interval()
        assert 25_000 <= t1_ms <= 75_000
        assert 25_000 <= (t2_ms - t1_ms) <= 75_000

        # 触发全部停止：必须立即取消并清空所有尚未触发的错峰队列
        win._run_profile_action = MagicMock()
        win.stop_all()
        assert len(win._stagger_timers) == 0
        assert launched == ["a1"]
    finally:
        win.close()


def test_harvest_creator_recent_repliers_filters_and_tags(monkeypatch) -> None:
    from agent.x_automation_engine import AutomationConfig, XAutomationEngine

    class MockEl:
        def __init__(self, text: str = "", href: str = "", children: dict[str, list] | None = None):
            self._text = text
            self._href = href
            self._children = children or {}

        async def inner_text(self):
            return self._text

        async def get_attribute(self, name: str):
            return self._href if name == "href" else None

        async def query_selector(self, sel: str):
            items = self._children.get(sel, [])
            return items[0] if items else None

        async def query_selector_all(self, sel: str):
            return self._children.get(sel, [])

    pinned_art = MockEl(
        children={
            '[data-testid="socialContext"]': [MockEl("Pinned")],
            'a[href*="/status/"]': [MockEl(href="/bigcreator/status/100")],
        }
    )
    orig_art_1 = MockEl(
        children={
            'a[href*="/status/"]': [MockEl(href="/bigcreator/status/201")],
        }
    )
    orig_art_2 = MockEl(
        children={
            'a[href*="/status/"]': [MockEl(href="/bigcreator/status/202")],
        }
    )

    reply_ok = MockEl(
        text="Alice\n@alice_active\nNice post!",
        children={'div[data-testid="User-Name"] a[href^="/"]': [MockEl(href="/alice_active")]},
    )
    reply_creator = MockEl(
        text="Big Creator\n@bigcreator\nThanks!",
        children={'div[data-testid="User-Name"] a[href^="/"]': [MockEl(href="/bigcreator")]},
    )
    reply_locked = MockEl(
        text="Locked\n@locked_u\nHi",
        children={
            'svg[data-testid="icon-lock"]': [MockEl()],
            'div[data-testid="User-Name"] a[href^="/"]': [MockEl(href="/locked_u")],
        },
    )
    reply_ok_2 = MockEl(
        text="Bob\n@bob_active\nAgreed!",
        children={'div[data-testid="User-Name"] a[href^="/"]': [MockEl(href="/bob_active")]},
    )

    current_url = {"val": ""}
    closed_flag = {"closed": False}

    class MockSubPage:
        async def query_selector_all(self, sel: str):
            if sel == "article":
                if current_url["val"].endswith("/bigcreator"):
                    return [pinned_art, orig_art_1, orig_art_2]
                if "/status/201" in current_url["val"]:
                    return [orig_art_1, reply_creator, reply_locked, reply_ok]
                if "/status/202" in current_url["val"]:
                    return [orig_art_2, reply_ok_2]
            return []

        async def close(self):
            closed_flag["closed"] = True

    sub_page = MockSubPage()
    main_page = SimpleNamespace(
        context=SimpleNamespace(new_page=AsyncMock(return_value=sub_page)),
    )

    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222")
    engine.tag = "test_acct"
    engine.my_username = "self_bot"
    engine._prepare_sub_page = AsyncMock()
    engine._ensure_page_focus_emulation = AsyncMock()
    engine._is_promoted_tweet = AsyncMock(return_value=False)
    engine._scroll_with_control = AsyncMock()

    async def fake_goto(_p, url: str, timeout: int = 15000):
        current_url["val"] = url

    engine._safe_goto = fake_goto
    monkeypatch.setattr("agent.x_automation_engine.asyncio.sleep", AsyncMock())

    cfg = AutomationConfig.from_mapping({"outreach_mode": "target_followers", "target_creators": ["bigcreator"]})
    assert cfg.target_repliers_first is True

    loop = asyncio.new_event_loop()
    try:
        repliers = loop.run_until_complete(engine._harvest_creator_recent_repliers(main_page, "bigcreator", cfg, max_candidates=10))
    finally:
        loop.close()

    assert repliers == ["alice_active", "bob_active"]
    assert closed_flag["closed"] is True
    assert engine._current_source_tag(cfg, creator_handle="bigcreator") == "creator:@bigcreator"
    kw_cfg = AutomationConfig.from_mapping({"outreach_mode": "keyword", "keyword": "tokyo_coffee"})
    assert engine._current_source_tag(kw_cfg) == "kw:tokyo_coffee"
