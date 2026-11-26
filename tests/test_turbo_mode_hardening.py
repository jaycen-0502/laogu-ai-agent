# -*- coding: utf-8 -*-
"""Unit tests verifying turbo mode cooldown, circuit breaker, and camouflage like."""
import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch
import unittest
from agent.x_automation_engine import XAutomationEngine
from agent.vision_inspector import VisionInspector


class TestTurboModeHardening(unittest.TestCase):

    def test_turbo_cooldown_base_distribution(self):
        """Verify turbo mode cooldown uses right-skewed Poisson-like distribution."""
        engine = XAutomationEngine(cdp_url="http://127.0.0.1:9999")
        cooldowns = []
        for _ in range(30):
            engine._sliding_window_actions.clear()
            cd, tag = engine._calculate_turbo_cooldown()
            cooldowns.append(cd)
        self.assertTrue(all(14.0 <= cd <= 36.0 for cd in cooldowns))
        engine._sliding_window_actions.clear()

    def test_turbo_cooldown_sliding_window_damping(self):
        """Verify turbo mode applies damping when action density >= 4 in 15 minutes."""
        engine = XAutomationEngine(cdp_url="http://127.0.0.1:9999")
        now = time.time()
        # Inject 4 actions in last 5 minutes
        engine._sliding_window_actions = [now - 200, now - 150, now - 100, now - 50]

        cd, tag = engine._calculate_turbo_cooldown()
        self.assertGreaterEqual(cd, 17.0)  # Base + damping
        self.assertIn("动态阻尼生效", tag)

    def test_turbo_cooldown_circuit_breaker_on_api_error(self):
        """Verify turbo mode enters circuit breaker protection when API error occurs."""
        engine = XAutomationEngine(cdp_url="http://127.0.0.1:9999")
        engine._last_api_error_time = time.time() - 30.0  # Error happened 30s ago

        cd, tag = engine._calculate_turbo_cooldown()
        self.assertGreaterEqual(cd, 40.0)
        self.assertIn("熔断降速保护", tag)

    def test_camouflage_like_safety_guard(self):
        """Verify camouflage like strictly skips nsfw, spam, mental health, and blacklist."""
        async def _run():
            engine = XAutomationEngine(cdp_url="http://127.0.0.1:9999")
            page = MagicMock()
            article = MagicMock()

            # Malicious reasons must return 0 immediately without touching element
            res1 = await engine._maybe_camouflage_like(page, article, "user1", "色情/黄推账号")
            self.assertEqual(res1, 0)

            res2 = await engine._maybe_camouflage_like(page, article, "user2", "命中黑名单敏感词 (特征: 副業)")
            self.assertEqual(res2, 0)

            res3 = await engine._maybe_camouflage_like(page, article, "user3", "抑郁/自残倾向")
            self.assertEqual(res3, 0)

        asyncio.run(_run())

    def test_vision_inspector_expanded_poster_ad_keywords(self):
        """Verify expanded poster and flyer detection in VisionInspector."""
        inspector = VisionInspector()

        # Poster / flyer / ad alts should be rejected
        rejected, reason = inspector.inspect_local_heuristics(
            avatar_url="https://pbs.twimg.com/profile_images/123/avatar.jpg",
            image_alts=["新春キャンペーン チラシ ポスター"]
        )
        self.assertFalse(rejected)
        self.assertIn("广告海报", reason)

        rejected2, reason2 = inspector.inspect_local_heuristics(
            avatar_url="https://pbs.twimg.com/profile_images/123/avatar.jpg",
            image_alts=["Event flyer QR code for registration"]
        )
        self.assertFalse(rejected2)
        self.assertIn("广告海报", reason2)

        # Car alt should pass with high score
        passed, reason3 = inspector.inspect_local_heuristics(
            avatar_url="https://pbs.twimg.com/profile_images/123/avatar.jpg",
            image_alts=["ガレージで洗车した爱车"]
        )
        self.assertTrue(passed)

    def test_default_profile_visit_ratio(self):
        """Verify default profile_visit_ratio is 0.80 (80% deep profile visit)."""
        cfg = XAutomationEngine.AutomationConfig()
        self.assertAlmostEqual(cfg.profile_visit_ratio, 0.80)

    def test_safe_go_back_spa_fallback(self):
        """Verify _safe_go_back falls back to window.history.back() on SPA timeout."""
        async def _run():
            engine = XAutomationEngine(cdp_url="http://127.0.0.1:9999")
            page = MagicMock()
            page.url = "https://x.com/target_user"

            # Mock go_back timeout
            page.go_back = AsyncMock(side_effect=Exception("Timeout 4000ms exceeded"))

            # Mock evaluate for SPA back
            async def mock_eval(script):
                if "window.history.back()" in script:
                    page.url = "https://x.com/search?q=car"
                    return True
                return None
            page.evaluate = AsyncMock(side_effect=mock_eval)
            page.wait_for_selector = AsyncMock(return_value=True)

            success = await engine._safe_go_back(page)
            self.assertTrue(success)
            self.assertIn("search", page.url)

        asyncio.run(_run())

    def test_perform_batch_silent_maintenance(self):
        """Verify _perform_batch_silent_maintenance invokes CDP GC and window.gc()."""
        async def _run():
            engine = XAutomationEngine(cdp_url="http://127.0.0.1:9999")
            page = MagicMock()
            context = MagicMock()
            cdp_session = MagicMock()
            cdp_session.send = AsyncMock()
            cdp_session.detach = AsyncMock()
            context.new_cdp_session = AsyncMock(return_value=cdp_session)
            page.context = context
            page.evaluate = AsyncMock()

            purged = await engine._perform_batch_silent_maintenance(page, context)
            self.assertTrue(purged)
            cdp_session.send.assert_awaited_with("HeapProfiler.collectGarbage")
            page.evaluate.assert_awaited()

        asyncio.run(_run())

    def test_extract_user_info_2026_profile_bio_entities_and_scout_rejection(self):
        """Verify 2026 profile_bio.entities external links are extracted and scout rejected."""
        user_with_tg = {
            "core": {"screen_name": "lead_gen_user", "name": "车友小王"},
            "profile_bio": {
                "description": "车友交流私信",
                "entities": {
                    "description": {
                        "urls": [{
                            "display_url": "t.me/deliXioussns",
                            "expanded_url": "https://t.me/deliXioussns",
                            "url": "https://t.co/9ADM94aGsG"
                        }]
                    }
                }
            },
            "relationship_counts": {"followers": 25, "following": 30},
        }

        u_info = XAutomationEngine._extract_single_user_info(user_with_tg)
        self.assertIsNotNone(u_info)
        self.assertIn("https://t.me/deliXioussns", u_info["urls"])

        engine = XAutomationEngine(cdp_url="http://127.0.0.1:9999")
        cfg = XAutomationEngine.AutomationConfig(filter_accounts_with_links=True)
        passed, reason = engine._evaluate_scout_candidate(u_info, cfg)
        self.assertFalse(passed)
        self.assertIn("外部链接", reason)
        self.assertIn("t.me/deliXioussns", reason)

        # Clean user should pass
        user_clean = {
            "core": {"screen_name": "clean_car_fan", "name": "Fan"},
            "profile_bio": {
                "description": "爱车生活",
                "entities": {"description": {}}
            },
            "relationship_counts": {"followers": 50, "following": 60},
        }
        u_clean = XAutomationEngine._extract_single_user_info(user_clean)
        self.assertEqual(u_clean["urls"], [])
        p2, r2 = engine._evaluate_scout_candidate(u_clean, cfg)
        self.assertTrue(p2)


if __name__ == "__main__":
    unittest.main()
