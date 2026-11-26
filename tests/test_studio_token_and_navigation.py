# -*- coding: utf-8 -*-
import asyncio
from unittest.mock import AsyncMock, MagicMock
import pytest
from PySide6.QtWidgets import QApplication

from agent.x_automation_engine import XAutomationEngine, AutomationConfig
from desktop.main_window import TaskConfigDialog, StudioTokenConfigDialog


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_select_or_open_x_page_reuses_x_tab():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222")
    
    tab_google = MagicMock(url="https://www.google.com")
    tab_x = MagicMock(url="https://x.com/home")
    context = MagicMock(pages=[tab_google, tab_x])
    
    chosen = asyncio.run(engine._select_or_open_x_page(context))
    assert chosen is tab_x


def test_select_or_open_x_page_navigates_google_to_x():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222")
    
    tab_google = MagicMock(url="https://www.google.com")
    tab_google.goto = AsyncMock()
    context = MagicMock(pages=[tab_google])
    
    chosen = asyncio.run(engine._select_or_open_x_page(context))
    assert chosen is tab_google
    tab_google.goto.assert_awaited_once_with(
        "https://x.com/home", wait_until="domcontentloaded", timeout=25000
    )


def test_select_or_open_x_page_creates_new_when_empty():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222")
    
    new_page = MagicMock(url="about:blank")
    new_page.goto = AsyncMock()
    context = MagicMock(pages=[])
    context.new_page = AsyncMock(return_value=new_page)
    
    chosen = asyncio.run(engine._select_or_open_x_page(context))
    assert chosen is new_page
    new_page.goto.assert_awaited_once_with(
        "https://x.com/home", wait_until="domcontentloaded", timeout=25000
    )


def test_studio_token_in_task_config_dialog(qapp):
    initial = {
        "active": {
            "schedule_mode": "immediate",
            "cloud_dedup_enabled": True,
            "cloud_dedup_studio_token": "std_test_token_12345",
        }
    }
    dialog = TaskConfigDialog(initial=initial)
    cfg = dialog.config()
    
    assert cfg["schedule_mode"] == "immediate"
    assert cfg["cloud_dedup_enabled"] is True
    assert cfg["cloud_dedup_studio_token"] == "std_test_token_12345"
    assert cfg["studio_token"] == "std_test_token_12345"


def test_studio_token_config_dialog(qapp, monkeypatch):
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "information", MagicMock())
    monkeypatch.setattr(QMessageBox, "warning", MagicMock())

    class DummyController:
        def __init__(self):
            self.saved = None
        def get_studio_token_config(self):
            return {"enabled": False, "studio_token": "std_old_token", "server_url": "https://api.jaycwl.org"}
        def save_studio_token_config(self, data):
            self.saved = data
            return data

    ctrl = DummyController()
    dialog = StudioTokenConfigDialog(controller=ctrl)
    assert dialog.token_input.text() == "std_old_token"
    
    dialog.token_input.setText("std_new_token_888")
    dialog.enabled_checkbox.setChecked(True)
    dialog._save()
    
    assert ctrl.saved is not None
    assert ctrl.saved["studio_token"] == "std_new_token_888"
    assert ctrl.saved["enabled"] is True


def test_immediate_and_single_batch_mode_bypass_time_window():
    cfg_smart = AutomationConfig.from_mapping({"schedule_mode": "smart"})
    assert cfg_smart.bypass_time_window is False

    cfg_imm = AutomationConfig.from_mapping({"schedule_mode": "immediate"})
    assert cfg_imm.bypass_time_window is True

    cfg_single = AutomationConfig.from_mapping({"schedule_mode": "smart", "single_batch_mode": True})
    assert cfg_single.bypass_time_window is True
    assert cfg_single.single_batch_mode is True


def test_empty_keyword_navigates_to_x_home_feed():
    engine = XAutomationEngine(cdp_url="http://127.0.0.1:9222")
    mock_page = MagicMock(url="https://x.com/home")
    mock_page.goto = AsyncMock()
    mock_page.wait_for_selector = AsyncMock()
    mock_page.query_selector = AsyncMock(return_value=None)
    mock_page.query_selector_all = AsyncMock(return_value=[])

    # 1. navigate_to_keyword_search with empty keyword
    asyncio.run(engine.navigate_to_keyword_search(mock_page, ""))
    mock_page.goto.assert_awaited_with("https://x.com/home", wait_until="load", timeout=25000)

    # 2. refresh_latest_search_feed with empty keyword
    mock_page.goto.reset_mock()
    asyncio.run(engine.refresh_latest_search_feed(mock_page, ""))
    mock_page.goto.assert_awaited_with("https://x.com/home", wait_until="load", timeout=25000)


def test_empty_keyword_has_no_konkatsu_fallback_and_safe_batch_keyword():
    import re
    raw_kw = ""
    keywords_list = [k.strip() for k in re.split(r'[,，]', raw_kw) if k.strip()]
    assert "#婚活" not in keywords_list
    assert len(keywords_list) == 0

    # Test batch index calculation without ZeroDivisionError
    batch_index = 1
    current_keyword = keywords_list[(batch_index - 1) % len(keywords_list)] if keywords_list else ""
    assert current_keyword == ""


def test_task_config_dialog_empty_keyword_confirmation(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    dialog = TaskConfigDialog(initial={"active": {"keyword": "", "schedule_mode": "immediate"}})
    dialog._prompt_on_empty_keyword = True

    # 模拟用户点击 "去填写关键词" (Reject)
    def mock_exec_reject(self_box):
        for btn in self_box.buttons():
            if "去填写关键词" in btn.text():
                self_box._clicked = btn
                return
        self_box._clicked = self_box.buttons()[0]

    monkeypatch.setattr(QMessageBox, "exec", mock_exec_reject)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self_box: getattr(self_box, "_clicked", None))

    # 强制在测试环境下触发弹窗逻辑进行验证
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    dialog.accept()
    # 此时未真正 accept，对话框依旧未关闭
    assert dialog.result() == 0

    # 模拟用户点击 "直接启动" (Accept)
    def mock_exec_proceed(self_box):
        for btn in self_box.buttons():
            if "直接启动" in btn.text():
                self_box._clicked = btn
                return
        self_box._clicked = self_box.buttons()[-1]

    monkeypatch.setattr(QMessageBox, "exec", mock_exec_proceed)
    dialog.accept()
    # 确认通过，对话框顺利 accept
    assert dialog.result() == 1


