"""Core YouTube bulk download engine powered by yt-dlp and bundled ffmpeg."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse, urlunparse

import imageio_ffmpeg
import requests
import yt_dlp

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DOWNLOAD_DIR = BASE_DIR / "downloads"
DEFAULT_BATCH_CONFIRM_THRESHOLD = 25
SETTINGS_FILE = Path(os.environ["TUBEBATCH_SETTINGS"]).expanduser() if os.environ.get("TUBEBATCH_SETTINGS") else (BASE_DIR / "settings.json")

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
URL_EXTRACT_RE = re.compile(
    r"https?://(?:(?:www|m|music|studio)\.)?(?:youtube\.com|youtu\.be)/[^\s<>\"')]+",
    re.IGNORECASE,
)
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
ALLOWED_PROXY_SCHEMES = {"http", "https", "socks4", "socks4a", "socks5", "socks5h"}

FILENAME_TEMPLATES: dict[str, str] = {
    "title": "%(title)s.%(ext)s",
    "title_id": "%(title)s [%(id)s].%(ext)s",
    "date_title": "%(upload_date>%Y-%m-%d)s - %(title)s.%(ext)s",
}

QUALITY_PRESETS: dict[str, dict[str, Any]] = {
    "1080p": {
        "label": "1080p Full HD (MP4)",
        "format": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
        "format_sort": ["res:1080", "vcodec:h264", "acodec:m4a", "ext:mp4:m4a"],
        "merge_output_format": "mp4",
        "final_ext": "mp4",
    },
    "1080p_best": {
        "label": "1080p Full HD (Best Codec)",
        "format": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
        "format_sort": ["res:1080"],
        "merge_output_format": "mp4",
        "final_ext": "mp4",
    },
    "best": {
        "label": "Highest Available (MP4)",
        "format": "bestvideo+bestaudio/best",
        "format_sort": ["vcodec:h264", "acodec:m4a", "ext:mp4:m4a"],
        "merge_output_format": "mp4",
        "final_ext": "mp4",
    },
    "720p": {
        "label": "720p HD (MP4)",
        "format": "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
        "format_sort": ["res:720", "vcodec:h264", "acodec:m4a", "ext:mp4:m4a"],
        "merge_output_format": "mp4",
        "final_ext": "mp4",
    },
    "audio": {
        "label": "Audio Only (M4A)",
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "format_sort": ["acodec:m4a", "ext:m4a"],
        "merge_output_format": None,
        "final_ext": "m4a",
    },
}


class DownloadCancelled(Exception):
    """Raised inside yt-dlp hooks when a download is cancelled."""


class _SilentLogger:
    """Captures yt-dlp error and cookie-rotation messages without printing to stdout."""

    def __init__(self) -> None:
        self.last_error: str = ""
        self.cookies_rotated: bool = False

    def debug(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        lower = str(msg or "").lower()
        if "cookies are no longer valid" in lower or "rotated in the browser" in lower:
            self.cookies_rotated = True

    def error(self, msg: str) -> None:
        self.last_error = clean_error_text(msg)


def validate_proxy_url(raw_url: str) -> str:
    """Validate and normalize a proxy URL. Empty string is allowed (unset)."""
    value = str(raw_url or "").strip()
    if not value:
        return ""
    parsed = urlparse(value)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_PROXY_SCHEMES:
        supported = ", ".join(sorted(ALLOWED_PROXY_SCHEMES))
        raise ValueError(f"Unsupported proxy scheme '{scheme or '(none)'}'. Supported: {supported}.")
    if not parsed.hostname:
        raise ValueError("Proxy URL must include a hostname (for example, http://127.0.0.1:8080).")
    return value


def redact_proxy_url(raw_url: str) -> str:
    """Mask any embedded username/password in a proxy URL for safe display/logging."""
    value = str(raw_url or "").strip()
    if not value:
        return ""
    try:
        parsed = urlparse(value)
        if not parsed.username and not parsed.password:
            return value
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        port_part = f":{parsed.port}" if parsed.port else ""
        netloc = f"***@{host}{port_part}"
        return urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))
    except Exception:
        return "***"


def test_proxy_connection(proxy_url: str, timeout: float = 10.0) -> dict[str, Any]:
    """Verify proxy reachability with a lightweight YouTube 204 request."""
    validated = validate_proxy_url(proxy_url)
    if not validated:
        raise ValueError("Enter a proxy URL before testing.")

    redacted = redact_proxy_url(validated)
    start = time.monotonic()
    try:
        resp = requests.get(
            "https://www.youtube.com/generate_204",
            proxies={"http": validated, "https": validated},
            timeout=timeout,
            allow_redirects=False,
        )
        latency_ms = int((time.monotonic() - start) * 1000)
        ok = 200 <= resp.status_code < 400
        return {
            "ok": ok,
            "status_code": resp.status_code,
            "latency_ms": latency_ms,
            "proxy": redacted,
            "error": "" if ok else f"Unexpected HTTP status {resp.status_code}",
        }
    except Exception as exc:
        msg = clean_error_text(str(exc))
        if validated.lower().startswith("socks") and "pysocks" in msg.lower():
            msg += " — Install SOCKS support with: pip install PySocks"
        return {
            "ok": False,
            "status_code": None,
            "latency_ms": int((time.monotonic() - start) * 1000),
            "proxy": redacted,
            "error": msg,
        }


AUTH_ERROR_PHRASES = (
    "sign in to confirm",
    "not a bot",
    "confirm your age",
    "cookies are no longer valid",
    "rotated in the browser",
    "login required",
    "could not copy chrome cookie",
    "dpapi",
    "app-bound",
)


def is_auth_error_text(raw: str) -> bool:
    lower = str(raw or "").lower()
    return any(phrase in lower for phrase in AUTH_ERROR_PHRASES)


def clean_error_text(raw: str) -> str:
    text = ANSI_RE.sub("", str(raw or "")).strip()
    if text.lower().startswith("error:"):
        text = text[6:].strip()
    # Redact any credentials if a proxy URL appears inside an error message
    text = re.sub(
        r"\b((?:https?|socks[45][ah]?)://)([^/\s@]+)@",
        r"\1***@",
        text,
        flags=re.IGNORECASE,
    )
    lower = text.lower()
    if "sign in to confirm" in lower or "not a bot" in lower:
        text += " — Tip: Open Settings -> Cookies & Authentication to use Firefox cookies or a cookies.txt file."
    elif "private video" in lower or "members-only" in lower:
        text += " — Tip: For private or members-only videos on your channel, configure Cookies in Settings."
    elif "dpapi" in lower or "could not copy chrome cookie" in lower or "app-bound" in lower:
        text += " — Tip: Chrome/Edge encrypt cookies on Windows. Use Firefox or export a cookies.txt file in Settings."
    elif "proxyerror" in lower or "unable to connect to proxy" in lower:
        text += " — Tip: Verify your Proxy URL and credentials in Settings -> Proxy."
    return text


def resolve_ffmpeg_exe() -> str | None:
    """Return path to bundled imageio-ffmpeg binary, or fall back to system PATH."""
    try:
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg")


def get_js_runtimes() -> dict[str, dict[str, Any]]:
    """Build yt-dlp js_runtimes config enabling deno and/or installed Node.js."""
    runtimes: dict[str, dict[str, Any]] = {"deno": {"path": None}}
    node_path = shutil.which("node")
    if node_path:
        runtimes["node"] = {"path": node_path}
    return runtimes


def find_firefox_executable() -> str | None:
    """Locate the Firefox binary across Windows, macOS, and Linux."""
    found = shutil.which("firefox")
    if found:
        return found
    candidates: list[Path] = []
    if sys.platform == "win32":
        for env_key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(env_key)
            if base:
                candidates.append(Path(base) / "Mozilla Firefox" / "firefox.exe")
    elif sys.platform == "darwin":
        candidates.append(Path("/Applications/Firefox.app/Contents/MacOS/firefox"))
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def _is_firefox_running() -> bool:
    try:
        if sys.platform == "win32":
            proc = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq firefox.exe", "/NH"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return "firefox.exe" in (proc.stdout or "").lower()
        proc = subprocess.run(["pgrep", "-x", "firefox"], capture_output=True, text=True, timeout=5)
        return proc.returncode == 0
    except Exception:
        return False


def refresh_firefox_cookies(profile: str = "", wait_seconds: float = 6.0) -> bool:
    """Trigger Firefox to hit youtube.com/robots.txt so fresh rotated cookies flush to disk."""
    firefox_exe = find_firefox_executable()
    if not firefox_exe:
        return False

    profile_args = ["-P", profile] if profile else []
    target_url = "https://www.youtube.com/robots.txt"

    try:
        if _is_firefox_running() and not profile:
            # Open in the active signed-in Firefox session so it flushes fresh cookies to cookies.sqlite-wal
            subprocess.Popen(
                [firefox_exe, target_url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(wait_seconds)
            return True

        # Headless one-shot refresh (ideal when Firefox is closed or using a dedicated profile)
        with tempfile.TemporaryDirectory() as tmp:
            shot = str(Path(tmp) / "refresh.png")
            cmd = [firefox_exe, *profile_args]
            if profile:
                cmd.append("-no-remote")
            cmd.extend(["--headless", "--screenshot", shot, target_url])
            subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=25,
            )
            time.sleep(1.0)
            return True
    except Exception:
        return False


@dataclass
class ParsedLink:
    url: str
    kind: str  # "video" | "playlist" | "channel"
    video_id: str | None = None


def parse_single_youtube_url(raw_url: str) -> ParsedLink | None:
    """Normalize a YouTube URL (watch, shorts, youtu.be, studio, live, playlist, channel)."""
    cleaned = raw_url.strip().rstrip(".,;!?)]>\"'")
    if not cleaned:
        return None
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return None

    host = (parsed.netloc or "").lower()
    path = parsed.path or ""
    query = parse_qs(parsed.query)

    if host in ("youtu.be", "www.youtu.be"):
        parts = [p for p in path.split("/") if p]
        if parts and VIDEO_ID_RE.match(parts[0]):
            vid = parts[0]
            return ParsedLink(
                url=f"https://www.youtube.com/watch?v={vid}",
                kind="video",
                video_id=vid,
            )
        return None

    if not (host == "youtube.com" or host.endswith(".youtube.com")):
        return None

    parts = [p for p in path.split("/") if p]

    # YouTube Studio links: studio.youtube.com/video/<id>/edit
    if host == "studio.youtube.com":
        if len(parts) >= 2 and parts[0] == "video" and VIDEO_ID_RE.match(parts[1]):
            vid = parts[1]
            return ParsedLink(
                url=f"https://www.youtube.com/watch?v={vid}",
                kind="video",
                video_id=vid,
            )
        return None

    # /watch?v=<id>
    if parts and parts[0] == "watch":
        vid_list = query.get("v")
        if vid_list and VIDEO_ID_RE.match(vid_list[0]):
            vid = vid_list[0]
            return ParsedLink(
                url=f"https://www.youtube.com/watch?v={vid}",
                kind="video",
                video_id=vid,
            )
        return None

    # /shorts/<id>, /live/<id>, /embed/<id>, /v/<id>
    if len(parts) >= 2 and parts[0] in ("shorts", "live", "embed", "v"):
        candidate = parts[1]
        if VIDEO_ID_RE.match(candidate):
            canonical = (
                f"https://www.youtube.com/shorts/{candidate}"
                if parts[0] == "shorts"
                else f"https://www.youtube.com/watch?v={candidate}"
            )
            return ParsedLink(url=canonical, kind="video", video_id=candidate)
        return None

    # /playlist?list=<id>
    if parts and parts[0] == "playlist" and query.get("list"):
        list_id = query["list"][0]
        return ParsedLink(
            url=f"https://www.youtube.com/playlist?list={list_id}",
            kind="playlist",
            video_id=None,
        )

    # Channel URLs: /@handle, /channel/UC..., /c/..., /user/...
    if parts and (
        parts[0].startswith("@")
        or (len(parts) >= 2 and parts[0] in ("channel", "c", "user"))
    ):
        base_segments = parts[:1] if parts[0].startswith("@") else parts[:2]
        sub_tab = parts[len(base_segments)] if len(parts) > len(base_segments) else "videos"
        if sub_tab not in ("videos", "shorts", "streams", "playlists"):
            sub_tab = "videos"
        channel_url = f"https://www.youtube.com/{'/'.join(base_segments)}/{sub_tab}"
        return ParsedLink(url=channel_url, kind="channel", video_id=None)

    return None


def extract_youtube_links(text: str) -> tuple[list[ParsedLink], int]:
    """Extract and deduplicate YouTube links from arbitrary pasted text."""
    seen_keys: set[str] = set()
    items: list[ParsedLink] = []
    duplicates = 0

    for match in URL_EXTRACT_RE.finditer(text or ""):
        parsed = parse_single_youtube_url(match.group(0))
        if not parsed:
            continue
        key = f"v:{parsed.video_id}" if parsed.video_id else f"u:{parsed.url.lower()}"
        if key in seen_keys:
            duplicates += 1
            continue
        seen_keys.add(key)
        items.append(parsed)

    return items, duplicates


@dataclass
class AppSettings:
    output_dir: str = str(DEFAULT_DOWNLOAD_DIR)
    quality: str = "1080p"
    concurrency: int = 2
    filename_template: str = "title"
    skip_existing: bool = True
    embed_metadata: bool = True
    write_subtitles: bool = False
    cookies_mode: str = "none"  # "none" | "browser" | "file"
    cookies_browser: str = "firefox"
    cookies_profile: str = ""
    cookies_file: str = ""
    proxy_enabled: bool = False
    proxy_url: str = ""
    geo_verification_proxy: str = ""
    delay_seconds: int = 3
    fail_fast_auth: bool = True
    auto_refresh_cookies: bool = True
    auto_check_updates: bool = True
    auto_update_on_start: bool = False
    batch_confirm_threshold: int = DEFAULT_BATCH_CONFIRM_THRESHOLD

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_redacted_dict(self) -> dict[str, Any]:
        data = self.to_dict()
        data["proxy_url"] = redact_proxy_url(self.proxy_url)
        data["geo_verification_proxy"] = redact_proxy_url(self.geo_verification_proxy)
        return data

    def effective_proxy(self) -> str | None:
        """Return active proxy URL, or None if proxy is disabled/unset."""
        if self.proxy_enabled and self.proxy_url:
            return self.proxy_url
        env_proxy = (os.environ.get("TUBEBATCH_PROXY") or os.environ.get("YTDL_PROXY") or "").strip()
        if not self.proxy_enabled and env_proxy:
            return env_proxy
        return None

    @classmethod
    def load(cls, path: Path = SETTINGS_FILE) -> "AppSettings":
        defaults = cls()
        if not path.exists():
            return defaults
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return defaults
        data = defaults.to_dict()
        for key in data:
            if key in raw:
                data[key] = raw[key]
        return cls(**data).sanitized()

    def sanitized(self) -> "AppSettings":
        if not self.output_dir or not str(self.output_dir).strip():
            self.output_dir = str(DEFAULT_DOWNLOAD_DIR)
        if self.quality not in QUALITY_PRESETS:
            self.quality = "1080p"
        self.concurrency = max(1, min(4, int(self.concurrency or 2)))
        if type(self.batch_confirm_threshold) is not int or self.batch_confirm_threshold < 0:
            self.batch_confirm_threshold = DEFAULT_BATCH_CONFIRM_THRESHOLD
        if self.filename_template not in FILENAME_TEMPLATES:
            self.filename_template = "title"
        if self.cookies_mode not in ("none", "browser", "file"):
            self.cookies_mode = "none"
        if self.cookies_browser not in ("firefox", "chrome", "edge", "brave"):
            self.cookies_browser = "firefox"
        self.skip_existing = bool(self.skip_existing)
        self.embed_metadata = bool(self.embed_metadata)
        self.write_subtitles = bool(self.write_subtitles)
        self.cookies_file = str(self.cookies_file or "").strip()
        self.cookies_profile = str(self.cookies_profile or "").strip()
        self.proxy_enabled = bool(self.proxy_enabled)
        self.proxy_url = validate_proxy_url(self.proxy_url) if str(self.proxy_url or "").strip() else ""
        self.geo_verification_proxy = (
            validate_proxy_url(self.geo_verification_proxy)
            if str(self.geo_verification_proxy or "").strip()
            else ""
        )
        self.delay_seconds = max(0, min(30, int(self.delay_seconds if self.delay_seconds is not None else 3)))
        self.fail_fast_auth = bool(self.fail_fast_auth)
        self.auto_refresh_cookies = bool(self.auto_refresh_cookies)
        self.auto_check_updates = bool(self.auto_check_updates)
        self.auto_update_on_start = bool(self.auto_update_on_start)
        return self

    def save(self, path: Path = SETTINGS_FILE) -> None:
        self.sanitized()
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")


@dataclass
class DownloadJob:
    id: str
    url: str
    quality: str
    video_id: str | None = None
    title: str = ""
    channel: str = ""
    thumbnail: str = ""
    duration: float | None = None
    resolution: str = ""
    status: str = "queued"
    phase: str = "Queued"
    progress: float = 0.0
    speed: float | None = None
    eta: float | None = None
    downloaded_bytes: int = 0
    total_bytes: int = 0
    filepath: str = ""
    filename: str = ""
    filesize: int = 0
    error: str = ""
    auth_error: bool = False
    created_at: float = field(default_factory=time.time)
    _cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "url": self.url,
            "quality": self.quality,
            "video_id": self.video_id,
            "title": self.title or self.url,
            "channel": self.channel,
            "thumbnail": self.thumbnail
            or (
                f"https://i.ytimg.com/vi/{self.video_id}/mqdefault.jpg"
                if self.video_id
                else ""
            ),
            "duration": self.duration,
            "resolution": self.resolution,
            "status": self.status,
            "phase": self.phase,
            "progress": round(self.progress, 1),
            "speed": self.speed,
            "eta": self.eta,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "filepath": self.filepath,
            "filename": self.filename,
            "filesize": self.filesize,
            "error": self.error,
            "auth_error": self.auth_error,
            "created_at": self.created_at,
        }


class DownloadManager:
    """Thread-safe bulk download queue with live SSE event dispatch and proxy support."""

    def __init__(self, settings_path: Path = SETTINGS_FILE) -> None:
        self._settings_path = settings_path
        self._lock = threading.RLock()
        self.settings = AppSettings.load(settings_path)
        Path(self.settings.output_dir).mkdir(parents=True, exist_ok=True)

        self._jobs: dict[str, DownloadJob] = {}
        self._job_order: list[str] = []  # newest first
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = []
        self._executor = ThreadPoolExecutor(max_workers=self.settings.concurrency, thread_name_prefix="ytdl")
        self._pace_lock = threading.Lock()
        self._last_download_started_at = 0.0
        self._cookie_refresh_lock = threading.Lock()
        self._last_cookie_refresh_at = 0.0
        self._force_no_proxy = False
        self._shutting_down = False

    def get_system_info(self) -> dict[str, Any]:
        ffmpeg_exe = resolve_ffmpeg_exe()
        active_proxy = "" if self._force_no_proxy else (self.settings.effective_proxy() or "")
        return {
            "ytdlp_version": yt_dlp.version.__version__,
            "ffmpeg_ready": bool(ffmpeg_exe),
            "ffmpeg_path": ffmpeg_exe or "",
            "node_ready": bool(shutil.which("node")),
            "default_dir": str(DEFAULT_DOWNLOAD_DIR),
            "proxy_active": bool(active_proxy),
            "proxy_display": redact_proxy_url(active_proxy) if active_proxy else "",
        }

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        with self._lock:
            self._subscribers.append((loop, queue))
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers = [(lp, q) for lp, q in self._subscribers if q is not queue]

    def _broadcast(self, event: str, data: Any) -> None:
        payload = {"event": event, "data": data}
        with self._lock:
            subscribers = list(self._subscribers)
        for loop, queue in subscribers:
            if loop.is_closed():
                continue

            def _put(q: asyncio.Queue[dict[str, Any]] = queue, p: dict[str, Any] = payload) -> None:
                try:
                    q.put_nowait(p)
                except asyncio.QueueFull:
                    try:
                        q.get_nowait()
                        q.put_nowait(p)
                    except Exception:
                        pass

            try:
                loop.call_soon_threadsafe(_put)
            except RuntimeError:
                pass

    def get_state_snapshot(self) -> dict[str, Any]:
        with self._lock:
            jobs = [self._jobs[jid].to_dict() for jid in self._job_order if jid in self._jobs]
            settings_dict = self.settings.to_dict()
        return {
            "settings": settings_dict,
            "jobs": jobs,
            "system": self.get_system_info(),
        }

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            old_concurrency = self.settings.concurrency
            data = self.settings.to_dict()
            for key, value in patch.items():
                if key in data and value is not None:
                    data[key] = value
            updated = AppSettings(**data).sanitized()
            Path(updated.output_dir).mkdir(parents=True, exist_ok=True)
            updated.save(self._settings_path)
            self.settings = updated
            if updated.concurrency != old_concurrency:
                old_executor = self._executor
                self._executor = ThreadPoolExecutor(
                    max_workers=updated.concurrency, thread_name_prefix="ytdl"
                )
                old_executor.shutdown(wait=False)
            settings_dict = self.settings.to_dict()
            system_dict = self.get_system_info()

        self._broadcast("settings_updated", {"settings": settings_dict, "system": system_dict})
        return settings_dict

    def _base_ydl_opts(self) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "js_runtimes": get_js_runtimes(),
        }
        ffmpeg_exe = resolve_ffmpeg_exe()
        if ffmpeg_exe:
            opts["ffmpeg_location"] = ffmpeg_exe

        if self._force_no_proxy:
            opts["proxy"] = ""
        else:
            active_proxy = self.settings.effective_proxy()
            if active_proxy:
                opts["proxy"] = active_proxy
            if self.settings.proxy_enabled and self.settings.geo_verification_proxy:
                opts["geo_verification_proxy"] = self.settings.geo_verification_proxy

        if self.settings.cookies_mode == "browser" and self.settings.cookies_browser:
            profile = (self.settings.cookies_profile or "").strip()
            opts["cookiesfrombrowser"] = (
                (self.settings.cookies_browser, profile) if profile else (self.settings.cookies_browser,)
            )
        elif self.settings.cookies_mode == "file" and self.settings.cookies_file:
            if Path(self.settings.cookies_file).is_file():
                opts["cookiefile"] = self.settings.cookies_file
        return opts

    def _expand_collection(self, url: str) -> list[dict[str, Any]]:
        """Expand a YouTube playlist or channel URL into individual video dicts."""
        logger = _SilentLogger()
        opts = self._base_ydl_opts()
        opts.update(
            {
                "extract_flat": "in_playlist",
                "skip_download": True,
                "ignoreerrors": True,
                "logger": logger,
            }
        )
        entries: list[dict[str, Any]] = []
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                if logger.last_error:
                    raise RuntimeError(logger.last_error)
                return []
            raw_entries = info.get("entries") or []
            channel_default = info.get("channel") or info.get("uploader") or ""
            for entry in raw_entries:
                if not entry:
                    continue
                vid = entry.get("id")
                entry_url = entry.get("url") or (
                    f"https://www.youtube.com/watch?v={vid}" if vid else ""
                )
                if vid and VIDEO_ID_RE.match(str(vid)):
                    entry_url = f"https://www.youtube.com/watch?v={vid}"
                elif entry_url:
                    parsed = parse_single_youtube_url(entry_url)
                    if parsed and parsed.video_id:
                        vid = parsed.video_id
                        entry_url = parsed.url
                if not entry_url:
                    continue
                entries.append(
                    {
                        "url": entry_url,
                        "video_id": vid if vid and VIDEO_ID_RE.match(str(vid)) else None,
                        "title": entry.get("title") or entry_url,
                        "channel": entry.get("channel") or entry.get("uploader") or channel_default,
                        "duration": entry.get("duration"),
                    }
                )
        return entries

    def inspect_text(self, text: str, expand_collections: bool = True) -> dict[str, Any]:
        """Parse YouTube URLs and optionally expand playlists/channels without downloading."""
        parsed_links, duplicates = extract_youtube_links(text)
        videos: list[dict[str, Any]] = []
        errors: list[str] = []

        for item in parsed_links:
            if item.kind in ("playlist", "channel") and expand_collections:
                try:
                    expanded = self._expand_collection(item.url)
                    if not expanded:
                        errors.append(f"No videos found at {item.url}")
                    videos.extend(expanded)
                except Exception as exc:
                    errors.append(f"Could not read {item.url}: {clean_error_text(str(exc))}")
            else:
                videos.append(
                    {
                        "url": item.url,
                        "kind": item.kind,
                        "video_id": item.video_id,
                        "title": "",
                        "channel": "",
                        "duration": None,
                    }
                )

        # A video can occur in multiple collections and as a direct link.
        unique: dict[str, dict[str, Any]] = {}
        for video in videos:
            key = video.get("video_id") or video["url"]
            unique.setdefault(key, video)
        return {
            "count": len(unique),
            "duplicates_skipped": duplicates + len(videos) - len(unique),
            "items": list(unique.values()),
            "errors": errors,
        }

    def add_from_text(
        self, text: str, quality: str | None = None, confirmation_token: str | None = None
    ) -> dict[str, Any]:
        resolved = self.inspect_text(text)
        duplicates = resolved["duplicates_skipped"]
        errors = resolved["errors"]
        added_jobs: list[DownloadJob] = []
        with self._lock:
            chosen_quality = quality if quality in QUALITY_PRESETS else self.settings.quality
            active_keys = {
                job.video_id or job.url for job in self._jobs.values()
                if job.status in ("queued", "fetching", "downloading", "merging")
            }
            pending = [
                v for v in resolved["items"]
                if (v.get("video_id") or v["url"]) not in active_keys
            ]
            count = len(pending)
            duplicates += resolved["count"] - count
            threshold = self.settings.batch_confirm_threshold
            if count and (count > threshold or confirmation_token is not None):
                # Stateless so a new CLI process can confirm. Recheck the actual
                # video IDs, not just the count, before creating any jobs.
                batch = [
                    [v.get("video_id") or v["url"] for v in pending],
                    chosen_quality, self.settings.output_dir, self.settings.skip_existing,
                ]
                token = hashlib.sha256(json.dumps(batch).encode()).hexdigest()[:24]
                if confirmation_token != token:
                    return {
                        "confirmation_required": True,
                        "confirmation_token": token,
                        "resolved_count": count,
                        "batch_confirm_threshold": threshold,
                        "quality": chosen_quality,
                        "output_dir": self.settings.output_dir,
                        "added": [],
                        "duplicates_skipped": duplicates,
                        "errors": errors,
                    }

            for v in pending:
                job = DownloadJob(
                    id=uuid.uuid4().hex[:12],
                    url=v["url"],
                    video_id=v.get("video_id"),
                    quality=chosen_quality,
                    title=v.get("title") or v["url"],
                    channel=v.get("channel") or "",
                    duration=v.get("duration"),
                    status="queued",
                    phase="Queued",
                )
                self._jobs[job.id] = job
                self._job_order.insert(0, job.id)
                added_jobs.append(job)

        if added_jobs:
            self._broadcast("jobs_added", [j.to_dict() for j in reversed(added_jobs)])
            for job in added_jobs:
                self._executor.submit(self._run_job, job.id)

        return {
            "added": [j.to_dict() for j in added_jobs],
            "duplicates_skipped": duplicates,
            "errors": errors,
        }

    def cancel_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            job._cancel_event.set()
            if job.status == "queued":
                job.status = "cancelled"
                job.phase = "Cancelled"
                job.speed = None
                job.eta = None
                data = job.to_dict()
            else:
                job.phase = "Cancelling…"
                data = job.to_dict()
        self._broadcast("job_update", data)
        return data

    def cancel_all(self) -> int:
        cancelled = 0
        updates: list[dict[str, Any]] = []
        with self._lock:
            for job in self._jobs.values():
                if job.status in ("queued", "fetching", "downloading", "merging"):
                    job._cancel_event.set()
                    if job.status == "queued":
                        job.status = "cancelled"
                        job.phase = "Cancelled"
                    else:
                        job.phase = "Cancelling…"
                    updates.append(job.to_dict())
                    cancelled += 1
        for data in updates:
            self._broadcast("job_update", data)
        return cancelled

    def retry_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.status not in ("failed", "cancelled"):
                return None
            job._cancel_event.clear()
            job.status = "queued"
            job.phase = "Queued"
            job.progress = 0.0
            job.speed = None
            job.eta = None
            job.downloaded_bytes = 0
            job.total_bytes = 0
            job.error = ""
            job.auth_error = False
            data = job.to_dict()
        self._broadcast("job_update", data)
        self._executor.submit(self._run_job, job_id)
        return data

    def retry_failed(self) -> int:
        ids: list[str] = []
        with self._lock:
            for jid in self._job_order:
                job = self._jobs.get(jid)
                if job and job.status in ("failed", "cancelled"):
                    ids.append(jid)
        for jid in ids:
            self.retry_job(jid)
        return len(ids)

    def remove_job(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return False
            job._cancel_event.set()
            del self._jobs[job_id]
            if job_id in self._job_order:
                self._job_order.remove(job_id)
        self._broadcast("jobs_removed", [job_id])
        return True

    def clear_finished(self) -> int:
        removed: list[str] = []
        with self._lock:
            for jid in list(self._job_order):
                job = self._jobs.get(jid)
                if job and job.status in ("completed", "skipped", "cancelled"):
                    removed.append(jid)
                    del self._jobs[jid]
                    self._job_order.remove(jid)
        if removed:
            self._broadcast("jobs_removed", removed)
        return len(removed)

    def has_active_downloads(self) -> bool:
        with self._lock:
            return any(
                j.status in ("queued", "fetching", "downloading", "merging")
                for j in self._jobs.values()
            )

    def shutdown(self) -> None:
        self._shutting_down = True
        self.cancel_all()
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _emit_job(self, job: DownloadJob) -> None:
        self._broadcast("job_update", job.to_dict())

    def _build_download_opts(
        self,
        job: DownloadJob,
        output_dir: Path,
        logger: _SilentLogger,
        progress_hook: Callable[[dict[str, Any]], None],
        postprocessor_hook: Callable[[dict[str, Any]], None],
    ) -> dict[str, Any]:
        preset = QUALITY_PRESETS.get(job.quality, QUALITY_PRESETS["1080p"])
        tmpl = FILENAME_TEMPLATES.get(self.settings.filename_template, FILENAME_TEMPLATES["title"])

        opts = self._base_ydl_opts()
        opts.update(
            {
                "format": preset["format"],
                "format_sort": preset["format_sort"],
                "outtmpl": str(output_dir / tmpl),
                "windowsfilenames": True,
                "noplaylist": True,
                "overwrites": not self.settings.skip_existing,
                "retries": 5,
                "fragment_retries": 5,
                "concurrent_fragment_downloads": 4,
                "logger": logger,
                "progress_hooks": [progress_hook],
                "postprocessor_hooks": [postprocessor_hook],
            }
        )

        if preset.get("merge_output_format"):
            opts["merge_output_format"] = preset["merge_output_format"]

        postprocessors: list[dict[str, Any]] = []
        if job.quality == "audio":
            postprocessors.append(
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "m4a",
                    "preferredquality": "0",
                }
            )
        if self.settings.embed_metadata:
            postprocessors.append({"key": "FFmpegMetadata", "add_metadata": True})
        if postprocessors:
            opts["postprocessors"] = postprocessors

        if self.settings.write_subtitles:
            opts["writesubtitles"] = True
            opts["subtitleslangs"] = ["en.*", "en"]
            opts["subtitlesformat"] = "srt/best"

        return opts

    def _cancel_queued_for_auth(self, trigger_job_id: str) -> int:
        """Fail-fast: stop remaining queued jobs when YouTube rejects authentication/cookies."""
        cancelled = 0
        updates: list[dict[str, Any]] = []
        with self._lock:
            for jid, j in self._jobs.items():
                if jid == trigger_job_id:
                    continue
                if j.status == "queued":
                    j._cancel_event.set()
                    j.status = "cancelled"
                    j.phase = "Stopped (YouTube auth/cookies expired)"
                    j.auth_error = True
                    j.error = (
                        "Stopped remaining batch because YouTube rejected authentication on an earlier video. "
                        "Refresh your cookies (Settings -> Cookies) and click Retry Failed."
                    )
                    updates.append(j.to_dict())
                    cancelled += 1
        for data in updates:
            self._broadcast("job_update", data)
        return cancelled

    def _apply_batch_pacing(self, job: DownloadJob, delay_seconds: int) -> None:
        """Space consecutive downloads politely without delaying the first video."""
        if delay_seconds <= 0:
            return
        with self._pace_lock:
            now = time.monotonic()
            if self._last_download_started_at > 0:
                remaining = delay_seconds - (now - self._last_download_started_at)
                if remaining > 0:
                    with self._lock:
                        job.phase = f"Waiting {int(remaining + 0.99)}s before next video…"
                    self._emit_job(job)
                    if job._cancel_event.wait(remaining) or self._shutting_down:
                        raise DownloadCancelled()
            self._last_download_started_at = time.monotonic()

    def _try_auto_refresh_cookies(self, job: DownloadJob) -> bool:
        """Reload Firefox cookies once (with 45s cooldown) if YouTube rotated them."""
        if not self.settings.auto_refresh_cookies:
            return False
        if self.settings.cookies_mode != "browser" or self.settings.cookies_browser != "firefox":
            return False
        with self._cookie_refresh_lock:
            now = time.monotonic()
            if self._last_cookie_refresh_at > 0 and (now - self._last_cookie_refresh_at) < 45.0:
                return True
            with self._lock:
                job.status = "fetching"
                job.phase = "Cookies expired — refreshing Firefox & retrying…"
            self._emit_job(job)
            refreshed = refresh_firefox_cookies(profile=self.settings.cookies_profile)
            if refreshed:
                self._last_cookie_refresh_at = time.monotonic()
            return refreshed

    def _run_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job._cancel_event.is_set() or self._shutting_down:
                if job and job.status != "cancelled":
                    job.status = "cancelled"
                    job.phase = "Cancelled"
                    self._emit_job(job)
                return
            job.status = "fetching"
            job.phase = "Fetching video info…"
            job.error = ""
            job.auth_error = False
            output_dir = Path(self.settings.output_dir)
            skip_existing = self.settings.skip_existing
            delay_seconds = self.settings.delay_seconds
            fail_fast_auth = self.settings.fail_fast_auth
            preset = QUALITY_PRESETS.get(job.quality, QUALITY_PRESETS["1080p"])

        output_dir.mkdir(parents=True, exist_ok=True)
        self._emit_job(job)

        try:
            self._apply_batch_pacing(job, delay_seconds)
        except DownloadCancelled:
            with self._lock:
                job.status = "cancelled"
                job.phase = "Cancelled"
                job.speed = None
                job.eta = None
                job.error = ""
            self._emit_job(job)
            return

        for attempt in range(2):
            logger = _SilentLogger()
            last_emit = 0.0
            final_path_holder: list[str] = []
            stream_state = {"has_video_and_audio": False, "stream_index": 0}

            def progress_hook(d: dict[str, Any]) -> None:
                nonlocal last_emit
                if job._cancel_event.is_set() or self._shutting_down:
                    raise DownloadCancelled()

                status = d.get("status")
                info_dict = d.get("info_dict") or {}
                vcodec = info_dict.get("vcodec")
                acodec = info_dict.get("acodec")
                is_video_only = vcodec not in (None, "none") and acodec in (None, "none")
                is_audio_only = acodec not in (None, "none") and vcodec in (None, "none")

                if status == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    downloaded = d.get("downloaded_bytes") or 0
                    raw_pct = (downloaded / total * 100.0) if total > 0 else 0.0

                    if stream_state["has_video_and_audio"]:
                        if is_video_only:
                            overall_pct = raw_pct * 0.85
                            phase = f"Downloading video ({job.resolution or '1080p'})…"
                        elif is_audio_only:
                            overall_pct = 85.0 + raw_pct * 0.10
                            phase = "Downloading audio…"
                        else:
                            overall_pct = raw_pct * 0.95
                            phase = "Downloading…"
                    else:
                        overall_pct = raw_pct * 0.95
                        phase = "Downloading audio…" if job.quality == "audio" else "Downloading…"

                    now = time.monotonic()
                    with self._lock:
                        job.status = "downloading"
                        job.phase = phase
                        job.progress = min(96.0, max(job.progress if is_audio_only else 0.0, overall_pct))
                        job.speed = d.get("speed")
                        job.eta = d.get("eta")
                        job.downloaded_bytes = int(downloaded)
                        job.total_bytes = int(total)
                    if now - last_emit >= 0.2:
                        last_emit = now
                        self._emit_job(job)

                elif status == "finished":
                    fname = d.get("filename")
                    if fname:
                        final_path_holder.append(fname)
                    stream_state["stream_index"] += 1
                    with self._lock:
                        job.speed = None
                        job.eta = None
                        if stream_state["has_video_and_audio"] and stream_state["stream_index"] == 1:
                            job.progress = 85.0
                            job.phase = "Video downloaded · fetching audio…"
                        else:
                            job.status = "merging"
                            job.progress = 96.0
                            job.phase = "Merging video & audio into MP4…" if job.quality != "audio" else "Finalizing audio…"
                    self._emit_job(job)

            def postprocessor_hook(d: dict[str, Any]) -> None:
                if job._cancel_event.is_set() or self._shutting_down:
                    raise DownloadCancelled()
                pp_status = d.get("status")
                info_dict = d.get("info_dict") or {}
                fp = info_dict.get("filepath") or info_dict.get("_filename")
                if fp:
                    final_path_holder.append(fp)
                if pp_status == "started":
                    with self._lock:
                        job.status = "merging"
                        job.phase = "Merging into 1080p MP4…" if job.quality != "audio" else "Finalizing M4A…"
                        job.speed = None
                        job.eta = None
                    self._emit_job(job)

            opts = self._build_download_opts(job, output_dir, logger, progress_hook, postprocessor_hook)

            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    if job._cancel_event.is_set():
                        raise DownloadCancelled()

                    info = ydl.extract_info(job.url, download=False)
                    if not info:
                        raise RuntimeError(logger.last_error or "Could not fetch video information.")
                    # A nested playlist must never turn one confirmed job into many.
                    if "entries" in info or info.get("_type") in ("playlist", "multi_video"):
                        raise RuntimeError("This entry is a collection. Add its URL separately to review the batch.")

                    if job._cancel_event.is_set():
                        raise DownloadCancelled()

                    requested = info.get("requested_formats") or []
                    stream_state["has_video_and_audio"] = len(requested) >= 2
                    width = info.get("width")
                    height = info.get("height")
                    if not height and requested:
                        for fmt in requested:
                            if fmt.get("height"):
                                width = fmt.get("width")
                                height = fmt.get("height")
                                break
                    res_str = ""
                    if job.quality == "audio":
                        res_str = "M4A Audio"
                    elif width and height:
                        res_str = f"{width}×{height}"
                    elif height:
                        res_str = f"{height}p"

                    with self._lock:
                        job.video_id = info.get("id") or job.video_id
                        job.title = info.get("title") or job.title
                        job.channel = info.get("channel") or info.get("uploader") or job.channel
                        job.duration = info.get("duration") or job.duration
                        job.thumbnail = info.get("thumbnail") or job.thumbnail
                        if res_str:
                            job.resolution = res_str

                    prepared = Path(ydl.prepare_filename(info))
                    final_ext = preset.get("final_ext")
                    expected_path = prepared.with_suffix(f".{final_ext}") if final_ext else prepared
                    if skip_existing and expected_path.exists() and expected_path.stat().st_size > 0:
                        with self._lock:
                            job.status = "skipped"
                            job.phase = "Already downloaded (skipped)"
                            job.progress = 100.0
                            job.filepath = str(expected_path)
                            job.filename = expected_path.name
                            job.filesize = expected_path.stat().st_size
                        self._emit_job(job)
                        return

                    self._emit_job(job)
                    result_info = ydl.process_ie_result(info, download=True)

                    final_fp = ""
                    if isinstance(result_info, dict):
                        req_dls = result_info.get("requested_downloads") or []
                        if req_dls and req_dls[0].get("filepath"):
                            final_fp = req_dls[0]["filepath"]
                    if not final_fp and final_path_holder:
                        final_fp = final_path_holder[-1]
                    if not final_fp or not Path(final_fp).exists():
                        if expected_path.exists():
                            final_fp = str(expected_path)
                        elif prepared.exists():
                            final_fp = str(prepared)

                    final_path_obj = Path(final_fp) if final_fp else None
                    size = final_path_obj.stat().st_size if (final_path_obj and final_path_obj.exists()) else 0

                    with self._lock:
                        job.status = "completed"
                        job.phase = "Completed"
                        job.progress = 100.0
                        job.speed = None
                        job.eta = None
                        if final_path_obj and final_path_obj.exists():
                            job.filepath = str(final_path_obj)
                            job.filename = final_path_obj.name
                            job.filesize = size
                    self._emit_job(job)
                    return

            except DownloadCancelled:
                with self._lock:
                    job.status = "cancelled"
                    job.phase = "Cancelled"
                    job.speed = None
                    job.eta = None
                    job.error = ""
                self._emit_job(job)
                return
            except Exception as exc:
                raw_err = str(exc) or logger.last_error or "Download failed"
                auth_fail = bool(logger.cookies_rotated or is_auth_error_text(raw_err))
                if attempt == 0 and auth_fail and self._try_auto_refresh_cookies(job):
                    continue

                err_msg = clean_error_text(raw_err)
                if logger.cookies_rotated and "rotated" not in err_msg.lower():
                    err_msg = (
                        "Your browser's YouTube cookies expired or were rotated by YouTube. "
                        "Refresh YouTube in Firefox, or export a fresh cookies.txt from a Private/Incognito window "
                        "(then close the Private window immediately) for long-lived unattended downloads. — "
                        + err_msg
                    )
                with self._lock:
                    job.status = "failed"
                    job.phase = "Auth / cookies required" if auth_fail else "Failed"
                    job.speed = None
                    job.eta = None
                    job.error = err_msg
                    job.auth_error = auth_fail
                self._emit_job(job)
                if auth_fail and fail_fast_auth:
                    self._cancel_queued_for_auth(job_id)
                return
