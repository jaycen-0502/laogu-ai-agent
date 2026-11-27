# -*- coding: utf-8 -*-
"""Full portable packaging script for Laogu Browser v1.0.13 (Windows amd64)."""
from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import zipfile


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BROWSER_ROOT = PROJECT_ROOT / "browser"
VERSION = "1.0.13"
PACKAGE_NAME = f"Laogu-Browser-v{VERSION}-full-portable-windows-amd64"
RELEASE_DIR = PROJECT_ROOT / "release" / PACKAGE_NAME
ZIP_PATH = PROJECT_ROOT / "release" / f"{PACKAGE_NAME}.zip"

DEFAULT_CHROME_SOURCE = Path(
    r"C:\Users\Administrator\Desktop\Laogu-Browser-v1.0.12-full-portable-windows-amd64\chrome"
)

BIN_RUNTIME_FILES = (
    "xray.exe",
    "sing-box.exe",
    "wintun.dll",
    "geoip.dat",
    "geosite.dat",
    "xray_no_window.cmd",
    "xray_no_window.ps1",
    "xray_no_window.vbs",
    "LICENSE",
    "LICENSE-Wintun",
    "README.md",
)

README_TEXT = """老谷浏览器 (Laogu Browser) v1.0.13 完整免安装便携版
================================================================================
版本号：v1.0.13 (Xray DNS / Reality / 短路径与指纹默认加固更新版)
运行环境：Windows 10 / Windows 11 (64位)

【核心套件包含】
1. 老谷浏览器主程序 (Laogu-Browser.exe)
   - 基于 Wails v2.13.0 + Go 编译，原生开放 127.0.0.1 CDP 通信接口，可配合“老谷控制中心 (Laogu-Desktop v0.21.124)”使用。
   - 更新内容：代理与 Xray DNS 刷新/嗅探稳定性加固、Windows 短路径内核兼容、指纹预设与默认配置更新。
2. 原生 Chromium 内核套件 (chrome/)
   - 内置 ungoogled-chromium_148.0.7778.215-1.1_windows_x64 纯净隔离内核（若打包环境存在）。
3. 全功能代理内核套件 (bin/)
   - 内置 xray.exe、sing-box.exe、geoip.dat、geosite.dat 与 wintun.dll。

【使用说明】
1. 解压至无中文与空格路径（例如 D:\\LaoguBrowser）。
2. 双击运行 Laogu-Browser.exe；如需迁移旧环境数据，可将旧版本 data\\ 目录整体覆盖到新目录。
================================================================================
"""


def sha256_file(path: Path) -> str:
    """Compute hex SHA256 digest for a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def build_portable_package(chrome_source: Path = DEFAULT_CHROME_SOURCE) -> tuple[Path, str, float]:
    """Assemble clean portable folder and zip archive for Laogu Browser v1.0.13."""
    exe_src = BROWSER_ROOT / "build" / "bin" / "Laogu-Browser.exe"
    if not exe_src.is_file():
        raise FileNotFoundError(f"Built executable not found: {exe_src}")

    cfg_src = BROWSER_ROOT / "publish" / "config.init.yaml"
    if not cfg_src.is_file():
        raise FileNotFoundError(f"Release config template not found: {cfg_src}")

    if RELEASE_DIR.exists():
        shutil.rmtree(RELEASE_DIR)
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)

    shutil.copy2(exe_src, RELEASE_DIR / "Laogu-Browser.exe")
    shutil.copy2(cfg_src, RELEASE_DIR / "config.init.yaml")
    shutil.copy2(cfg_src, RELEASE_DIR / "config.yaml")

    bin_dest = RELEASE_DIR / "bin"
    bin_dest.mkdir(parents=True, exist_ok=True)
    bin_src = BROWSER_ROOT / "bin"
    for name in BIN_RUNTIME_FILES:
        src = bin_src / name
        if src.is_file():
            shutil.copy2(src, bin_dest / name)

    chrome_dest = RELEASE_DIR / "chrome"
    if chrome_source.is_dir():
        shutil.copytree(chrome_source, chrome_dest)
    else:
        chrome_dest.mkdir(parents=True, exist_ok=True)

    (RELEASE_DIR / "data").mkdir(parents=True, exist_ok=True)
    (RELEASE_DIR / "logs").mkdir(parents=True, exist_ok=True)

    for doc_name in ("README.txt", "使用说明.txt"):
        (RELEASE_DIR / doc_name).write_text(README_TEXT, encoding="utf-8")

    ZIP_PATH.unlink(missing_ok=True)
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
        for dir_name in ("data", "logs"):
            zf.writestr(f"{PACKAGE_NAME}/{dir_name}/", "")
        for file in sorted(RELEASE_DIR.rglob("*")):
            if file.is_file():
                zf.write(file, f"{PACKAGE_NAME}/{file.relative_to(RELEASE_DIR).as_posix()}")

    size_mb = ZIP_PATH.stat().st_size / (1024 * 1024)
    digest = sha256_file(ZIP_PATH)
    print(f"Browser Portable Dir: {RELEASE_DIR}")
    print(f"Browser Portable Zip: {ZIP_PATH} ({size_mb:.2f} MB)")
    print(f"Browser Zip SHA256: {digest}")
    return ZIP_PATH, digest, size_mb


if __name__ == "__main__":
    build_portable_package()
