# -*- coding: utf-8 -*-
"""Unit tests verifying profile follow and click fallbacks in XAutomationEngine."""
import asyncio
from unittest.mock import AsyncMock, MagicMock
from agent.x_automation_engine import safe_human_click, XAutomationEngine, ProfilePersonality

def test_safe_human_click_force_and_dom_fallback():
    """Verify that when bezier movement / standard hover fails, safe_human_click falls back to force click and DOM click."""
    async def _run():
        page = MagicMock()
        page.viewport_size = {"width": 1280, "height": 800}
        page.mouse = MagicMock()
        page.mouse.move = AsyncMock()
        page.mouse.down = AsyncMock()
        page.mouse.up = AsyncMock()

        element = MagicMock()
        element.is_visible = AsyncMock(return_value=True)
        element.bounding_box = AsyncMock(return_value={"x": 100, "y": 200, "width": 80, "height": 30})
        # hover times out or throws
        element.hover = AsyncMock(side_effect=Exception("Timeout 2500ms exceeded: element intercepts pointer events"))
        # standard click throws
        element.click = AsyncMock(side_effect=Exception("intercepted"))
        
        # Evaluate fallback for DOM click
        async def mock_eval(script):
            if "el.click()" in script:
                return True
            return False
        element.evaluate = AsyncMock(side_effect=mock_eval)

        personality = ProfilePersonality(cdp_url="http://127.0.0.1:9999")
        success = await safe_human_click(page, element, personality)
        assert success is True

    asyncio.run(_run())

def test_verify_follow_success_fallback_to_page():
    """Verify that _verify_follow_success checks page when container doesn't find following button."""
    async def _run():
        engine = XAutomationEngine(tag="test", cdp_url="http://127.0.0.1:9999")
        page = MagicMock()
        page.query_selector = AsyncMock()

        container = MagicMock()
        container.query_selector = AsyncMock(return_value=None)

        # page query finds following button in header
        following_btn = MagicMock()
        following_btn.is_visible = AsyncMock(return_value=True)

        async def mock_page_qs(sel):
            if "toast" in sel:
                return None
            if "data-testid$=\"-unfollow\"" in sel:
                return following_btn
            return None

        page.query_selector.side_effect = mock_page_qs

        ok, reason = await engine._verify_follow_success(page, container=container)
        assert ok is True
        assert reason == "FOLLOWED"

    asyncio.run(_run())
