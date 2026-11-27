import os
from unittest.mock import MagicMock

from PySide6.QtCore import Qt, QThread
from PySide6.QtWidgets import QApplication, QMessageBox

from desktop.controller import AccountRow
from desktop.main_window import AccountCardWidget, MainWindow, TaskConfigDialog, TelegramConfigDialog


def _app() -> QApplication:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    return QApplication.instance() or QApplication([])


def _make_record(pid: str, **overrides) -> AccountRow:
    defaults = dict(
        profile_id=pid,
        profile_name=f"Acct-{pid}",
        instance_id=pid,
        browser_status="STOPPED",
        login_status="LOGGED_IN",
        x_username=f"user_{pid}",
        x_account_id=f"id_{pid}",
        account_status="READY",
        last_checked="2026-11-27 10:00:00",
    )
    defaults.update(overrides)
    return AccountRow(**defaults)


def _make_window() -> MainWindow:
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
    win.resize(1100, 760)
    win.show()
    return win


def test_account_card_reuses_widgets_and_blocks_checkbox_signals():
    _app()
    toggled_events: list[tuple[str, bool]] = []
    run_calls: list[str] = []
    run_now_calls: list[str] = []
    stop_calls: list[str] = []
    cancel_calls: list[str] = []

    rec1 = _make_record("p1", runtime_running=False)
    card = AccountCardWidget(
        rec1,
        {"likes": 1, "follows": 2, "comments": 0, "scanned_posts": 5},
        on_select=lambda *_: None,
        on_run=run_calls.append,
        on_stop=stop_calls.append,
        on_config=lambda *_: None,
        on_delete=lambda *_: None,
        on_toggle_select=lambda pid, chk: toggled_events.append((pid, chk)),
        on_cancel_schedule=cancel_calls.append,
        on_run_now=run_now_calls.append,
    )

    dot_id = id(card.dot_label)
    metrics_id = id(card.metrics_label)
    run_btn_id = id(card.run_btn)
    stop_btn_id = id(card.stop_btn)
    assert card.run_btn.text() == "运行"
    assert card.stop_btn.text() == "停止"
    assert not card.proxy_badge_label.isVisible()

    # Programmatic set_selected must block checkbox signals
    card.set_selected(True)
    assert card.checkbox.isChecked() is True
    assert toggled_events == []

    # Update into scheduled mode with proxy + incremented counters
    rec2 = _make_record(
        "p1",
        schedule_mode="scheduled",
        schedule_status="WAITING_SCHEDULE",
        schedule_next_run="2026-11-27T12:30:00",
        proxy_name="US-Residential-1",
        proxy_host="1.2.3.4",
        proxy_port="1080",
    )
    card.update_data(rec2, {"likes": 9, "follows": 4, "comments": 1, "scanned_posts": 12})

    assert id(card.dot_label) == dot_id
    assert id(card.metrics_label) == metrics_id
    assert id(card.run_btn) == run_btn_id
    assert id(card.stop_btn) == stop_btn_id
    assert card.dot_label.objectName() == "scheduleDot"
    assert card.state_tag_label.objectName() == "tagScheduled"
    assert "赞 9" in card.metrics_label.text()
    assert card.run_btn.text() == "立即执行"
    assert card.stop_btn.text() == "取消定时"
    assert not card.proxy_badge_label.isHidden()

    card.run_btn.click()
    card.stop_btn.click()
    assert run_now_calls == ["p1"]
    assert cancel_calls == ["p1"]
    assert run_calls == []
    assert stop_calls == []


def test_set_accounts_performs_incremental_refresh_without_destroying_cards():
    win = _make_window()
    try:
        records = [_make_record(f"p{i}") for i in range(6)]
        win.set_accounts(records)
        first_card = win.table.cellWidget(0, 0)
        assert isinstance(first_card, AccountCardWidget)
        assert win._account_cards_by_id["p0"] is first_card

        # Scroll down a little and update stats/status without changing layout
        vbar = win.table.verticalScrollBar()
        vbar.setValue(vbar.maximum())
        saved_scroll = vbar.value()

        updated = [_make_record(f"p{i}", automation_running=(i == 0)) for i in range(6)]
        win._statistics = {"by_account": {"p0": {"likes": 42, "follows": 7, "comments": 3, "scanned_posts": 15}}}
        win.set_accounts(updated)

        # Same AccountCardWidget instance reused in-place, metrics updated, scroll kept
        assert win.table.cellWidget(0, 0) is first_card
        assert "赞 42" in first_card.metrics_label.text()
        assert first_card.state_tag_label.objectName() == "tagAutoRunning"
        assert vbar.value() == saved_scroll

        # Adding a new record triggers rebuild while preserving scroll position
        more = updated + [_make_record("p6")]
        win.set_accounts(more)
        assert win.table.rowCount() == 7
        assert "p6" in win._account_cards_by_id
        assert vbar.value() == min(saved_scroll, vbar.maximum())
    finally:
        win.close()


def test_drop_shadow_disabled_and_background_polling_throttled():
    win = _make_window()
    try:
        assert win.send_report_button.graphicsEffect() is None
        assert win.scroll_to_bottom_btn.graphicsEffect() is None
        assert win._statistics_timer.interval() == 3000
        assert win.auto_refresh_timer.interval() == 4000
        assert win._log_tail_timer.interval() == 1000

        win._set_background_polling_mode(True)
        assert win._statistics_timer.interval() == 10000
        assert win.auto_refresh_timer.interval() == 10000
        assert win._log_tail_timer.interval() == 2500

        win._set_background_polling_mode(False)
        assert win._statistics_timer.interval() == 3000
        assert win.auto_refresh_timer.interval() == 4000
        assert win._log_tail_timer.interval() == 1000

        # Log buffer caps burst lines to 200 in one flush
        win._pending_log_lines.extend(f"burst-{i}" for i in range(250))
        win._flush_log_buffer()
        plain = win.log_output.toPlainText().splitlines()
        assert len(plain) == 200
        assert plain[0] == "burst-50"
        assert plain[-1] == "burst-249"
    finally:
        win.close()


def test_telegram_report_and_dialog_run_off_gui_thread(monkeypatch):
    win = _make_window()
    try:
        monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
        monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)

        gui_thread = win.thread()
        worker_threads: list[QThread] = []

        def fake_report():
            worker_threads.append(QThread.currentThread())
            return True, "ok"

        win.controller.send_telegram_summary_report.side_effect = fake_report
        win._send_telegram_summary_report()

        # Wait up to 2s in Qt loop for worker completion
        for _ in range(40):
            QApplication.processEvents()
            if win.send_report_button.isEnabled() and worker_threads:
                break
            QThread.msleep(25)

        assert len(worker_threads) == 1
        assert worker_threads[0] is not gui_thread
        assert win.send_report_button.isEnabled()

        # Verify TelegramConfigDialog async test message & auto detect
        win.controller.send_telegram_test_message.side_effect = lambda **kw: (
            worker_threads.append(QThread.currentThread()) or (True, "sent")
        )
        dlg = TelegramConfigDialog(win.controller, parent=win)
        dlg.show()
        dlg.chat_id_input.setText("987654")
        dlg._send_test()

        for _ in range(40):
            QApplication.processEvents()
            if dlg.test_button.isEnabled() and len(worker_threads) >= 2:
                break
            QThread.msleep(25)

        assert len(worker_threads) == 2
        assert worker_threads[1] is not gui_thread
        assert dlg.test_button.isEnabled()
        dlg.close()
    finally:
        win.close()


def test_task_config_dialog_quick_presets_drawer_and_batch_button():
    _app()
    dialog = TaskConfigDialog(target_ids=["p1", "p2", "p3"])
    try:
        # 1. Advanced risk drawer collapsed by default and toggles cleanly
        assert dialog.advanced_risk_toggle.isChecked() is False
        assert dialog.advanced_risk_content.isHidden() is True
        assert "展开高级防风控参数" in dialog.advanced_risk_toggle.text()
        dialog.advanced_risk_toggle.click()
        assert dialog.advanced_risk_toggle.isChecked() is True
        assert dialog.advanced_risk_content.isHidden() is False
        assert "收起高级防风控参数" in dialog.advanced_risk_toggle.text()

        # 2. Batch apply button visible when multiple profiles selected
        assert not dialog.apply_batch_button.isHidden()
        assert "3 个账号" in dialog.apply_batch_button.text()

        # 3. Preset 1: 新号养号（稳妥防封）
        dialog.preset_newbie_btn.click()
        cfg1 = dialog.config()
        assert cfg1["execution_preset"] == "safe"
        assert cfg1["daily_task_limit"] == 15
        assert cfg1["warmup_ramp_enabled"] is True
        assert cfg1["allow_dm"] is False
        assert cfg1["allow_retweet"] is False
        assert cfg1["allow_reply"] is False
        assert cfg1["block_video_streams"] is True
        assert cfg1["cold_start_warmup_enabled"] is True
        assert not dialog.preset_feedback_label.isHidden()

        # 4. Preset 2: 精准必回关拓客
        dialog.preset_followback_btn.click()
        cfg2 = dialog.config()
        assert cfg2["execution_preset"] == "safe"
        assert cfg2["daily_task_limit"] == 50
        assert cfg2["warmup_ramp_enabled"] is False
        assert cfg2["authenticity_learning_enabled"] is True
        assert cfg2["auto_dm_followback_enabled"] is True
        assert cfg2["allow_dm"] is False

        # 5. Preset 3: 纯私信值守
        dialog.preset_chat_only_btn.click()
        cfg3 = dialog.config()
        assert cfg3["outreach_mode"] == "chat_only"
        assert cfg3["auto_reply_inbox_enabled"] is True
        assert cfg3["auto_dm_followback_enabled"] is True
        assert cfg3["allow_like"] is False
        assert cfg3["allow_follow"] is False

        # Clicking batch apply marks save_only_mode
        dialog.apply_batch_button.click()
        assert dialog.save_only_mode is True
    finally:
        dialog.close()


def test_status_filter_pills_and_search_with_incremental_refresh():
    win = _make_window()
    try:
        records = [
            _make_record("p1", automation_running=True, proxy_name="Tokyo-01"),
            _make_record("p2", account_status="RATE_LIMITED", proxy_name="Osaka-02"),
            _make_record("p3", proxy_name="Nagoya-03"),
            _make_record("p4", proxy_name="Sapporo-04"),
        ]
        win.set_statistics({
            "total_tasks": 10,
            "success_tasks": 9,
            "failed_tasks": 1,
            "timeout_tasks": 0,
            "by_account": {
                "p1": {"follows": 12, "likes": 30, "dms": 4, "comments": 5},
                "p2": {"follows": 8, "likes": 15, "dms": 2},
                "p4": {"follows": 50, "likes": 50, "progress_pct": 100, "target_val": 50},
            },
        })
        win.set_accounts(records)

        assert win.status_filter_buttons["all"].text() == "全部 (4)"
        assert win.status_filter_buttons["running"].text() == "运行中 (1)"
        assert win.status_filter_buttons["risk"].text() == "异常/限流 (1)"
        assert win.status_filter_buttons["done"].text() == "已达标 (1)"
        assert win.status_filter_buttons["stopped"].text() == "已停止 (1)"

        # Verify upgraded outreach overview cards + legacy compatibility
        assert win.outreach_stat_labels["follows"].text() == "70"
        assert win.outreach_stat_labels["likes"].text() == "95"
        assert win.outreach_stat_labels["dms"].text() == "6"
        assert win.outreach_stat_labels["active_accounts"].text() == "1"
        assert not win.risk_highlight_label.isHidden()
        assert "1" in win.risk_highlight_label.text()
        assert win.stat_labels["total_tasks"].text() == "10"

        # Status pills filter cleanly
        win.status_filter_buttons["running"].click()
        assert win.table.rowCount() == 1
        assert win.table.item(0, 1).text() == "p1"

        # Incremental update while filtered keeps card instance intact
        p1_card = win.table.cellWidget(0, 0)
        win._statistics["by_account"]["p1"]["likes"] = 33
        win.set_accounts(records)
        assert win.table.cellWidget(0, 0) is p1_card
        assert "赞 33" in p1_card.metrics_label.text()

        win.status_filter_buttons["risk"].click()
        assert win.table.rowCount() == 1
        assert win.table.item(0, 1).text() == "p2"

        win.status_filter_buttons["all"].click()
        assert win.table.rowCount() == 4

        # Search input filters by @username / proxy name via debounce handler
        win.account_search_input.setText("Osaka")
        win._on_account_search_debounced()
        assert win.table.rowCount() == 1
        assert win.table.item(0, 1).text() == "p2"
    finally:
        win.close()


def test_main_log_filters_by_selected_account_and_level():
    win = _make_window()
    try:
        records = [_make_record("p1"), _make_record("p2")]
        win.set_accounts(records)

        win._pending_log_lines.extend([
            "[Acct-p1] ➕ 关注成功 ✅",
            "[Acct-p2] ⚠️ 触发风控限流 ❌",
            "[Acct-p1] 🚨 验证码提示",
            "普通系统心跳信息",
        ])
        win._flush_log_buffer()
        assert len(win.log_output.toPlainText().splitlines()) == 4

        # Filter alerts only
        alert_idx = win.log_filter_level_combo.findData("alert")
        win.log_filter_level_combo.setCurrentIndex(alert_idx)
        alert_lines = win.log_output.toPlainText().splitlines()
        assert len(alert_lines) == 2
        assert all(("⚠️" in line or "🚨" in line or "❌" in line) for line in alert_lines)

        # Filter success only
        ok_idx = win.log_filter_level_combo.findData("success")
        win.log_filter_level_combo.setCurrentIndex(ok_idx)
        ok_lines = win.log_output.toPlainText().splitlines()
        assert ok_lines == ["[Acct-p1] ➕ 关注成功 ✅"]

        # Reset level and filter by selected account p1
        win.log_filter_level_combo.setCurrentIndex(0)
        win.table.selectRow(0)
        win.log_filter_selected_cb.setChecked(True)
        sel_lines = win.log_output.toPlainText().splitlines()
        assert len(sel_lines) == 2
        assert all("Acct-p1" in line for line in sel_lines)
    finally:
        win.close()
