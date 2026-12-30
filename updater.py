"""Dependency version checker and updater using only the Python standard library.

Kept free of third-party imports so run.py can run startup auto-updates before
importing FastAPI, Uvicorn, or yt-dlp (avoiding Windows DLL/pyd file locks).
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
REQUIREMENTS_FILE = BASE_DIR / "requirements.txt"
REQ_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")

_CACHE_LOCK = threading.Lock()
_LAST_CHECK_RESULT: dict[str, Any] | None = None
_LAST_CHECK_AT: float = 0.0
_CACHE_TTL_SECONDS = 600.0  # 10 minutes


def parse_requirements(req_path: Path = REQUIREMENTS_FILE) -> list[dict[str, str]]:
    """Parse package names and pip specs from requirements.txt."""
    if not req_path.is_file():
        return []
    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw_line in req_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        match = REQ_NAME_RE.match(line)
        if not match:
            continue
        name = match.group(1)
        key = name.lower().replace("_", "-")
        if key in seen:
            continue
        seen.add(key)
        # Keep extras like yt-dlp[default] for upgrade commands, strip version floor
        spec_no_ver = re.split(r"[<>=!~;]", line, maxsplit=1)[0].strip()
        entries.append({"name": name, "upgrade_spec": spec_no_ver or name})
    return entries


def _version_tuple(version_str: str) -> tuple[int, ...]:
    """Convert a version string like '2026.12.12' or '0.170.4' into a comparable int tuple."""
    parts = re.findall(r"\d+", str(version_str or ""))
    return tuple(int(p) for p in parts) if parts else (0,)


def is_newer_version(latest: str | None, installed: str | None) -> bool:
    """Return True if latest is strictly newer than installed (or installed is missing)."""
    if not latest:
        return False
    if not installed:
        return True
    norm_latest = latest.strip()
    norm_installed = installed.strip()
    if norm_latest == norm_installed:
        return False
    return _version_tuple(norm_latest) > _version_tuple(norm_installed)


def get_installed_version(package_name: str) -> str | None:
    try:
        return importlib.metadata.version(package_name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _fetch_pypi_latest(package_name: str, proxy_url: str | None = None, timeout: float = 6.0) -> tuple[str | None, str]:
    """Fetch the latest stable version string for a package from PyPI."""
    url = f"https://pypi.org/pypi/{package_name}/json"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "TubeBatch-Updater/1.0"})
    handlers: list[Any] = []
    if proxy_url:
        # urllib handles http/https proxies directly; for socks proxies fall back to direct/env check
        lower = proxy_url.lower()
        if lower.startswith(("http://", "https://")):
            handlers.append(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            latest = str((data.get("info") or {}).get("version") or "").strip() or None
            return latest, ""
    except Exception as exc:
        return None, str(exc)


def check_all_updates(
    req_path: Path = REQUIREMENTS_FILE,
    proxy_url: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Check installed vs latest PyPI versions for every dependency in requirements.txt."""
    global _LAST_CHECK_RESULT, _LAST_CHECK_AT

    now = time.monotonic()
    with _CACHE_LOCK:
        if not force and _LAST_CHECK_RESULT is not None and (now - _LAST_CHECK_AT) < _CACHE_TTL_SECONDS:
            return _LAST_CHECK_RESULT

    reqs = parse_requirements(req_path)
    results_by_name: dict[str, dict[str, Any]] = {}

    def _check_one(entry: dict[str, str]) -> dict[str, Any]:
        name = entry["name"]
        installed = get_installed_version(name)
        latest, err = _fetch_pypi_latest(name, proxy_url=proxy_url)
        update_available = is_newer_version(latest, installed)
        return {
            "name": name,
            "upgrade_spec": entry["upgrade_spec"],
            "installed": installed,
            "latest": latest,
            "update_available": update_available,
            "error": err,
        }

    with ThreadPoolExecutor(max_workers=min(6, max(1, len(reqs)))) as pool:
        futures = {pool.submit(_check_one, entry): entry["name"] for entry in reqs}
        for fut in as_completed(futures):
            item = fut.result()
            results_by_name[item["name"]] = item

    ordered = [results_by_name[e["name"]] for e in reqs if e["name"] in results_by_name]
    outdated = [p for p in ordered if p["update_available"]]
    errors = [f"{p['name']}: {p['error']}" for p in ordered if p["error"]]

    payload = {
        "checked_at": time.time(),
        "up_to_date": len(outdated) == 0 and len(errors) == 0,
        "outdated_count": len(outdated),
        "packages": ordered,
        "errors": errors,
    }

    with _CACHE_LOCK:
        _LAST_CHECK_RESULT = payload
        _LAST_CHECK_AT = time.monotonic()

    return payload


def invalidate_update_cache() -> None:
    global _LAST_CHECK_RESULT, _LAST_CHECK_AT
    with _CACHE_LOCK:
        _LAST_CHECK_RESULT = None
        _LAST_CHECK_AT = 0.0


def install_updates(
    req_path: Path = REQUIREMENTS_FILE,
    proxy_url: str | None = None,
    packages: list[str] | None = None,
) -> dict[str, Any]:
    """Upgrade all (or selected) dependencies from requirements.txt via pip."""
    reqs = parse_requirements(req_path)
    before = {e["name"]: get_installed_version(e["name"]) for e in reqs}

    if packages:
        wanted = {p.lower().replace("_", "-") for p in packages}
        specs = [e["upgrade_spec"] for e in reqs if e["name"].lower().replace("_", "-") in wanted]
    else:
        specs = [e["upgrade_spec"] for e in reqs]

    if not specs:
        return {"ok": True, "updated": [], "restart_recommended": False, "message": "No dependencies configured."}

    cmd = [sys.executable, "-m", "pip", "install", "--upgrade", *specs]
    if proxy_url:
        cmd.extend(["--proxy", proxy_url])

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    fallback_note = ""

    if proc.returncode != 0:
        # On Windows, native .pyd extensions already loaded in-process can trigger Access Denied.
        # Fall back to upgrading yt-dlp[default] (pure Python) so YouTube fixes still land immediately.
        err_out = (proc.stderr or proc.stdout or "").strip()
        if not packages and any(e["name"].lower() == "yt-dlp" for e in reqs):
            fb_cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp[default]"]
            if proxy_url:
                fb_cmd.extend(["--proxy", proxy_url])
            fb_proc = subprocess.run(fb_cmd, capture_output=True, text=True, timeout=180)
            if fb_proc.returncode == 0:
                fallback_note = (
                    "Updated yt-dlp; one or more native server packages were in use. "
                    "Enable 'Auto-update on startup' or run 'tubebatch --update' while closed to finish."
                )
            else:
                raise RuntimeError(err_out or "pip upgrade failed")
        else:
            raise RuntimeError(err_out or "pip upgrade failed")

    importlib.invalidate_caches()
    invalidate_update_cache()

    updated: list[dict[str, str | None]] = []
    server_pkgs_changed = False
    for e in reqs:
        name = e["name"]
        old_ver = before.get(name)
        new_ver = get_installed_version(name)
        if old_ver != new_ver:
            updated.append({"name": name, "from": old_ver, "to": new_ver})
            if name.lower() in ("fastapi", "uvicorn", "imageio-ffmpeg"):
                server_pkgs_changed = True

    if updated:
        summary = ", ".join(f"{u['name']} ({u['from'] or 'none'} -> {u['to']})" for u in updated)
        message = f"Updated: {summary}."
    else:
        message = "All dependencies are already at their latest versions."
    if fallback_note:
        message = f"{message} {fallback_note}".strip()

    return {
        "ok": True,
        "updated": updated,
        "restart_recommended": server_pkgs_changed or bool(fallback_note),
        "message": message,
        "check": check_all_updates(req_path=req_path, proxy_url=proxy_url, force=True),
    }


def read_startup_update_prefs(settings_path: Path | None = None) -> tuple[bool, str | None]:
    """Read (auto_update_on_start, proxy_url) directly from settings.json without heavy imports."""
    path = settings_path or (
        Path(os.environ["TUBEBATCH_SETTINGS"]).expanduser()
        if os.environ.get("TUBEBATCH_SETTINGS")
        else (BASE_DIR / "settings.json")
    )
    proxy_url: str | None = None
    auto_update = False
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            auto_update = bool(raw.get("auto_update_on_start", False))
            if raw.get("proxy_enabled") and raw.get("proxy_url"):
                proxy_url = str(raw["proxy_url"]).strip() or None
        except Exception:
            pass
    if not proxy_url:
        env_p = (os.environ.get("TUBEBATCH_PROXY") or os.environ.get("YTDL_PROXY") or "").strip()
        if env_p:
            proxy_url = env_p
    return auto_update, proxy_url


def maybe_auto_update_on_startup(settings_path: Path | None = None) -> dict[str, Any] | None:
    """Called by run.py before importing FastAPI/Uvicorn when auto_update_on_start is enabled."""
    auto_update, proxy_url = read_startup_update_prefs(settings_path)
    if not auto_update:
        return None
    print("Checking for TubeBatch dependency updates…", flush=True)
    check = check_all_updates(proxy_url=proxy_url, force=True)
    if check["outdated_count"] == 0:
        print("All dependencies are up to date.", flush=True)
        return check
    names = ", ".join(f"{p['name']} ({p['installed']} -> {p['latest']})" for p in check["packages"] if p["update_available"])
    print(f"Auto-updating: {names}…", flush=True)
    try:
        res = install_updates(proxy_url=proxy_url)
        print(res["message"], flush=True)
        return res
    except Exception as exc:
        print(f"Auto-update skipped due to error: {exc}", file=sys.stderr, flush=True)
        return None
