from pathlib import Path


project = Path(SPECPATH).parent.parent

a = Analysis(
    [str(project / "packaging" / "windows" / "laogu_desktop_entry.py")],
    pathex=[str(project)],
    binaries=[],
    datas=[
        (str(project / "desktop" / "assets"), "desktop/assets"),
        (str(project / "scripts" / "discover_x_account.js"), "scripts"),
        (str(project / "scripts" / "x_readonly_tasks.js"), "scripts"),
    ],
    hiddenimports=[
        # Loaded with importlib by agent.script_updater immediately before a
        # configured automation run. PyInstaller cannot discover that dynamic
        # import without an explicit entry.
        "common.crypto_engine",
        "cryptography",
        "cryptography.hazmat.primitives.ciphers.aead",
        "agent.x_automation_engine",
        "agent.automation_safety",
        "agent.history_pool",
        "agent.cloud_dedup",
        "agent.group_manager",
        "agent.rotation_scheduler",
        "agent.telegram_notifier",
        "agent.value_parsing",
        "agent.blacklist_filter",
        "agent.authenticity_learner",
        "agent.vision_inspector",
        "agent.server_client",
        "agent.agent_service",
        "agent.profile_worker",
        "agent.runtime_config",
        "agent.task_manager",
        "common.release",
        "zoneinfo",
        "playwright.async_api",
        "ntsecuritycon",
        "websocket",
        "win32api",
        "win32crypt",
        "win32security",
        "desktop.ai_persona_dialog",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(project / "packaging" / "windows" / "qt_runtime_hook.py")],
    excludes=["pytest", "alembic", "sqlalchemy", "fastapi", "uvicorn"],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Laogu-Desktop",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    icon=str(project / "desktop" / "assets" / "laogu-control-center.ico"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="Laogu-Desktop",
)
