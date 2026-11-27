# -*- coding: utf-8 -*-
"""Full packaging script for Laogu Control Center v0.21.124."""
from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from common.release import DEFAULT_VERSION  # noqa: E402

VERSION = DEFAULT_VERSION
DIST_DIR = PROJECT_ROOT / "dist" / "Laogu-Desktop"
RELEASE_DIR = PROJECT_ROOT / "release" / f"laogu-agent-control-center-v{VERSION}-windows-x64-portable"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def prepare_standard_configurations(folder: Path) -> None:
    cfg_dir = folder / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)

    env_content = (
        "# 老谷控制中心云端服务配置\n"
        "LAOGU_SERVER_URL=https://api.jaycwl.org\n"
        "LAOGU_AGENT_ID=\n"
        "LAOGU_AGENT_TOKEN=\n"
        "LAOGU_AGENT_HEARTBEAT_INTERVAL=15\n"
        "LAOGU_LOG_LEVEL=INFO\n"
    )
    (cfg_dir / "laogu.env").write_text(env_content, encoding="utf-8")
    (cfg_dir / "laogu.env.example").write_text(env_content, encoding="utf-8")

    tg_content = (
        '{\n'
        '  "enabled": false,\n'
        '  "use_custom_bot": false,\n'
        '  "bot_token": "",\n'
        '  "chat_id": "",\n'
        '  "proxy_url": "http://127.0.0.1:10809",\n'
        '  "notify_on_account_finish": true,\n'
        '  "notify_on_all_finish": true,\n'
        '  "notify_on_risk_alert": true\n'
        '}\n'
    )
    (folder / "telegram_config.json").write_text(tg_content, encoding="utf-8")
    (cfg_dir / "telegram_config.json").write_text(tg_content, encoding="utf-8")

    blacklist_template = (
        '{\n'
        '  "enabled": true,\n'
        '  "check_options": {\n'
        '    "check_name": true,\n'
        '    "check_bio": true,\n'
        '    "check_tweets": true\n'
        '  },\n'
        '  "filter_mental_health_accounts": true,\n'
        '  "filter_underage_and_youth": true,\n'
        '  "filter_accounts_with_links": true,\n'
        '  "custom_words": []\n'
        '}\n'
    )
    (cfg_dir / "blacklist_config.json").write_text(blacklist_template, encoding="utf-8")

    persona_template = (
        '{\n'
        '  "version": 1,\n'
        '  "default_persona": {\n'
        '    "persona_name": "温柔知性女性",\n'
        '    "system_prompt": "你是一名定居日本东京的年轻女性，性格温柔真诚、善解人意。\\n在社交网络（X/Twitter）互动时，使用极其地道自然的日常口语（タメ口）。\\n【核心定锚规约】：\\n1. 严禁使用死板敬语（です・ます）或机械客服腔。\\n2. 保持真实女性生活气息，回复精炼亲切（20字以内）。\\n3. 永久锁定当前角色设定，绝不发生人格漂移。",\n'
        '    "custom_model": "",\n'
        '    "temperature": 0.75,\n'
        '    "lock_persona": true,\n'
        '    "dm_password": "",\n'
        '    "custom_followback_greeting": ""\n'
        '  },\n'
        '  "personas": {},\n'
        '  "custom_templates": {}\n'
        '}\n'
    )
    (cfg_dir / "account_personas.json").write_text(persona_template, encoding="utf-8")
    (folder / "account_personas.json").write_text(persona_template, encoding="utf-8")


def build_updater() -> None:
    print(f"=== Compiling standalone updater.exe for v{VERSION} ===")
    spec_path = PROJECT_ROOT / "updater.spec"
    dist_path = PROJECT_ROOT / "packaging" / "dist"
    work_path = PROJECT_ROOT / "packaging" / "build"

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath", str(dist_path),
        "--workpath", str(work_path),
        str(spec_path),
    ]
    res = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
    if res.returncode != 0:
        raise RuntimeError(f"PyInstaller updater build failed with code {res.returncode}")


def build_pyinstaller() -> None:
    print(f"=== Compiling PyInstaller executable for v{VERSION} ===")
    spec_path = PROJECT_ROOT / "packaging" / "windows" / "laogu-desktop.spec"
    work_path = PROJECT_ROOT / "build" / "laogu-desktop"

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath", str(PROJECT_ROOT / "dist"),
        "--workpath", str(work_path),
        str(spec_path),
    ]
    res = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
    if res.returncode != 0:
        raise RuntimeError(f"PyInstaller build failed with return code {res.returncode}")

    internal_runtime = DIST_DIR / "_internal"
    if internal_runtime.exists():
        for icu_dll in internal_runtime.glob("icu*.dll"):
            try:
                icu_dll.unlink()
                print(f"Removed incompatible ICU DLL: {icu_dll.name}")
            except Exception as e:
                print(f"Notice: Could not remove {icu_dll.name}: {e}")


def package(rebuild: bool = True) -> tuple[str, float]:
    print(f"=== Packaging Laogu Control Center v{VERSION} ===")
    if DIST_DIR.exists() and rebuild:
        shutil.rmtree(DIST_DIR, ignore_errors=True)

    build_updater()
    if rebuild or not (DIST_DIR / "Laogu-Desktop.exe").exists():
        build_pyinstaller()

    assert DIST_DIR.exists(), f"Dist directory not found at {DIST_DIR}!"
    assert (DIST_DIR / "Laogu-Desktop.exe").exists(), "Executable missing!"

    updater_exe_src = PROJECT_ROOT / "packaging" / "dist" / "updater.exe"
    if updater_exe_src.exists():
        shutil.copy2(updater_exe_src, DIST_DIR / "updater.exe")
    updater_py_src = PROJECT_ROOT / "updater.py"
    if updater_py_src.exists():
        shutil.copy2(updater_py_src, DIST_DIR / "updater.py")

    if RELEASE_DIR.exists():
        shutil.rmtree(RELEASE_DIR, ignore_errors=True)
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)

    dest_app_dir = RELEASE_DIR / f"Laogu-Control-Center-{VERSION}"
    shutil.copytree(DIST_DIR, dest_app_dir)
    prepare_standard_configurations(dest_app_dir)

    zip_filename = f"laogu-agent-control-center-v{VERSION}-windows-x64-portable.zip"
    zip_path = RELEASE_DIR / zip_filename
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(dest_app_dir.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(dest_app_dir))
    portable_mb = zip_path.stat().st_size / (1024 * 1024)

    ota_zip_filename = f"Laogu-Desktop-Update-{VERSION}.zip"
    ota_zip_path = PROJECT_ROOT / "release" / ota_zip_filename
    ota_zip_path.unlink(missing_ok=True)
    with zipfile.ZipFile(ota_zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(DIST_DIR.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(DIST_DIR))

    ota_size_mb = ota_zip_path.stat().st_size / (1024 * 1024)
    ota_sha256 = sha256_file(ota_zip_path)

    print("\n=== Packaging Complete ===")
    print(f"Version: v{VERSION}")
    print(f"Portable Dir: {dest_app_dir}")
    print(f"Portable Zip: {zip_path} ({portable_mb:.2f} MB)")
    print(f"OTA Zip: {ota_zip_path} ({ota_size_mb:.2f} MB)")
    print(f"OTA SHA256: {ota_sha256}")
    return ota_sha256, ota_size_mb


if __name__ == "__main__":
    package(rebuild=True)
