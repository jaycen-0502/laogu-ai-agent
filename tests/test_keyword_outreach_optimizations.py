# -*- coding: utf-8 -*-
"""Focused unit tests for keyword outreach, anti-risk, and authenticity optimizations."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agent.authenticity_learner import AuthenticityLearner
from agent.x_automation_engine import (
    AutomationConfig,
    RateLimitPause,
    XAutomationEngine,
    _detect_reply_language,
    generate_ai_reply,
)


def test_authenticity_learner_reciprocal_and_multilingual(tmp_path, monkeypatch):
    monkeypatch.setattr("agent.authenticity_learner.LEARNING_DB_PATH", str(tmp_path / "learn.db"))

    # Reciprocal small English account (60 followers / 250 following) must pass cleanly
    ok, score, reason, feats = AuthenticityLearner.evaluate_profile_authenticity(
        handle="casual_dev",
        bio="Morning coffee & coding on weekend",
        tweets=["Grabbed coffee before commute", "Weekend hiking trip was great"],
        follower_count=60,
        following_count=250,
    )
    assert ok is True
    assert score >= 60
    assert any(f.lower() in {"coffee", "weekend", "coding", "morning", "commute"} for f in feats)

    # Extreme one-way celebrity broadcaster (followers / following > 4.0) should fail
    ok_vip, score_vip, reason_vip, _ = AuthenticityLearner.evaluate_profile_authenticity(
        handle="mega_vip",
        bio="Morning coffee lifestyle",
        tweets=["Great coffee today"],
        follower_count=5000,
        following_count=50,
    )
    assert ok_vip is False
    assert score_vip <= 40
    assert "大V" in reason_vip or "比" in reason_vip


def test_reply_language_detection_and_no_template_fallback():
    assert _detect_reply_language("今日のランチはラーメン食べた") == "ja"
    assert _detect_reply_language("今天周末去探店喝咖啡了") == "zh"
    assert _detect_reply_language("Morning coffee and coding before work") == "en"

    # Empty / too short returns ""
    assert generate_ai_reply("ok") == ""

    # When API backends are unavailable, must return "" rather than hardcoded Japanese spam
    with patch("agent.x_automation_engine.fetch_remote_router_config", return_value={}), \
         patch("agent.x_automation_engine._call_backend_ai_generation", side_effect=RuntimeError("offline")):
        assert generate_ai_reply("Morning walk was super refreshing today") == ""


@pytest.mark.anyio
async def test_do_ai_comment_reply_skips_when_ai_returns_empty():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
    engine._active_config = AutomationConfig(allow_reply=True, ai_reply_ratio=1.0)
    article = AsyncMock()
    article.inner_text = AsyncMock(return_value="Just finished morning coffee")
    reply_btn = AsyncMock()
    article.query_selector = AsyncMock(return_value=reply_btn)
    page = AsyncMock()

    with patch("agent.x_automation_engine.generate_ai_reply", return_value=""):
        res = await engine._do_ai_comment_reply(page, article, "post:1")
    assert res is False
    assert engine._consecutive_ai_failures == 1
    reply_btn.click.assert_not_called()


@pytest.mark.anyio
async def test_silent_rejection_streak_triggers_circuit_break():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
    page = AsyncMock()
    with patch.object(engine, "_capture_risk_snapshot", AsyncMock()), \
         patch.object(engine, "_dispatch_risk_alert_telegram"):
        # First silent rejection increments streak without tripping
        await engine._handle_follow_verification_outcome(page, "u1", False, "SILENT_REJECTION")
        assert engine._consecutive_silent_rejections == 1

        # Successful follow resets streak
        await engine._handle_follow_verification_outcome(page, "u2", True, "CONFIRMED")
        assert engine._consecutive_silent_rejections == 0

        # Two consecutive silent rejections trip circuit breaker
        await engine._handle_follow_verification_outcome(page, "u3", False, "SILENT_REJECTION")
        with pytest.raises(RateLimitPause):
            await engine._handle_follow_verification_outcome(page, "u4", False, "SILENT_REJECTION")


@pytest.mark.anyio
async def test_cdp_timezone_auto_probe_failure_keeps_native_tz():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
    page = MagicMock()
    context = MagicMock()
    context.new_cdp_session = AsyncMock()
    page.context = context
    page.evaluate = AsyncMock(side_effect=["Asia/Shanghai", None])

    cfg = AutomationConfig.from_mapping({
        "cdp_timezone_override_enabled": True,
        "cdp_override_timezone": "auto",
    })
    await engine._ensure_cdp_locale_and_timezone_override(page, cfg)
    context.new_cdp_session.assert_not_called()


@pytest.mark.anyio
async def test_video_blocking_preserves_ts_script_chunks():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
    cdp = AsyncMock()
    context = MagicMock()
    context.new_cdp_session = AsyncMock(return_value=cdp)
    page = MagicMock()
    page.context = context
    page.route = AsyncMock()

    await engine._ensure_video_stream_blocking(page, AutomationConfig(block_video_streams=True))
    route_pattern = page.route.call_args[0][0]
    assert route_pattern.search("https://video.twimg.com/ext_tw_video/1.m3u8")
    assert route_pattern.search("https://example.com/clip.mp4")
    assert route_pattern.search("https://abs.twimg.com/responsive-web/client-web/main.123.ts") is None


def test_session_fifo_dedup_evicts_oldest():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
    for idx in range(10005):
        engine._mark_session_processed(f"user_{idx}")
    assert len(engine._session_processed_handles) <= 10000
    assert "user_0" not in engine._session_processed_handles
    assert "user_10004" in engine._session_processed_handles


def test_scout_cache_followed_by_engagement_and_scoring():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
    payload = {
        "data": {
            "timeline": [
                {
                    "tweet_results": {
                        "result": {
                            "__typename": "Tweet",
                            "legacy": {
                                "full_text": "Evening coffee walk",
                                "favorite_count": 3,
                                "retweet_count": 1,
                                "reply_count": 1,
                            },
                            "core": {
                                "user_results": {
                                    "result": {
                                        "__typename": "User",
                                        "core": {
                                            "screen_name": "active_newbie",
                                            "name": "Newbie",
                                            "created_at": "Tue Oct 10 10:00:00 +0000 2023",
                                        },
                                        "relationship_counts": {"followers": 10, "following": 45},
                                        "relationship_perspectives": {"followed_by": True, "following": False},
                                        "tweet_counts": {"tweets": 12},
                                        "profile_bio": {"description": "Daily coffee logs"},
                                    }
                                }
                            },
                        }
                    }
                }
            ]
        }
    }

    cfg = AutomationConfig.from_mapping({
        "max_engagement_threshold": 50,
        "graphql_scout_filter_enabled": True,
        "warmup_ramp_enabled": True,
        "casual_tweet_enabled": True,
        "casual_tweet_topic": "coffee",
    })
    assert cfg.warmup_ramp_enabled is True
    assert cfg.casual_tweet_enabled is True
    assert cfg.casual_tweet_topic == "coffee"

    count = engine._parse_and_cache_scout_candidates(payload, cfg)
    assert count == 1
    assert engine.user_cache["active_newbie"]["followed_by"] is True
    assert engine.user_cache["active_newbie"]["created_at"] != ""
    assert "active_newbie" in engine._scout_candidates

    # Engagement limit enforced
    high_eng_cfg = AutomationConfig.from_mapping({"max_engagement_threshold": 4})
    passed, reason = engine._evaluate_scout_candidate(engine._scout_candidates["active_newbie"], high_eng_cfg)
    assert passed is False
    assert "总互动" in reason

    # Priority scoring prefers reciprocal low-engagement user over one-way larger account
    s_good = engine._score_scout_candidate({"followers_count": 50, "friends_count": 80, "favorite_count": 2})
    s_weak = engine._score_scout_candidate({"followers_count": 900, "friends_count": 150, "favorite_count": 18})
    assert s_good > s_weak


def test_weighted_keyword_selection_favors_productive_keywords():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
    engine._keyword_stats = {
        "coffee": {"runs": 3, "follows": 12, "empty_streak": 0},
        "dead_kw": {"runs": 3, "follows": 0, "empty_streak": 5},
    }
    picks = [engine._select_next_keyword(["coffee", "dead_kw"], batch_index=5) for _ in range(100)]
    assert picks.count("coffee") > picks.count("dead_kw")


def test_generate_casual_tweet_uses_standalone_prompt_and_never_calls_icebreaker():
    from unittest.mock import MagicMock, patch
    import agent.x_automation_engine as x_engine

    x_engine._RECENT_CASUAL_TWEETS_CACHE.clear()
    with (
        patch.object(x_engine, "fetch_remote_router_config", new=MagicMock(return_value={"api_key": "", "base_url": ""})),
        patch.object(x_engine, "_call_backend_ai_generation", new=MagicMock(return_value="bad")) as mock_backend,
        patch.object(x_engine, "_call_openai_compatible_api", new=MagicMock(return_value="unused")) as mock_openai,
    ):
        res_empty = x_engine.generate_casual_tweet(topic="cafe", custom_api_key="")
        assert res_empty == ""
        mock_backend.assert_not_called()
        mock_openai.assert_not_called()

    with (
        patch.object(x_engine, "fetch_remote_router_config", new=MagicMock(return_value={"api_key": "", "base_url": "https://api.example.com/v1"})),
        patch.object(x_engine, "_call_backend_ai_generation", new=MagicMock(return_value="bad")) as mock_backend,
        patch.object(
            x_engine,
            "_call_openai_compatible_api",
            new=MagicMock(return_value="朝からおいしいコーヒー飲めて最高 #カフェ #朝活"),
        ) as mock_openai,
    ):
        res_text = x_engine.generate_casual_tweet(topic="コーヒー", custom_api_key="test-key")
        assert res_text == "朝からおいしいコーヒー飲めて最高"
        mock_backend.assert_not_called()
        mock_openai.assert_called_once()
        call_blob = f"{mock_openai.call_args.args} {mock_openai.call_args.kwargs}".lower()
        assert "icebreaker" not in call_blob
        assert "generate-icebreaker" not in call_blob


def test_same_day_risk_pause_escalation():
    from agent.x_automation_engine import XAutomationEngine

    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
    assert engine._next_risk_pause_seconds(900) == 900
    assert engine._next_risk_pause_seconds(900) == 3600
    assert engine._next_risk_pause_seconds(900) == 7200
    assert engine._next_risk_pause_seconds(900) == 7200

    fresh_engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
    assert fresh_engine._next_risk_pause_seconds(1800) == 1800
    assert fresh_engine._next_risk_pause_seconds(1800) == 3600


def test_evaluate_scout_candidate_conservative_spam_filters():
    from datetime import datetime, timedelta, timezone
    from agent.x_automation_engine import AutomationConfig, XAutomationEngine

    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
    cfg = AutomationConfig.from_mapping({"filter_bot_accounts": True, "max_engagement_threshold": 0})

    five_days_ago = (datetime.now(timezone.utc) - timedelta(days=5)).strftime("%a %b %d %H:%M:%S +0000 %Y")
    one_day_ago = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%a %b %d %H:%M:%S +0000 %Y")

    base_cand = {
        "handle": "normal_user",
        "name": "みか",
        "bio": "カフェ巡りと読書が好きです。のんびり記録。",
        "tweet_text": "今日はいい天気ですね #カフェ #コーヒー #読書 #日常",
        "followers_count": 120,
        "friends_count": 180,
        "statuses_count": 60,
        "favorite_count": 1,
        "retweet_count": 0,
        "reply_count": 0,
        "created_at": five_days_ago,
        "has_default_avatar": False,
        "followed_by": False,
    }
    ok_normal, reason_normal = engine._evaluate_scout_candidate(dict(base_cand), cfg)
    assert ok_normal is True, f"unexpected rejection for normal 5-day candidate: {reason_normal}"

    new_acct = dict(base_cand, handle="brand_new_bot", created_at=one_day_ago)
    ok_new, _ = engine._evaluate_scout_candidate(new_acct, cfg)
    assert ok_new is False

    mass_follow_bot = dict(base_cand, handle="mass_follow_bot", friends_count=4000, followers_count=100)
    ok_mass, _ = engine._evaluate_scout_candidate(mass_follow_bot, cfg)
    assert ok_mass is False

    tag_spammer = dict(
        base_cand,
        handle="tag_spam_bot",
        tweet_text="チェックしてね #tag1 #tag2 #tag3 #tag4 #tag5 #tag6",
    )
    ok_tags, _ = engine._evaluate_scout_candidate(tag_spammer, cfg)
    assert ok_tags is False


def test_profile_interaction_scrolls_past_rts_and_never_skips_qualified_blogger():
    import asyncio
    from unittest.mock import AsyncMock, patch
    import agent.x_automation_engine as x_engine
    from agent.x_automation_engine import AutomationConfig, XAutomationEngine

    class _FakeNode:
        def __init__(self, text="", attrs=None, children=None):
            self._text = text
            self._attrs = attrs or {}
            self._children = children or {}

        async def inner_text(self):
            return self._text

        async def get_attribute(self, name):
            return self._attrs.get(name)

        async def query_selector(self, selector):
            return self._children.get(selector)

        async def scroll_into_view_if_needed(self, timeout=1500):
            return None

        async def is_visible(self):
            return True

    def _make_repost(idx):
        return _FakeNode(
            children={
                'span[data-testid="socialContext"]': _FakeNode(text="Reposted by someone"),
            }
        )

    def _make_original(idx, liked_tracker):
        like_btn = _FakeNode(attrs={"data-testid": "like", "aria-label": "Like"})
        like_btn._article_idx = idx
        liked_tracker.append(like_btn)
        return _FakeNode(
            children={
                'button[data-testid="like"]': like_btn,
            }
        )

    class _FakePage:
        def __init__(self, article_batches):
            self.url = "https://x.com/target_user"
            self._article_batches = article_batches
            self._article_calls = 0
            self.follow_btn = _FakeNode(attrs={"data-testid": "123-follow", "aria-label": "Follow @target_user"})
            self.clicked_targets = []

        async def query_selector(self, selector):
            if "-follow" in selector:
                return self.follow_btn
            return None

        async def query_selector_all(self, selector):
            if selector == "article":
                idx = min(self._article_calls, len(self._article_batches) - 1)
                self._article_calls += 1
                return self._article_batches[idx]
            return []

        async def evaluate(self, *args, **kwargs):
            return ""

    async def _run():
        # Case 1: top 6 are retweets, 7th article (after scroll) is original post -> should like it AND follow
        liked_tracker = []
        reposts = [_make_repost(i) for i in range(6)]
        with_7th_original = list(reposts) + [_make_original(6, liked_tracker)]
        page_scroll = _FakePage([reposts, with_7th_original])

        engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
        engine._active_config = AutomationConfig.from_mapping({"allow_like": True, "allow_reply": False})
        engine.user_cache["target_user"] = {"followed_by": True}

        async def _fake_click(_page, elem, *_args, **_kwargs):
            page_scroll.clicked_targets.append(elem)
            return True

        with (
            patch.object(x_engine, "is_element_fully_loaded", new=AsyncMock(return_value=True)),
            patch.object(x_engine, "safe_human_click", side_effect=_fake_click),
            patch.object(engine, "_is_promoted_tweet", new=AsyncMock(return_value=False)),
            patch.object(engine, "_article_target_key", new=AsyncMock(return_value="status:1001")),
            patch.object(engine, "_allow_action", new=AsyncMock(return_value=True)),
            patch.object(engine, "_record_action"),
            patch.object(engine, "_scroll_with_control", new=AsyncMock()) as mock_scroll,
            patch.object(engine, "_sleep_with_control", new=AsyncMock()),
            patch.object(engine, "_verify_follow_success", new=AsyncMock(return_value=(True, "ok"))),
            patch.object(engine, "_handle_follow_verification_outcome", new=AsyncMock()),
            patch.object(x_engine.asyncio, "sleep", new=AsyncMock()),
        ):
            followed, likes = await engine._interact_on_profile_page_simple(page_scroll, "target_user")
            assert followed is True
            assert likes >= 1
            assert any(btn in page_scroll.clicked_targets for btn in liked_tracker)
            assert page_scroll.follow_btn in page_scroll.clicked_targets
            assert mock_scroll.await_count >= 1

        # Case 2: even if top 14 are ALL retweets (0 likes), qualified blogger MUST still be followed
        only_reposts = [_make_repost(i) for i in range(8)]
        page_no_orig = _FakePage([only_reposts, only_reposts])
        engine2 = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
        engine2._active_config = AutomationConfig.from_mapping({"allow_like": True, "allow_reply": False})

        async def _fake_click2(_page, elem, *_args, **_kwargs):
            page_no_orig.clicked_targets.append(elem)
            return True

        with (
            patch.object(x_engine, "is_element_fully_loaded", new=AsyncMock(return_value=True)),
            patch.object(x_engine, "safe_human_click", side_effect=_fake_click2),
            patch.object(engine2, "_is_promoted_tweet", new=AsyncMock(return_value=False)),
            patch.object(engine2, "_allow_action", new=AsyncMock(return_value=True)),
            patch.object(engine2, "_record_action"),
            patch.object(engine2, "_scroll_with_control", new=AsyncMock()),
            patch.object(engine2, "_sleep_with_control", new=AsyncMock()),
            patch.object(engine2, "_verify_follow_success", new=AsyncMock(return_value=(True, "ok"))),
            patch.object(engine2, "_handle_follow_verification_outcome", new=AsyncMock()),
            patch.object(x_engine.asyncio, "sleep", new=AsyncMock()),
        ):
            followed2, likes2 = await engine2._interact_on_profile_page_simple(page_no_orig, "rt_only_user")
            assert followed2 is True
            assert likes2 == 0
            assert page_no_orig.follow_btn in page_no_orig.clicked_targets

    asyncio.run(_run())


def test_navigate_to_keyword_search_uses_searchbox_when_ready_and_keeps_home_for_empty():
    import asyncio
    from unittest.mock import AsyncMock, MagicMock, patch
    import agent.x_automation_engine as x_engine
    from agent.x_automation_engine import XAutomationEngine

    async def _run():
        # Empty keyword -> strict https://x.com/home goto contract
        engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222/dummy")
        page_empty = MagicMock()
        page_empty.url = "https://x.com/explore"
        page_empty.goto = AsyncMock()
        page_empty.wait_for_selector = AsyncMock()
        with patch.object(x_engine.asyncio, "sleep", new=AsyncMock()):
            await engine.navigate_to_keyword_search(page_empty, "")
        page_empty.goto.assert_awaited_once_with("https://x.com/home", wait_until="load", timeout=25000)

        # Non-empty keyword on x.com with visible SearchBox -> types into box instead of jumping straight to search URL
        search_box = MagicMock()
        search_box.is_visible = AsyncMock(return_value=True)
        latest_tab = MagicMock()
        page_box = MagicMock()
        page_box.url = "https://x.com/home"
        page_box.goto = AsyncMock()
        page_box.wait_for_selector = AsyncMock()
        page_box.keyboard = MagicMock()
        page_box.keyboard.press = AsyncMock()

        async def _qs(sel):
            if "SearchBox_Search_Input" in sel:
                return search_box
            if "f=live" in sel:
                return latest_tab
            return None

        page_box.query_selector = AsyncMock(side_effect=_qs)
        with (
            patch.object(x_engine, "is_element_fully_loaded", new=AsyncMock(return_value=True)),
            patch.object(x_engine, "safe_human_click", new=AsyncMock(return_value=True)),
            patch.object(x_engine, "human_type_text", new=AsyncMock()) as mock_type,
            patch.object(x_engine.asyncio, "sleep", new=AsyncMock()),
            patch.object(x_engine.random, "random", return_value=0.1),
        ):
            await engine.navigate_to_keyword_search(page_box, "カフェ")
        mock_type.assert_awaited_once()
        page_box.keyboard.press.assert_any_await("Enter")
        page_box.goto.assert_not_awaited()

    asyncio.run(_run())


