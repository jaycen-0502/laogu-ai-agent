# -*- coding: utf-8 -*-
import pytest
from unittest.mock import MagicMock, patch
from PySide6.QtWidgets import QApplication
from desktop.main_window import TelegramConfigDialog


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_telegram_config_dialog_init(qapp):
    mock_controller = MagicMock()
    mock_controller.get_telegram_config.return_value = {
        "enabled": True,
        "use_custom_bot": False,
        "bot_token": "",
        "chat_id": "987654321",
        "proxy_url": "http://127.0.0.1:7890",
        "notify_on_account_finish": True,
    }

    dialog = TelegramConfigDialog(mock_controller)
    assert dialog.enabled_checkbox.isChecked()
    assert dialog.chat_id_input.text() == "987654321"
    assert dialog.proxy_input.text() == "http://127.0.0.1:7890"
    assert dialog.bot_mode_combo.currentData() == "official"
    assert dialog.bot_token_input.isHidden()


def test_telegram_config_dialog_custom_bot(qapp):
    mock_controller = MagicMock()
    mock_controller.get_telegram_config.return_value = {
        "enabled": True,
        "use_custom_bot": True,
        "bot_token": "12345:token",
        "chat_id": "111222",
        "proxy_url": "",
        "notify_on_account_finish": True,
    }

    dialog = TelegramConfigDialog(mock_controller)
    assert dialog.bot_mode_combo.currentData() == "custom"
    assert not dialog.bot_token_input.isHidden()
    assert dialog.bot_token_input.text() == "12345:token"


def test_telegram_config_dialog_save(qapp):
    mock_controller = MagicMock()
    mock_controller.get_telegram_config.return_value = {}

    dialog = TelegramConfigDialog(mock_controller)
    dialog.enabled_checkbox.setChecked(True)
    dialog.chat_id_input.setText("555666")
    dialog.proxy_input.setText("http://127.0.0.1:1080")
    dialog._save()

    mock_controller.save_telegram_config.assert_called_once()
    saved_cfg = mock_controller.save_telegram_config.call_args[0][0]
    assert saved_cfg["enabled"] is True
    assert saved_cfg["chat_id"] == "555666"
    assert saved_cfg["proxy_url"] == "http://127.0.0.1:1080"
    assert saved_cfg["notify_on_risk_alert"] is True


def test_telegram_risk_alert_report_formatting():
    from agent.telegram_notifier import TelegramNotifier, TelegramConfig

    # 1. 自动熔断开启时的告警文案构建
    msg_paused = TelegramNotifier.build_risk_alert_report(
        window_name="窗口-01-美国商业",
        handle="tokyo_tech_ceo",
        error_code=226,
        error_message="This request looks like it might be automated",
        auto_paused=True,
    )
    assert "推特风控拦截紧急告警" in msg_paused
    assert "窗口-01-美国商业" in msg_paused
    assert "@tokyo_tech_ceo" in msg_paused
    assert "Code 226" in msg_paused
    assert "已触发底层自动熔断" in msg_paused

    # 2. 自动熔断关闭时的告警文案构建
    msg_unpaused = TelegramNotifier.build_risk_alert_report(
        window_name="窗口-02",
        handle="",
        error_code=399,
        error_message="Challenge required",
        auto_paused=False,
    )
    assert "窗口-02" in msg_unpaused
    assert "未抓取或未登录" in msg_unpaused
    assert "Code 399" in msg_unpaused
    assert "未暂停（用户已关闭熔断）" in msg_unpaused


def test_telegram_send_risk_alert():
    from agent.telegram_notifier import TelegramNotifier, TelegramConfig

    notifier = TelegramNotifier()
    notifier.config = TelegramConfig(
        enabled=True,
        chat_id="999888",
        notify_on_risk_alert=True,
    )

    with patch.object(notifier, "send_raw_message", return_value=(True, "OK")) as mock_send:
        ok, res = notifier.send_risk_alert(
            window_name="测试窗口A",
            handle="test_user",
            error_code=326,
            error_message="Account locked",
            auto_paused=True,
        )
        assert ok is True
        mock_send.assert_called_once()
        args = mock_send.call_args[1] if mock_send.call_args[1] else {}
        if not args:
            chat_id = mock_send.call_args[0][0]
            text = mock_send.call_args[0][1]
        else:
            chat_id = args.get("chat_id")
            text = args.get("text")
        assert chat_id == "999888"
        assert "测试窗口A" in text
        assert "@test_user" in text
        assert "Code 326" in text


def test_telegram_chat_id_validation():
    from agent.telegram_notifier import is_valid_user_chat_id

    # 占位符必须被拒绝
    assert not is_valid_user_chat_id("112233")
    assert not is_valid_user_chat_id("123456789")
    assert not is_valid_user_chat_id("987654321")
    assert not is_valid_user_chat_id("555666")
    assert not is_valid_user_chat_id("0")
    assert not is_valid_user_chat_id("")
    assert not is_valid_user_chat_id(None)
    assert not is_valid_user_chat_id("abc12345")

    # 真实用户 ID 通过验证
    assert is_valid_user_chat_id("1311430580")
    assert is_valid_user_chat_id(1311430580)
    assert is_valid_user_chat_id("876543210")


def test_telegram_auto_detect_chat_id():
    from agent.telegram_notifier import TelegramNotifier, TelegramConfig

    notifier = TelegramNotifier()
    # 模拟云端验证成功
    with patch.object(
        notifier,
        "get_chat_info",
        return_value=(True, {"first_name": "老谷", "username": "Lgwlip"}, "验证成功"),
    ):
        res = notifier.auto_detect_chat_id()
        assert res["success"] is True
        assert res["chat_id"] == "1311430580"
        assert "老谷" in res["display_title"]
        assert "@Lgwlip" in res["display_title"]


def test_telegram_config_dialog_auto_detect_button(qapp):
    mock_controller = MagicMock()
    mock_controller.get_telegram_config.return_value = {
        "enabled": False,
        "chat_id": "",
        "proxy_url": "",
    }
    mock_controller.auto_detect_telegram_chat_id.return_value = {
        "success": True,
        "chat_id": "1311430580",
        "name": "老谷",
        "username": "Lgwlip",
        "display_title": "老谷 (@Lgwlip)",
        "proxy_used": "http://127.0.0.1:10809",
    }

    dialog = TelegramConfigDialog(mock_controller)
    assert hasattr(dialog, "auto_detect_btn")
    assert hasattr(dialog, "chat_id_status_label")
    assert not dialog.enabled_checkbox.isChecked()

    # 点击自动获取按钮（异步线程池探测，等待事件循环回调）
    from PySide6.QtCore import QThread

    with patch("PySide6.QtWidgets.QMessageBox.information") as mock_info:
        dialog.auto_detect_btn.click()
        for _ in range(40):
            qapp.processEvents()
            if dialog.auto_detect_btn.isEnabled() and dialog.chat_id_input.text() == "1311430580":
                break
            QThread.msleep(20)
        assert dialog.chat_id_input.text() == "1311430580"
        assert dialog.proxy_input.text() == "http://127.0.0.1:10809"
        assert "1311430580" in dialog.chat_id_status_label.text()
        assert dialog.enabled_checkbox.isChecked() is True
        mock_info.assert_called_once()
        mock_controller.save_telegram_config.assert_called_once()
        saved_cfg = mock_controller.save_telegram_config.call_args[0][0]
        assert saved_cfg["enabled"] is True


def test_poll_bind_chat_id_exact_code_match_no_cross_user():
    from agent.telegram_notifier import TelegramNotifier

    notifier = TelegramNotifier()
    updates = [
        {"update_id": 1, "message": {"text": "/start bind_other999", "chat": {"id": 111111, "username": "wrong_u1", "first_name": "Wrong1"}}},
        {"update_id": 2, "message": {"text": "/start", "chat": {"id": 222222, "username": "no_code_u", "first_name": "NoCode"}}},
        {"update_id": 3, "message": {"text": "/start bind_abc12345", "chat": {"id": 555111222, "username": "target_user", "first_name": "Target"}}},
        {"update_id": 4, "message": {"text": "/start bind_abc12345_extra", "chat": {"id": 333333, "username": "prefix_collision", "first_name": "Collision"}}},
    ]

    with patch.object(notifier, "_call_telegram_api", return_value=(True, updates, "ok")):
        res = notifier.poll_bind_chat_id("bind_abc12345", timeout_sec=5)

    assert res["ok"] is True
    assert res["chat_id"] == "555111222"
    assert res["username"] == "target_user"
    assert res["first_name"] == "Target"


def test_poll_bind_chat_id_handles_409_conflict_immediately():
    from agent.telegram_notifier import TelegramNotifier

    notifier = TelegramNotifier()
    conflict_res = (
        False,
        {"ok": False, "error_code": 409, "description": "Conflict: terminated by other getUpdates request"},
        "Telegram 接口冲突 (409 Conflict)",
    )
    with patch.object(notifier, "_call_telegram_api", return_value=conflict_res) as mock_api:
        res = notifier.poll_bind_chat_id("bind_xyz999", timeout_sec=30)

    assert res["ok"] is False
    assert res.get("error_code") == 409
    assert "409" in res["error"] or "多端" in res["error"]
    assert mock_api.call_count == 1


def test_telegram_config_dialog_one_click_bind_deep_link(qapp):
    from PySide6.QtCore import QThread

    mock_controller = MagicMock()
    mock_controller.get_telegram_config.return_value = {
        "enabled": False,
        "chat_id": "",
        "proxy_url": "",
    }
    mock_controller.get_telegram_bot_username.return_value = "my_test_bot"
    captured_codes: list[str] = []

    def fake_poll(bind_code, **_kwargs):
        captured_codes.append(bind_code)
        return {
            "ok": True,
            "chat_id": "77889900",
            "username": "alice_tg",
            "first_name": "Alice",
        }

    mock_controller.poll_telegram_bind_chat_id.side_effect = fake_poll
    mock_controller.telegram_notifier.send_raw_message.return_value = (True, "发送成功")

    dialog = TelegramConfigDialog(mock_controller)
    assert hasattr(dialog, "one_click_bind_btn")
    assert hasattr(dialog, "_bind_stop_event")

    opened_urls: list[str] = []
    with patch("desktop.main_window.QDesktopServices.openUrl", side_effect=lambda u: opened_urls.append(u.toString()) or True):
        dialog.one_click_bind_btn.click()
        for _ in range(50):
            qapp.processEvents()
            if dialog.chat_id_input.text() == "77889900" and not dialog._is_binding:
                break
            QThread.msleep(20)

    assert len(captured_codes) == 1
    assert captured_codes[0].startswith("bind_")
    assert opened_urls == [f"https://t.me/my_test_bot?start={captured_codes[0]}"]
    assert dialog.chat_id_input.text() == "77889900"
    assert dialog.enabled_checkbox.isChecked() is True
    assert "@alice_tg" in dialog.chat_id_status_label.text()
    assert "77889900" in dialog.chat_id_status_label.text()
    mock_controller.save_telegram_config.assert_called_once()

    dialog.close()
    assert dialog._bind_stop_event.is_set() is True


def test_export_and_import_workspace_backup_roundtrip(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from agent.group_manager import ProfileGroupStore
    from agent.runtime_config import RuntimeConfig
    from desktop.controller import DesktopController

    monkeypatch.chdir(tmp_path)
    src_dir = tmp_path / "src_env"
    src_dir.mkdir(parents=True, exist_ok=True)
    dst_dir = tmp_path / "dst_env"
    dst_dir.mkdir(parents=True, exist_ok=True)

    def _make_isolated_ctrl(env_dir):
        dummy_settings = SimpleNamespace(
            log_file=env_dir / "logs" / "agent.log",
            agent_state_file=env_dir / "agent_data" / "state.json",
            profile_snapshot_file=env_dir / "agent_data" / "snapshots.json",
            account_registry_file=env_dir / "agent_data" / "registry.json",
            account_mapping_history_file=env_dir / "agent_data" / "mapping.json",
            base_url="http://127.0.0.1:19527",
        )
        ctrl = DesktopController(
            api=MagicMock(),
            browser_manager=MagicMock(),
            discovery=MagicMock(),
            registry=MagicMock(),
            task_service=MagicMock(),
            agent_service=None,
            runtime_config=RuntimeConfig(env_dir / "runtime_config.json"),
            profile_snapshot_store=MagicMock(),
            automation_statistics=MagicMock(),
            automation_safety=MagicMock(),
        )
        ctrl.settings = dummy_settings
        ctrl.group_store = ProfileGroupStore(env_dir / "profile_groups.json")
        return ctrl

    src_ctrl = _make_isolated_ctrl(src_dir)
    src_ctrl.set_profile_task_config(
        "prof_01",
        {
            "outreach_mode": "keyword",
            "keyword": "tokyo_coffee",
            "daily_task_limit": 45,
            "dm_password": "TOP_SECRET_DM_PASSWORD",
            "cloud_dedup_studio_token": "SECRET_STUDIO_TOKEN",
            "ai_persona": {"persona_name": "小樱", "dm_password": "NESTED_SECRET_PWD"},
        },
    )
    src_ctrl.save_blacklist_config(
        {
            "enabled": True,
            "blacklist_words": ["spam_word_1", "bad_crypto"],
            "check_options": {"check_name": True, "check_bio": True, "check_tweets": False},
        }
    )
    src_ctrl.save_account_personas_config(
        {
            "version": 1,
            "default_persona": {"persona_name": "日本日常号", "system_prompt": "Keep natural", "dm_password": "SHOULD_NOT_EXPORT"},
            "personas": {
                "prof_01": {"persona_name": "摄影博主", "system_prompt": "Talk about cameras", "dm_password": "ACC_SECRET"},
            },
        }
    )
    grp = src_ctrl.create_custom_group("日本高活分组")
    src_ctrl.assign_profile_to_group("prof_01", grp.group_id)
    src_ctrl.set_group_collapsed(grp.group_id, True)

    backup_file = tmp_path / "workspace_backup.json"
    exp_summary = src_ctrl.export_workspace_backup(backup_file)
    assert exp_summary["ok"] is True
    assert exp_summary["profiles_count"] == 1
    assert exp_summary["groups_count"] == 1

    raw_text = backup_file.read_text(encoding="utf-8")
    assert "TOP_SECRET_DM_PASSWORD" not in raw_text
    assert "SECRET_STUDIO_TOKEN" not in raw_text
    assert "NESTED_SECRET_PWD" not in raw_text
    assert "SHOULD_NOT_EXPORT" not in raw_text
    assert "ACC_SECRET" not in raw_text
    parsed_backup = json.loads(raw_text)
    assert parsed_backup["format"] == "laogu_workspace_backup"

    # 清空当前工作目录并切换至新环境验证无损导入恢复
    (tmp_path / "config").mkdir(exist_ok=True)
    if (tmp_path / "config.json").exists():
        (tmp_path / "config.json").unlink()
    if (tmp_path / "config" / "account_personas.json").exists():
        (tmp_path / "config" / "account_personas.json").unlink()

    dst_ctrl = _make_isolated_ctrl(dst_dir)
    imp_summary = dst_ctrl.import_workspace_backup(backup_file)
    assert imp_summary["ok"] is True
    assert imp_summary["profiles_count"] == 1
    assert imp_summary["groups_count"] == 1
    assert imp_summary["personas_count"] == 1

    restored_task = dst_ctrl.get_profile_task_config("prof_01")["active"]
    assert restored_task["keyword"] == "tokyo_coffee"
    assert restored_task["daily_task_limit"] == 45
    assert "dm_password" not in restored_task

    restored_bl = dst_ctrl.get_blacklist_config()
    assert restored_bl["blacklist_words"] == ["spam_word_1", "bad_crypto"]
    assert restored_bl["check_options"]["check_tweets"] is False

    restored_persona = dst_ctrl.get_persona_for_account("prof_01")
    assert restored_persona["persona_name"] == "摄影博主"
    assert restored_persona["system_prompt"] == "Talk about cameras"

    restored_groups = dst_ctrl.list_custom_groups()
    assert len(restored_groups) == 1
    assert restored_groups[0].name == "日本高活分组"
    assert dst_ctrl.is_group_collapsed(restored_groups[0].group_id) is True
    assert dst_ctrl.group_store._profile_to_group.get("prof_01") == restored_groups[0].group_id



