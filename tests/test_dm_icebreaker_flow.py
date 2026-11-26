import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from agent.x_automation_engine import XAutomationEngine, AutomationConfig

def test_followback_candidate_deduplication():
    async def _run():
        engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222", tag="test", personality="default")
        engine._active_config = AutomationConfig(outreach_mode="chat_only", allow_dm=True)
        engine._sleep_with_control = AsyncMock()
        engine.history_pool = MagicMock()
        engine.history_pool.is_visited.return_value = False

        # Mock page and elements
        page = AsyncMock()
        page.url = "https://x.com/notifications"
        page.goto = AsyncMock()
        page.query_selector = AsyncMock(return_value=None)
        
        # Create notification cells with duplicate handles in different casing
        cell1 = AsyncMock()
        cell1.inner_text = AsyncMock(return_value="ZarrarSiddiqui3 followed you")
        link1 = AsyncMock()
        link1.get_attribute = AsyncMock(return_value="/ZarrarSiddiqui3")
        cell1.query_selector_all = AsyncMock(return_value=[link1])

        cell2 = AsyncMock()
        cell2.inner_text = AsyncMock(return_value="zarrarsiddiqui3 followed you")
        link2 = AsyncMock()
        link2.get_attribute = AsyncMock(return_value="/zarrarsiddiqui3")
        cell2.query_selector_all = AsyncMock(return_value=[link2])

        cell3 = AsyncMock()
        cell3.inner_text = AsyncMock(return_value="chiboiysta followed you")
        link3 = AsyncMock()
        link3.get_attribute = AsyncMock(return_value="/chiboiysta")
        cell3.query_selector_all = AsyncMock(return_value=[link3])

        page.query_selector_all = AsyncMock(return_value=[cell1, cell2, cell3])
        
        # Mock dm send
        engine._send_ai_dm_icebreaker = AsyncMock(return_value=True)
        engine._allow_action = AsyncMock(return_value=True)

        with patch("asyncio.sleep", AsyncMock()), \
             patch("agent.x_automation_engine.is_element_fully_loaded", AsyncMock(return_value=True)), \
             patch("agent.x_automation_engine.safe_human_click", AsyncMock(return_value=True)), \
             patch("agent.x_automation_engine.generate_ai_followback_greeting", return_value="Hello there!"):
            greeted = await engine._process_followback_greetings(page, engine._active_config, max_greetings=10)
        
        # Candidate ZarrarSiddiqui3 should only be greeted ONCE, total 2
        assert greeted == 2
        assert "zarrarsiddiqui3" in engine._followback_greeted_cache
        assert "chiboiysta" in engine._followback_greeted_cache
        assert engine._send_ai_dm_icebreaker.call_count == 2

    asyncio.run(_run())

def test_dm_icebreaker_next_button_and_dialog_handling():
    async def _run():
        engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222", tag="test", personality="default")
        engine._active_config = AutomationConfig()
        engine._allow_action = AsyncMock(return_value=True)
        engine._sleep_with_control = AsyncMock()

        page = AsyncMock()

        # dm_btn mock
        dm_btn = AsyncMock()
        dm_btn.get_attribute = AsyncMock(return_value=None)
        page.query_selector = AsyncMock()

        # Next button mock
        next_btn = AsyncMock()
        next_btn.is_visible = AsyncMock(return_value=True)
        next_btn.get_attribute = AsyncMock(return_value=None)
        next_btn.click = AsyncMock()

        composer = AsyncMock()
        composer.is_visible = AsyncMock(return_value=True)

        async def mock_query_selector(sel):
            if "sendDM" in sel:
                return dm_btn
            if "nextButton" in sel:
                return next_btn
            if "dmComposerTextInput" in sel:
                return composer
            return None

        page.query_selector.side_effect = mock_query_selector
        page.wait_for_selector = AsyncMock(return_value=composer)
        engine._send_dm_with_human_bursting = AsyncMock(return_value=True)
        engine._record_action = MagicMock()

        with patch("asyncio.sleep", AsyncMock()), \
             patch("agent.x_automation_engine.safe_human_click", AsyncMock(return_value=True)):
            ok = await engine._send_ai_dm_icebreaker(
                page,
                handle="test_user",
                bio="tester",
                custom_direct_text="Hello!",
            )

        assert ok is True
        assert engine._send_dm_with_human_bursting.called

    asyncio.run(_run())

def test_locate_dm_composer_delayed_next_button():
    async def _run():
        engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222", tag="test", personality="default")
        page = AsyncMock()
        page.keyboard = AsyncMock()

        next_btn = AsyncMock()
        next_btn.is_visible = AsyncMock(return_value=True)
        # Call 1: disabled; Call 2: enabled
        next_btn.get_attribute = AsyncMock(side_effect=["true", None, None])
        next_btn.click = AsyncMock()

        composer = AsyncMock()
        composer.is_visible = AsyncMock(return_value=True)
        composer.query_selector = AsyncMock(return_value=None)

        state = {"next_clicked": False}

        async def mock_safe_human_click(p, el, personality):
            if el == next_btn:
                state["next_clicked"] = True
                return True
            return False

        async def mock_query_selector(sel):
            sel_s = sel.strip()
            if sel_s == 'div[role="dialog"]':
                return None
            if "nextButton" in sel:
                return next_btn if not state["next_clicked"] else None
            if "dmComposerTextInput" in sel:
                return composer if state["next_clicked"] else None
            return None

        page.query_selector = AsyncMock(side_effect=mock_query_selector)
        page.query_selector_all = AsyncMock(return_value=[])

        with patch("asyncio.sleep", AsyncMock()), \
             patch("agent.x_automation_engine.safe_human_click", side_effect=mock_safe_human_click):
            res = await engine._locate_dm_composer(page, handle="delayed_user", timeout=5.0)

        assert res == composer
        assert state["next_clicked"] is True

    asyncio.run(_run())

def test_locate_dm_composer_hard_block():
    async def _run():
        engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222", tag="test", personality="default")
        page = AsyncMock()
        page.keyboard = AsyncMock()

        dialog = AsyncMock()
        dialog.inner_text = AsyncMock(return_value="You cannot message this account because they only accept DMs from verified subscribers.")

        async def mock_query_selector(sel):
            if "role=\"dialog\"" in sel:
                return dialog
            return None

        page.query_selector = AsyncMock(side_effect=mock_query_selector)
        page.query_selector_all = AsyncMock(return_value=[])

        with patch("asyncio.sleep", AsyncMock()):
            res = await engine._locate_dm_composer(page, handle="blocked_user", timeout=5.0)

        assert res is None
        assert page.keyboard.press.called

    asyncio.run(_run())

