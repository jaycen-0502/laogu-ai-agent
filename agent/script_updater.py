"""Safe versioned updater and dynamic loader for the read-only Python engine."""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import json
import logging
import os
from pathlib import Path
import re
import sys
import tempfile
import types
from typing import Any
import urllib.error
import urllib.request

from common.crypto_engine import decrypt_engine_code, encrypt_engine_code, is_encrypted_engine


logger = logging.getLogger("laogu-ai-agent.updater")
MAX_ENGINE_BYTES = 2 * 1024 * 1024
_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ENGINE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$")


class EngineUpdateError(RuntimeError):
    pass


def get_file_sha256(filepath: str | os.PathLike[str]) -> str:
    path = Path(filepath)
    if not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_allowed_url(remote_url: str) -> bool:
    from urllib.parse import urlsplit

    parts = urlsplit(remote_url)
    hosts = {
        item.strip().lower()
        for item in os.getenv("LAOGU_ENGINE_UPDATE_HOSTS", "api.jaycwl.org").split(",")
        if item.strip()
    }
    return parts.scheme == "https" and bool(parts.hostname) and parts.hostname.lower() in hosts


def _validate_code(code: bytes, *, trusted_by_admin: bool = False) -> None:
    if not code or len(code) > MAX_ENGINE_BYTES:
        raise EngineUpdateError("Engine update size is invalid")
    try:
        text = code.decode("utf-8")
        compile(text, "x_automation_engine.py", "exec")
        tree = ast.parse(text)
    except (UnicodeError, SyntaxError) as exc:
        raise EngineUpdateError("Engine update is not valid UTF-8 Python") from exc

    # Legacy and non-admin bundles retain the restrictive static policy.
    # Administrator-published bundles are trusted application code, but still
    # require authenticated transport, a signed-in Agent and an exact SHA-256.
    if trusted_by_admin:
        return
    blocked = {
        "builtins", "ctypes", "ftplib", "http", "importlib", "os", "pathlib",
        "requests", "shutil", "socket", "subprocess", "urllib", "winreg",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = {alias.name.split(".", 1)[0] for alias in node.names}
            if roots & blocked:
                raise EngineUpdateError("Engine update contains a blocked import")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".", 1)[0] in blocked:
                raise EngineUpdateError("Engine update contains a blocked import")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in {"breakpoint", "compile", "eval", "exec", "open", "__import__"}:
                raise EngineUpdateError("Engine update contains a blocked operation")


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
            temporary = Path(stream.name)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    _atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))


def _load_module_from_source(code_bytes: bytes, digest: str):
    name = f"laogu_dynamic_x_engine_{digest[:16]}"
    try:
        text = code_bytes.decode("utf-8")
        code_obj = compile(text, f"<protected_engine_{digest[:8]}>", "exec")
    except Exception as exc:
        raise EngineUpdateError(f"Engine source compilation failed: {exc}") from exc

    module = types.ModuleType(name)
    module.__file__ = f"<protected_engine_{digest[:8]}>"
    module.__package__ = "agent"
    sys.modules[name] = module
    try:
        exec(code_obj, module.__dict__)
        engine_class = getattr(module, "XAutomationEngine", None)
        if not isinstance(engine_class, type) or not callable(getattr(engine_class, "run", None)):
            raise EngineUpdateError("Engine does not expose a compatible XAutomationEngine")
        return module, engine_class
    except Exception:
        sys.modules.pop(name, None)
        raise


def _load_module(path: Path, digest: str):
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        raise EngineUpdateError(f"Unable to read engine file: {exc}") from exc

    try:
        code_bytes = decrypt_engine_code(raw_bytes)
    except Exception as exc:
        raise EngineUpdateError(f"Failed to decrypt cached engine: {exc}") from exc

    # If the file on disk was legacy plaintext, automatically migrate it to ciphertext on disk
    if not is_encrypted_engine(raw_bytes):
        try:
            _atomic_write(path, encrypt_engine_code(raw_bytes))
        except Exception:
            pass

    return _load_module_from_source(code_bytes, digest)


def _engine_root(cache_dir: str | os.PathLike[str], engine_id: str = "default") -> Path:
    engine_id = str(engine_id or "default").strip() or "default"
    if not _ENGINE_ID.fullmatch(engine_id):
        raise EngineUpdateError("Engine ID is invalid")
    root = Path(cache_dir)
    return root if engine_id == "default" else root / engine_id


def install_engine_update(manifest: dict[str, Any], source: bytes, cache_dir: str | os.PathLike[str], engine_id: str = "default") -> bool:
    """Validate, cache and activate an authenticated server engine bundle."""
    if not isinstance(source, bytes):
        raise EngineUpdateError("Engine source must be bytes")
    version = str(manifest.get("version") or "").strip()
    digest = str(manifest.get("sha256") or "").strip().lower()
    declared_size = manifest.get("size")
    if not _VERSION.fullmatch(version) or not _SHA256.fullmatch(digest):
        raise EngineUpdateError("Engine manifest is invalid")
    if manifest.get("read_only") is not True:
        raise EngineUpdateError("Engine manifest is not marked read-only")
    if declared_size is not None:
        try:
            manifest_size = int(declared_size)
        except (TypeError, ValueError) as exc:
            raise EngineUpdateError("Engine manifest size is invalid") from exc
        if manifest_size != len(source):
            raise EngineUpdateError("Engine source size does not match its manifest")
    if hashlib.sha256(source).hexdigest() != digest:
        raise EngineUpdateError("Engine SHA-256 verification failed")

    # In-memory decryption & validation
    try:
        plaintext_code = decrypt_engine_code(source)
    except Exception as exc:
        raise EngineUpdateError(f"Engine decryption failed: {exc}") from exc

    trusted_by_admin = manifest.get("trusted_by_admin") is True
    _validate_code(plaintext_code, trusted_by_admin=trusted_by_admin)

    root = _engine_root(cache_dir, engine_id)
    engine_path = root / "versions" / f"{version}-{digest[:12]}" / "x_automation_engine.py"
    state_path = root / "active.json"
    state = read_engine_state(root)
    if (
        state.get("active_sha256") == digest
        and engine_path.is_file()
        and get_file_sha256(engine_path) == digest
    ):
        return False

    # Ensure disk storage is ALWAYS encrypted (pure ciphertext)
    disk_payload = source if is_encrypted_engine(source) else encrypt_engine_code(plaintext_code)
    _atomic_write(engine_path, disk_payload)

    try:
        _load_module_from_source(plaintext_code, digest)
    except Exception as exc:
        engine_path.unlink(missing_ok=True)
        raise EngineUpdateError(f"Engine compatibility check failed: {exc}") from exc

    previous_path = str(state.get("active_path") or "")
    previous_sha256 = str(state.get("active_sha256") or "")
    previous_trusted_by_admin = state.get("trusted_by_admin") is True
    previous_security_warnings = list(state.get("security_warnings") or [])
    _atomic_json(
        state_path,
        {
            "engine_id": str(manifest.get("engine_id") or engine_id),
            "name": str(manifest.get("name") or manifest.get("engine_id") or engine_id),
            "description": str(manifest.get("description") or ""),
            "trusted_by_admin": trusted_by_admin,
            "security_warnings": list(manifest.get("security_warnings") or []),
            "active_version": version,
            "active_sha256": digest,
            "active_path": str(engine_path.relative_to(root)),
            "previous_path": previous_path,
            "previous_sha256": previous_sha256,
            "previous_trusted_by_admin": previous_trusted_by_admin,
            "previous_security_warnings": previous_security_warnings,
            "is_encrypted": True,
        },
    )
    return True


def list_cached_engine_metadata(cache_dir: str | os.PathLike[str]) -> list[dict[str, Any]]:
    """List locally activated engine choices for offline control-center use."""
    root = Path(cache_dir)
    candidates = [root] + [path for path in root.iterdir() if path.is_dir()] if root.is_dir() else []
    items: list[dict[str, Any]] = []
    for candidate in candidates:
        state = read_engine_state(candidate)
        if not state or not state.get("active_path"):
            continue
        engine_id = str(state.get("engine_id") or ("default" if candidate == root else candidate.name))
        items.append({
            "engine_id": engine_id,
            "name": str(state.get("name") or engine_id),
            "description": str(state.get("description") or ""),
            "version": str(state.get("active_version") or "cached"),
            "enabled": True,
            "read_only": True,
            "source": "LOCAL_CACHE",
        })
    return items


def read_engine_state(cache_dir: str | os.PathLike[str], engine_id: str = "default") -> dict[str, Any]:
    path = _engine_root(cache_dir, engine_id) / "active.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _safe_cached_path(root: Path, relative: str) -> Path | None:
    if not relative:
        return None
    try:
        candidate = (root / relative).resolve()
        candidate.relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    return candidate if candidate.is_file() else None


def get_cached_automation_engine_class(cache_dir: str | os.PathLike[str], engine_id: str = "default"):
    """Load the active engine, rolling state back if that engine is damaged."""
    root = _engine_root(cache_dir, engine_id)
    state = read_engine_state(root)
    candidates = (
        ("active", str(state.get("active_path") or ""), str(state.get("active_sha256") or ""), state.get("trusted_by_admin") is True),
        ("previous", str(state.get("previous_path") or ""), str(state.get("previous_sha256") or ""), state.get("previous_trusted_by_admin") is True),
    )
    last_error: Exception | None = None
    for label, relative, expected, trusted_by_admin in candidates:
        path = _safe_cached_path(root, relative)
        if path is None or not _SHA256.fullmatch(expected):
            continue
        try:
            raw_bytes = path.read_bytes()
            if get_file_sha256(path) != expected:
                plain_check = decrypt_engine_code(raw_bytes)
                if hashlib.sha256(plain_check).hexdigest() != expected:
                    raise EngineUpdateError("Cached engine integrity check failed")
            plain_code = decrypt_engine_code(raw_bytes)
            _validate_code(plain_code, trusted_by_admin=trusted_by_admin)
            _, engine_class = _load_module(path, expected)
        except Exception as exc:
            last_error = exc
            continue
        if label == "previous":
            _atomic_json(
                root / "active.json",
                {
                    "engine_id": str(state.get("engine_id") or engine_id),
                    "name": str(state.get("name") or engine_id),
                    "description": str(state.get("description") or ""),
                    "trusted_by_admin": trusted_by_admin,
                    "security_warnings": list(state.get("previous_security_warnings") or []),
                    "active_version": "rollback",
                    "active_sha256": expected,
                    "active_path": relative,
                    "previous_path": "",
                    "previous_sha256": "",
                    "previous_trusted_by_admin": False,
                    "previous_security_warnings": [],
                },
            )
            logger.warning("Rolled back to the previous cached automation engine")
        return engine_class
    if last_error:
        logger.warning("Cached automation engine is unusable: %s", last_error)
    return None


def sync_engine_from_server(server_client, cache_dir: str | os.PathLike[str], engine_id: str = "default") -> bool:
    """Fetch the authenticated manifest and source, then activate atomically."""
    manifest = server_client.fetch_engine_manifest_by_id(engine_id) if hasattr(server_client, "fetch_engine_manifest_by_id") else server_client.fetch_engine_manifest()
    if not isinstance(manifest, dict):
        raise EngineUpdateError("Server returned an invalid engine manifest")
    digest = str(manifest.get("sha256") or "").lower()
    state = read_engine_state(cache_dir, engine_id)

    # 保护更高版本的本地引擎，杜绝云端旧版本降级覆盖本地新版本
    server_ver = str(manifest.get("version") or "").strip()
    active_ver = str(state.get("active_version") or "").strip()
    if server_ver and active_ver:
        try:
            from packaging import version as pkg_version
            if pkg_version.parse(active_ver) > pkg_version.parse(server_ver):
                return False
        except Exception:
            pass

    if state.get("active_sha256") == digest:
        root = _engine_root(cache_dir, engine_id)
        active = _safe_cached_path(root, str(state.get("active_path") or ""))
        if active is not None and get_file_sha256(active) == digest:
            return False
    source = server_client.fetch_engine_source(str(manifest.get("source_url") or ""))
    return install_engine_update(manifest, source, cache_dir, engine_id)


def check_and_update_engine(remote_url: str, local_path: str) -> bool:
    """Legacy opt-in pinned URL updater retained for source installations."""
    remote_url = str(remote_url or "").strip()
    target = Path(local_path)
    trusted = os.getenv("LAOGU_ENGINE_UPDATE_SHA256", "").strip().lower()
    if not remote_url or not _is_allowed_url(remote_url) or not _SHA256.fullmatch(trusted):
        return False
    try:
        request = urllib.request.Request(remote_url, headers={"Accept": "text/x-python", "User-Agent": "Laogu-Agent-Updater/1.0"})
        with urllib.request.urlopen(request, timeout=10) as response:
            source = response.read(MAX_ENGINE_BYTES + 1)
        if hashlib.sha256(source).hexdigest() != trusted or trusted == get_file_sha256(target):
            return False
        _validate_code(source)
        _atomic_write(target, source)
        return True
    except (OSError, EngineUpdateError, urllib.error.URLError, TimeoutError) as exc:
        logger.info("Engine update unavailable; using local file: %s", exc)
        return False


def get_automation_engine_class(*, remote_url: str = "", local_path: str = "", cache_dir: str = "", engine_id: str = "default"):
    """Return cached server engine when valid, otherwise the bundled engine."""
    if cache_dir:
        cached = get_cached_automation_engine_class(cache_dir, engine_id)
        if cached is not None:
            return cached
    if remote_url and local_path:
        check_and_update_engine(remote_url, local_path)
    importlib.invalidate_caches()
    module = importlib.import_module("agent.x_automation_engine")
    module = importlib.reload(module)
    return getattr(module, "XAutomationEngine")
