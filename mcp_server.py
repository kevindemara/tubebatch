"""Lightweight Model Context Protocol (MCP) stdio server for TubeBatch.

Works natively with Claude Code, Antigravity, Codex, and any MCP-compatible client.
Exposes on-demand YouTube download, URL inspection, proxy testing, and status tools
without requiring the web server to run in the background.
"""

from __future__ import annotations

import contextlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from downloader import (
    QUALITY_PRESETS,
    SETTINGS_FILE,
    DownloadManager,
    test_proxy_connection,
    validate_proxy_url,
)

SERVER_NAME = "tubebatch"
SERVER_VERSION = "1.0.0"
PROTOCOL_VERSION = "2024-11-05"
TERMINAL_STATUSES = {"completed", "skipped", "failed", "cancelled"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "download_youtube_videos",
        "description": (
            "Download one or more YouTube videos (including Shorts, YouTube Studio links, "
            "playlists, and channel /videos URLs) in 1080p MP4 by default. Uses bundled ffmpeg, "
            "Node.js JS-challenge support, saved cookies, and optional proxy configuration. "
            "If confirmation_required is true, show the resolved count and ask the user "
            "before retrying with the returned confirmation_token. Never auto-confirm."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of YouTube URLs to download.",
                },
                "confirmation_token": {
                    "type": "string",
                    "description": "Omit initially. Only pass the returned token after the user approves this batch.",
                },
                "output_dir": {
                    "type": "string",
                    "description": "Optional output folder override for this download.",
                },
                "quality": {
                    "type": "string",
                    "enum": list(QUALITY_PRESETS.keys()),
                    "default": "1080p",
                    "description": "Quality preset (defaults to 1080p H.264 MP4).",
                },
                "proxy": {
                    "type": "string",
                    "description": "Optional proxy URL override (http://, https://, socks5://, socks5h://).",
                },
                "no_proxy": {
                    "type": "boolean",
                    "default": False,
                    "description": "If true, bypass any saved proxy settings for this call.",
                },
                "overwrite": {
                    "type": "boolean",
                    "default": False,
                    "description": "If true, re-download even if the file already exists.",
                },
                "cookies_browser": {
                    "type": "string",
                    "enum": ["firefox", "chrome", "edge", "brave"],
                    "description": "Optional browser name to read YouTube cookies from.",
                },
                "cookies_profile": {
                    "type": "string",
                    "description": "Optional browser profile name (e.g. a dedicated closed Firefox profile).",
                },
                "cookies_file": {
                    "type": "string",
                    "description": "Optional path to a Netscape cookies.txt file.",
                },
                "delay_seconds": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 30,
                    "description": "Optional seconds to pause between videos in a batch (0-30, default 3).",
                },
                "concurrency": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 4,
                    "description": "Optional number of parallel downloads (1-4).",
                },
            },
            "required": ["urls"],
        },
    },
    {
        "name": "inspect_youtube_urls",
        "description": (
            "Parse, normalize, and deduplicate YouTube URLs from text, optionally expanding "
            "playlist or channel URLs into individual video entries without downloading."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Raw text or newline-separated YouTube URLs to inspect.",
                },
                "expand_collections": {
                    "type": "boolean",
                    "default": True,
                    "description": "Expand playlist and channel URLs into individual videos.",
                },
                "proxy": {
                    "type": "string",
                    "description": "Optional proxy URL override for collection lookup.",
                },
            },
            "required": ["text"],
        },
    },
    {
        "name": "get_downloader_status",
        "description": (
            "Return yt-dlp version, ffmpeg/Node.js readiness, default download directory, "
            "and current saved settings (with proxy credentials redacted)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "test_proxy",
        "description": "Test whether an HTTP, HTTPS, or SOCKS proxy URL can reach YouTube.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "proxy_url": {
                    "type": "string",
                    "description": "Proxy URL to test (e.g. http://127.0.0.1:8080 or socks5://127.0.0.1:1080).",
                },
            },
            "required": ["proxy_url"],
        },
    },
]


def _configure_manager(mgr: DownloadManager, args: dict[str, Any]) -> None:
    if args.get("output_dir"):
        mgr.settings.output_dir = str(Path(str(args["output_dir"])).expanduser().resolve())
        Path(mgr.settings.output_dir).mkdir(parents=True, exist_ok=True)
    if args.get("quality") in QUALITY_PRESETS:
        mgr.settings.quality = str(args["quality"])
    if args.get("overwrite"):
        mgr.settings.skip_existing = False

    if args.get("no_proxy"):
        mgr._force_no_proxy = True
        mgr.settings.proxy_enabled = False
    elif args.get("proxy"):
        mgr.settings.proxy_enabled = True
        mgr.settings.proxy_url = validate_proxy_url(str(args["proxy"]))

    if args.get("cookies_file"):
        mgr.settings.cookies_mode = "file"
        mgr.settings.cookies_file = str(Path(str(args["cookies_file"])).expanduser().resolve())
    elif args.get("cookies_browser"):
        mgr.settings.cookies_mode = "browser"
        mgr.settings.cookies_browser = str(args["cookies_browser"])
    if args.get("cookies_profile"):
        mgr.settings.cookies_profile = str(args["cookies_profile"]).strip()
    if args.get("delay_seconds") is not None:
        mgr.settings.delay_seconds = max(0, min(30, int(args["delay_seconds"])))

    if args.get("concurrency") is not None:
        mgr.settings.concurrency = max(1, min(4, int(args["concurrency"])))
        old_exec = mgr._executor
        mgr._executor = ThreadPoolExecutor(
            max_workers=mgr.settings.concurrency, thread_name_prefix="ytdl-mcp"
        )
        old_exec.shutdown(wait=False)

    mgr.settings.sanitized()


def execute_tool(name: str, arguments: dict[str, Any], settings_path: Path = SETTINGS_FILE) -> tuple[dict[str, Any], bool]:
    """Execute an MCP tool call and return (result_dict, is_error)."""
    with contextlib.redirect_stdout(sys.stderr):
        if name == "get_downloader_status":
            mgr = DownloadManager(settings_path=settings_path)
            try:
                return (
                    {
                        "system": mgr.get_system_info(),
                        "settings": mgr.settings.to_redacted_dict(),
                    },
                    False,
                )
            finally:
                mgr.shutdown()

        if name == "test_proxy":
            proxy_url = str(arguments.get("proxy_url") or "").strip()
            try:
                res = test_proxy_connection(proxy_url)
                return res, not res["ok"]
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}, True

        if name == "inspect_youtube_urls":
            text = str(arguments.get("text") or "").strip()
            if not text:
                return {"ok": False, "error": "Missing 'text' argument."}, True
            mgr = DownloadManager(settings_path=settings_path)
            try:
                _configure_manager(mgr, arguments)
                expand = bool(arguments.get("expand_collections", True))
                data = mgr.inspect_text(text, expand_collections=expand)
                return {"ok": len(data["errors"]) == 0, **data}, False
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}, True
            finally:
                mgr.shutdown()

        if name == "download_youtube_videos":
            raw_urls = arguments.get("urls")
            if isinstance(raw_urls, str):
                text = raw_urls.strip()
            elif isinstance(raw_urls, list):
                text = "\n".join(str(u) for u in raw_urls if u).strip()
            else:
                text = ""
            if not text:
                return {"ok": False, "error": "Provide at least one YouTube URL in 'urls'."}, True

            mgr = DownloadManager(settings_path=settings_path)
            try:
                _configure_manager(mgr, arguments)
                added_res = mgr.add_from_text(
                    text, quality=mgr.settings.quality, confirmation_token=arguments.get("confirmation_token")
                )
                if added_res.get("confirmation_required"):
                    return {
                        **added_res,
                        "ok": False,
                        "results": [],
                        "message": (
                            f"Resolved {added_res['resolved_count']} videos. Nothing was queued. "
                            "Ask the user for approval before repeating this call with the returned "
                            "confirmation_token. Do not split the batch to avoid confirmation."
                        ),
                    }, False
                added_jobs = added_res.get("added") or []
                expand_errors = added_res.get("errors") or []

                if not added_jobs:
                    return (
                        {
                            "ok": False,
                            "output_dir": mgr.settings.output_dir,
                            "results": [],
                            "errors": expand_errors or ["No valid YouTube URLs found."],
                        },
                        True,
                    )

                target_ids = [j["id"] for j in added_jobs]
                while True:
                    snap = mgr.get_state_snapshot()
                    by_id = {j["id"]: j for j in snap["jobs"]}
                    if all(
                        (by_id.get(jid, {}).get("status") in TERMINAL_STATUSES)
                        for jid in target_ids
                    ):
                        break
                    time.sleep(0.25)

                final_snap = mgr.get_state_snapshot()
                final_by_id = {j["id"]: j for j in final_snap["jobs"]}
                results = [final_by_id[jid] for jid in target_ids if jid in final_by_id]
                failed = [r for r in results if r["status"] in ("failed", "cancelled")]
                auth_failed = any(bool(r.get("auth_error")) for r in results)
                ok = len(failed) == 0 and len(expand_errors) == 0

                payload = {
                    "ok": ok,
                    "auth_failed": auth_failed,
                    "auth_hint": (
                        "YouTube rejected cookies/sign-in. Refresh cookies.txt from a closed Private/Incognito window "
                        "or sign into your dedicated Firefox profile and retry."
                        if auth_failed
                        else ""
                    ),
                    "output_dir": mgr.settings.output_dir,
                    "quality": mgr.settings.quality,
                    "proxy_active": mgr.get_system_info()["proxy_active"],
                    "completed_count": sum(1 for r in results if r["status"] in ("completed", "skipped")),
                    "failed_count": len(failed),
                    "results": [
                        {
                            "url": r["url"],
                            "video_id": r["video_id"],
                            "title": r["title"],
                            "channel": r["channel"],
                            "status": r["status"],
                            "resolution": r["resolution"],
                            "filepath": r["filepath"],
                            "filename": r["filename"],
                            "filesize": r["filesize"],
                            "auth_error": bool(r.get("auth_error")),
                            "error": r["error"],
                        }
                        for r in results
                    ],
                    "errors": expand_errors,
                }
                return payload, not ok
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}, True
            finally:
                mgr.shutdown()

        return {"ok": False, "error": f"Unknown tool: {name}"}, True


def handle_rpc_request(msg: dict[str, Any], settings_path: Path = SETTINGS_FILE) -> dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 request and return a response dict (or None for notifications)."""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or (req_id is None and str(method or "").startswith("notifications/")):
        return None

    if method == "initialize":
        client_ver = params.get("protocolVersion") or PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": client_ver,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        result_obj, is_error = execute_tool(tool_name, arguments, settings_path=settings_path)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(result_obj, indent=2)}],
                "isError": is_error,
            },
        }

    if req_id is None:
        return None

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def _read_message(stream: Any) -> tuple[dict[str, Any] | None, bool]:
    """Read one JSON-RPC message. Returns (message, uses_content_length_framing)."""
    while True:
        line = stream.readline()
        if not line:
            return None, False
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            length = int(stripped.split(b":", 1)[1].strip())
            # Drain remaining header lines until blank line
            while True:
                hdr = stream.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            body = stream.read(length)
            if not body:
                return None, True
            return json.loads(body.decode("utf-8")), True
        return json.loads(stripped.decode("utf-8")), False


def _write_message(stream: Any, payload: dict[str, Any], use_content_length: bool) -> None:
    encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    if use_content_length:
        header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
        stream.write(header + encoded)
    else:
        stream.write(encoded + b"\n")
    stream.flush()


def main() -> None:
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer

    while True:
        try:
            msg, framed = _read_message(stdin)
        except Exception as exc:
            print(f"[tubebatch MCP] Parse error: {exc}", file=sys.stderr, flush=True)
            continue
        if msg is None:
            break
        response = handle_rpc_request(msg)
        if response is not None:
            _write_message(stdout, response, use_content_length=framed)


if __name__ == "__main__":
    main()
