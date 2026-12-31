"""Headless on-demand CLI for TubeBatch.

Runs only for the duration of the download, reuses bundled ffmpeg, Node.js
JS-challenge support, and saved settings.json (cookies, proxy, quality), and
exits cleanly with structured JSON output when --json is passed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import updater

TERMINAL_STATUSES = {"completed", "skipped", "failed", "cancelled"}
QUALITY_CHOICES = ["1080p", "1080p_best", "best", "720p", "audio"]
TEMPLATE_CHOICES = ["title", "title_id", "date_title"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tubebatch",
        description="TubeBatch — download YouTube videos on demand in 1080p MP4 with optional proxy and cookies.",
    )
    parser.add_argument(
        "urls",
        nargs="*",
        help="YouTube video, Shorts, Studio, playlist, or channel URLs.",
    )
    parser.add_argument(
        "--urls-file",
        "-f",
        dest="urls_file",
        help="Text file containing YouTube URLs (one per line or mixed text).",
    )
    parser.add_argument(
        "--out",
        "-o",
        dest="output_dir",
        help="Output directory for this run (defaults to saved settings.json output_dir).",
    )
    parser.add_argument(
        "--quality",
        "-q",
        choices=QUALITY_CHOICES,
        default=None,
        help="Quality preset (defaults to saved settings.json, usually 1080p).",
    )
    parser.add_argument(
        "--confirm-batch",
        metavar="TOKEN",
        help="Confirm the exact batch from a previous confirmation request.",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=None,
        help="Parallel downloads (1-4).",
    )
    parser.add_argument(
        "--filename-template",
        choices=TEMPLATE_CHOICES,
        default=None,
        help="Filename format (title, title_id, date_title).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Re-download even if the target file already exists.",
    )
    parser.add_argument(
        "--proxy",
        default=None,
        help="Proxy URL for this run (http://, https://, socks4://, socks5://, socks5h://).",
    )
    parser.add_argument(
        "--geo-verification-proxy",
        dest="geo_verification_proxy",
        default=None,
        help="Optional secondary proxy URL used only for geo verification.",
    )
    parser.add_argument(
        "--no-proxy",
        action="store_true",
        help="Bypass any saved proxy or environment proxy for this run.",
    )
    parser.add_argument(
        "--test-proxy",
        dest="test_proxy",
        default=None,
        help="Test connectivity through the given proxy URL and exit.",
    )
    parser.add_argument(
        "--check-updates",
        dest="check_updates",
        action="store_true",
        help="Check PyPI for newer versions of all dependencies in requirements.txt and exit.",
    )
    parser.add_argument(
        "--update",
        dest="run_update",
        action="store_true",
        help="Upgrade all dependencies in requirements.txt to their latest versions and exit.",
    )
    parser.add_argument(
        "--cookies-browser",
        choices=["firefox", "chrome", "edge", "brave"],
        default=None,
        help="Override cookie browser for this run.",
    )
    parser.add_argument(
        "--cookies-profile",
        default=None,
        help="Optional browser profile name (e.g. 'ytdl' for a dedicated closed Firefox profile).",
    )
    parser.add_argument(
        "--cookies-file",
        default=None,
        help="Override cookies.txt path for this run.",
    )
    parser.add_argument(
        "--no-cookies",
        action="store_true",
        help="Disable cookies for this run.",
    )
    parser.add_argument(
        "--delay",
        type=int,
        default=None,
        help="Seconds to pause between consecutive downloads in a batch (0-30, default 3).",
    )
    parser.add_argument(
        "--no-fail-fast-auth",
        action="store_true",
        help="Continue queued downloads even if YouTube returns an auth/cookie failure.",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Print structured JSON result to stdout (progress goes to stderr).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress stderr progress messages.",
    )
    return parser


def collect_input_text(args: argparse.Namespace) -> str:
    chunks: list[str] = []
    if args.urls:
        chunks.extend(args.urls)
    if args.urls_file:
        p = Path(args.urls_file).expanduser()
        chunks.append(p.read_text(encoding="utf-8"))
    if not chunks and not sys.stdin.isatty():
        chunks.append(sys.stdin.read())
    return "\n".join(chunks).strip()


def run_cli(argv: list[str] | None = None, settings_path: Path | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    # Handle --check-updates and --update BEFORE importing yt-dlp/FastAPI to avoid Windows file locks
    if args.check_updates or args.run_update:
        _, saved_proxy = updater.read_startup_update_prefs(settings_path)
        active_proxy = None if args.no_proxy else (args.proxy or saved_proxy)
        try:
            if args.run_update:
                res = updater.install_updates(proxy_url=active_proxy)
                if args.as_json:
                    print(json.dumps(res, indent=2))
                else:
                    print(res["message"])
                return 0 if res.get("ok") else 1
            else:
                res = updater.check_all_updates(proxy_url=active_proxy, force=True)
                if args.as_json:
                    print(json.dumps(res, indent=2))
                else:
                    for pkg in res["packages"]:
                        inst = pkg["installed"] or "not installed"
                        lat = pkg["latest"] or "unknown"
                        flag = "UPDATE AVAILABLE" if pkg["update_available"] else "up to date"
                        print(f"{pkg['name']:<16} {inst:<12} -> {lat:<12} ({flag})")
                return 0
        except Exception as exc:
            err_payload = {"ok": False, "error": str(exc)}
            if args.as_json:
                print(json.dumps(err_payload, indent=2))
            else:
                print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    from downloader import (
        SETTINGS_FILE,
        DownloadManager,
        test_proxy_connection,
        validate_proxy_url,
    )

    resolved_settings_path = settings_path or SETTINGS_FILE

    if args.test_proxy is not None:
        try:
            res = test_proxy_connection(args.test_proxy)
        except ValueError as exc:
            res = {"ok": False, "proxy": "", "status_code": None, "latency_ms": 0, "error": str(exc)}
        if args.as_json:
            print(json.dumps(res, indent=2))
        elif res["ok"]:
            print(f"OK: {res['proxy']} reachable in {res['latency_ms']} ms (HTTP {res['status_code']})")
        else:
            print(f"FAILED: {res['error']}", file=sys.stderr)
        return 0 if res["ok"] else 1

    try:
        text = collect_input_text(args)
    except OSError as exc:
        err_payload = {"ok": False, "error": f"Could not read URLs input: {exc}", "results": []}
        if args.as_json:
            print(json.dumps(err_payload, indent=2))
        else:
            print(err_payload["error"], file=sys.stderr)
        return 2

    if not text:
        err_payload = {"ok": False, "error": "No YouTube URLs provided.", "results": []}
        if args.as_json:
            print(json.dumps(err_payload, indent=2))
        else:
            parser.print_help(sys.stderr)
        return 2

    mgr = DownloadManager(settings_path=resolved_settings_path)
    try:
        # Per-run overrides stay strictly in memory (settings.json is not modified)
        if args.output_dir:
            mgr.settings.output_dir = str(Path(args.output_dir).expanduser().resolve())
            Path(mgr.settings.output_dir).mkdir(parents=True, exist_ok=True)
        if args.quality:
            mgr.settings.quality = args.quality
        if args.filename_template:
            mgr.settings.filename_template = args.filename_template
        if args.overwrite:
            mgr.settings.skip_existing = False

        if args.no_proxy:
            mgr._force_no_proxy = True
            mgr.settings.proxy_enabled = False
        else:
            if args.proxy:
                mgr.settings.proxy_enabled = True
                mgr.settings.proxy_url = validate_proxy_url(args.proxy)
            if args.geo_verification_proxy:
                mgr.settings.proxy_enabled = True
                mgr.settings.geo_verification_proxy = validate_proxy_url(args.geo_verification_proxy)

        if args.no_cookies:
            mgr.settings.cookies_mode = "none"
        elif args.cookies_file:
            mgr.settings.cookies_mode = "file"
            mgr.settings.cookies_file = str(Path(args.cookies_file).expanduser().resolve())
        elif args.cookies_browser:
            mgr.settings.cookies_mode = "browser"
            mgr.settings.cookies_browser = args.cookies_browser
        if args.cookies_profile is not None:
            mgr.settings.cookies_profile = args.cookies_profile.strip()
        if args.delay is not None:
            mgr.settings.delay_seconds = max(0, min(30, int(args.delay)))
        if args.no_fail_fast_auth:
            mgr.settings.fail_fast_auth = False

        if args.concurrency is not None:
            mgr.settings.concurrency = max(1, min(4, int(args.concurrency)))
            old_exec = mgr._executor
            mgr._executor = ThreadPoolExecutor(
                max_workers=mgr.settings.concurrency, thread_name_prefix="ytdl-cli"
            )
            old_exec.shutdown(wait=False)

        mgr.settings.sanitized()

        token = args.confirm_batch
        while True:
            added_res = mgr.add_from_text(text, quality=mgr.settings.quality, confirmation_token=token)
            if not added_res.get("confirmation_required"):
                break
            token = added_res["confirmation_token"]
            if args.as_json:
                print(json.dumps({**added_res, "ok": False, "results": []}, indent=2))
                return 3
            print(
                f"Resolved {added_res['resolved_count']} videos ({mgr.settings.quality}) "
                f"for {mgr.settings.output_dir}. Nothing queued yet.",
                file=sys.stderr,
            )
            for error in added_res["errors"]:
                print(f"ERROR: {error}", file=sys.stderr)
            if args.quiet or not sys.stdin.isatty():
                print(f"To approve, repeat the command with --confirm-batch {token}", file=sys.stderr)
                return 3
            print("Queue this batch? [y/N] ", end="", file=sys.stderr, flush=True)
            if sys.stdin.readline().strip().lower() not in ("y", "yes"):
                return 3

        added_jobs: list[dict[str, Any]] = added_res.get("added") or []
        expand_errors: list[str] = added_res.get("errors") or []

        if not added_jobs:
            payload = {
                "ok": False,
                "output_dir": mgr.settings.output_dir,
                "quality": mgr.settings.quality,
                "results": [],
                "errors": expand_errors or ["No valid YouTube URLs found."],
            }
            if args.as_json:
                print(json.dumps(payload, indent=2))
            else:
                for e in payload["errors"]:
                    print(f"ERROR: {e}", file=sys.stderr)
            return 1

        target_ids = [j["id"] for j in added_jobs]
        last_status_line: dict[str, str] = {}

        while True:
            snap = mgr.get_state_snapshot()
            by_id = {j["id"]: j for j in snap["jobs"]}
            pending = 0
            for jid in target_ids:
                job = by_id.get(jid)
                if not job:
                    continue
                status = job["status"]
                if not args.quiet:
                    key = f"{status}:{int(job.get('progress') or 0) // 10}"
                    if last_status_line.get(jid) != key:
                        last_status_line[jid] = key
                        pct = int(round(job.get("progress") or 0))
                        label = job.get("title") or job.get("url")
                        res = f" [{job['resolution']}]" if job.get("resolution") else ""
                        print(f"[{status.upper():>11}] {pct:>3}%{res} {label}", file=sys.stderr, flush=True)
                if status not in TERMINAL_STATUSES:
                    pending += 1
            if pending == 0:
                break
            time.sleep(0.25)

        final_snap = mgr.get_state_snapshot()
        final_by_id = {j["id"]: j for j in final_snap["jobs"]}
        results = [final_by_id[jid] for jid in target_ids if jid in final_by_id]

        failed = [r for r in results if r["status"] in ("failed", "cancelled")]
        auth_failed = any(bool(r.get("auth_error")) for r in results)
        ok = len(failed) == 0 and len(expand_errors) == 0

        summary = {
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
                    "id": r["id"],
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

        if args.as_json:
            print(json.dumps(summary, indent=2))
        else:
            for r in summary["results"]:
                if r["status"] in ("completed", "skipped"):
                    print(f"{r['status'].upper()}: {r['filepath']} ({r['resolution']})")
                else:
                    print(f"FAILED: {r['url']} -> {r['error']}", file=sys.stderr)
            for e in expand_errors:
                print(f"ERROR: {e}", file=sys.stderr)

        return 0 if ok else 1
    except ValueError as exc:
        err_payload = {"ok": False, "error": str(exc), "results": []}
        if args.as_json:
            print(json.dumps(err_payload, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        mgr.shutdown()


if __name__ == "__main__":
    raise SystemExit(run_cli())
