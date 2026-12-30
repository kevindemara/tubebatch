"""Unit tests for URL parsing, proxy validation/redaction, API, CLI, and MCP server."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from fastapi.testclient import TestClient

import cli
import mcp_server
import updater
from downloader import (
    AppSettings,
    clean_error_text,
    extract_youtube_links,
    parse_single_youtube_url,
    redact_proxy_url,
    resolve_ffmpeg_exe,
    validate_proxy_url,
)
from server import app


class UrlParsingTests(unittest.TestCase):
    def test_standard_watch_and_dedupe(self) -> None:
        text = """
        https://www.youtube.com/watch?v=dQw4w9WgXcQ
        https://youtu.be/dQw4w9WgXcQ?si=abcdef
        https://studio.youtube.com/video/dQw4w9WgXcQ/edit
        https://m.youtube.com/watch?v=aqz-KE-bpKQ&list=PL12345&index=2
        https://www.youtube.com/shorts/9bZkp7q19f0,
        """
        items, dups = extract_youtube_links(text)
        self.assertEqual(len(items), 3)
        self.assertEqual(dups, 2)
        self.assertEqual(items[0].video_id, "dQw4w9WgXcQ")
        self.assertEqual(items[0].url, "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(items[1].video_id, "aqz-KE-bpKQ")
        self.assertEqual(items[2].video_id, "9bZkp7q19f0")
        self.assertEqual(items[2].url, "https://www.youtube.com/shorts/9bZkp7q19f0")

    def test_playlist_and_channel_urls(self) -> None:
        pl = parse_single_youtube_url("https://www.youtube.com/playlist?list=PLabc12345")
        self.assertIsNotNone(pl)
        assert pl is not None
        self.assertEqual(pl.kind, "playlist")

        ch = parse_single_youtube_url("https://www.youtube.com/@ExampleCreator")
        self.assertIsNotNone(ch)
        assert ch is not None
        self.assertEqual(ch.kind, "channel")
        self.assertEqual(ch.url, "https://www.youtube.com/@ExampleCreator/videos")

    def test_ignores_non_youtube_urls(self) -> None:
        items, dups = extract_youtube_links("https://example.com/watch?v=dQw4w9WgXcQ not-a-url")
        self.assertEqual(items, [])
        self.assertEqual(dups, 0)

    def test_clean_error_text_redacts_proxy_creds(self) -> None:
        raw = "\x1b[0;31mERROR:\x1b[0m ProxyError connecting to http://alice:s3cr3t@proxy.example.com:8080"
        cleaned = clean_error_text(raw)
        self.assertNotIn("\x1b", cleaned)
        self.assertNotIn("alice", cleaned)
        self.assertNotIn("s3cr3t", cleaned)
        self.assertIn("http://***@proxy.example.com:8080", cleaned)


class ProxyAndSettingsTests(unittest.TestCase):
    def test_proxy_validation_and_redaction(self) -> None:
        self.assertEqual(validate_proxy_url("http://127.0.0.1:8080"), "http://127.0.0.1:8080")
        self.assertEqual(validate_proxy_url("socks5h://user:pass@127.0.0.1:1080"), "socks5h://user:pass@127.0.0.1:1080")
        self.assertEqual(validate_proxy_url(""), "")

        with self.assertRaises(ValueError):
            validate_proxy_url("ftp://127.0.0.1:21")
        with self.assertRaises(ValueError):
            validate_proxy_url("not-a-proxy")

        self.assertEqual(
            redact_proxy_url("socks5://user:pass@proxy.example.com:1080"),
            "socks5://***@proxy.example.com:1080",
        )
        self.assertEqual(redact_proxy_url("http://127.0.0.1:8080"), "http://127.0.0.1:8080")

    def test_settings_roundtrip_with_proxy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            s = AppSettings(
                output_dir=tmp,
                quality="1080p",
                concurrency=99,
                proxy_enabled=True,
                proxy_url="socks5://user:secret@127.0.0.1:1080",
            )
            s.save(path)
            loaded = AppSettings.load(path)
            self.assertEqual(loaded.output_dir, tmp)
            self.assertEqual(loaded.concurrency, 4)
            self.assertTrue(loaded.proxy_enabled)
            self.assertEqual(loaded.proxy_url, "socks5://user:secret@127.0.0.1:1080")
            redacted = loaded.to_redacted_dict()
            self.assertEqual(redacted["proxy_url"], "socks5://***@127.0.0.1:1080")

    def test_ffmpeg_available(self) -> None:
        exe = resolve_ffmpeg_exe()
        self.assertIsNotNone(exe)
        assert exe is not None
        self.assertTrue(Path(exe).exists())


class ApiSmokeTests(unittest.TestCase):
    def test_index_state_and_fs(self) -> None:
        client = TestClient(app)
        r = client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("TubeBatch", r.text)
        self.assertIn("Proxy Settings", r.text)

        st = client.get("/api/state")
        self.assertEqual(st.status_code, 200)
        data = st.json()
        self.assertEqual(data["settings"]["quality"], "1080p")
        self.assertTrue(data["system"]["ffmpeg_ready"])

        with tempfile.TemporaryDirectory() as tmp:
            created = client.post("/api/fs/mkdir", json={"parent": tmp, "name": "ChannelArchive"})
            self.assertEqual(created.status_code, 200)
            listed = client.get("/api/fs/list", params={"path": tmp, "mode": "folder"})
            self.assertEqual(listed.status_code, 200)
            self.assertIn("ChannelArchive", [f["name"] for f in listed.json()["folders"]])

            bad_mkdir = client.post("/api/fs/mkdir", json={"parent": tmp, "name": "../escape"})
            self.assertEqual(bad_mkdir.status_code, 400)

        bad_proxy = client.post("/api/test-proxy", json={"proxy_url": "ftp://invalid"})
        self.assertEqual(bad_proxy.status_code, 400)


class CliAndMcpTests(unittest.TestCase):
    def test_cli_invalid_url_json(self) -> None:
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            with redirect_stdout(buf):
                code = cli.run_cli(
                    ["--json", "--quiet", "https://example.com/not-youtube"],
                    settings_path=Path(tmp) / "settings.json",
                )
        self.assertEqual(code, 1)
        data = json.loads(buf.getvalue())
        self.assertFalse(data["ok"])

    def test_cli_invalid_proxy_rejected(self) -> None:
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            with redirect_stdout(buf):
                code = cli.run_cli(
                    ["--json", "--quiet", "--proxy", "ftp://bad", "https://youtu.be/dQw4w9WgXcQ"],
                    settings_path=Path(tmp) / "settings.json",
                )
        self.assertEqual(code, 2)
        data = json.loads(buf.getvalue())
        self.assertFalse(data["ok"])
        self.assertIn("Unsupported proxy scheme", data["error"])

    def test_mcp_initialize_list_and_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            AppSettings(
                output_dir=tmp,
                proxy_enabled=True,
                proxy_url="http://user:topsecret@127.0.0.1:8080",
            ).save(settings_path)

            init_resp = mcp_server.handle_rpc_request(
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                settings_path=settings_path,
            )
            assert init_resp is not None
            self.assertEqual(init_resp["result"]["serverInfo"]["name"], "tubebatch")

            list_resp = mcp_server.handle_rpc_request(
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                settings_path=settings_path,
            )
            assert list_resp is not None
            tool_names = [t["name"] for t in list_resp["result"]["tools"]]
            self.assertIn("download_youtube_videos", tool_names)
            self.assertIn("inspect_youtube_urls", tool_names)
            self.assertIn("get_downloader_status", tool_names)
            self.assertIn("test_proxy", tool_names)

            status_resp = mcp_server.handle_rpc_request(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "get_downloader_status", "arguments": {}},
                },
                settings_path=settings_path,
            )
            assert status_resp is not None
            self.assertFalse(status_resp["result"]["isError"])
            payload = json.loads(status_resp["result"]["content"][0]["text"])
            self.assertNotIn("topsecret", json.dumps(payload))
            self.assertEqual(payload["settings"]["proxy_url"], "http://***@127.0.0.1:8080")
            self.assertTrue(payload["system"]["proxy_active"])

            inspect_resp = mcp_server.handle_rpc_request(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "inspect_youtube_urls",
                        "arguments": {
                            "text": "https://youtu.be/dQw4w9WgXcQ\nhttps://studio.youtube.com/video/dQw4w9WgXcQ/edit",
                            "expand_collections": False,
                        },
                    },
                },
                settings_path=settings_path,
            )
            assert inspect_resp is not None
            insp = json.loads(inspect_resp["result"]["content"][0]["text"])
            self.assertEqual(insp["count"], 1)
            self.assertEqual(insp["duplicates_skipped"], 1)


class UpdaterTests(unittest.TestCase):
    def test_parse_requirements_and_version_compare(self) -> None:
        reqs = updater.parse_requirements()
        names = [r["name"].lower() for r in reqs]
        self.assertIn("yt-dlp", names)
        self.assertIn("fastapi", names)
        self.assertIn("uvicorn", names)
        self.assertIn("imageio-ffmpeg", names)
        self.assertIn("pysocks", names)

        self.assertTrue(updater.is_newer_version("2026.12.20", "2026.12.12"))
        self.assertTrue(updater.is_newer_version("0.171.0", "0.170.4"))
        self.assertTrue(updater.is_newer_version("1.7.1", None))
        self.assertFalse(updater.is_newer_version("2026.12.12", "2026.12.12"))
        self.assertFalse(updater.is_newer_version("2026.12.10", "2026.12.12"))

    def test_updates_check_endpoint_and_cli_mocked(self) -> None:
        from unittest import mock

        updater.invalidate_update_cache()
        with mock.patch.object(updater, "_fetch_pypi_latest", return_value=("9999.1.1", "")):
            client = TestClient(app)
            resp = client.get("/api/updates/check", params={"force": "true"})
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertGreaterEqual(body["outdated_count"], 1)
            self.assertFalse(body["up_to_date"])

            buf = io.StringIO()
            with redirect_stdout(buf):
                code = cli.run_cli(["--check-updates", "--json"])
            self.assertEqual(code, 0)
            cli_body = json.loads(buf.getvalue())
            self.assertGreaterEqual(cli_body["outdated_count"], 1)
        updater.invalidate_update_cache()


class SafeguardsAndCookieRefreshTests(unittest.TestCase):
    def test_profile_and_safeguard_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "settings.json"
            mgr = mcp_server.DownloadManager(settings_path=sp)
            try:
                mgr.update_settings(
                    {
                        "output_dir": tmp,
                        "cookies_mode": "browser",
                        "cookies_browser": "firefox",
                        "cookies_profile": "ytdl",
                        "delay_seconds": 5,
                        "fail_fast_auth": True,
                        "auto_refresh_cookies": True,
                    }
                )
                opts = mgr._base_ydl_opts()
                self.assertEqual(opts["cookiesfrombrowser"], ("firefox", "ytdl"))
                self.assertEqual(mgr.settings.delay_seconds, 5)
            finally:
                mgr.shutdown()

    def test_auto_refresh_retries_and_recovers(self) -> None:
        import time
        from unittest import mock
        import downloader

        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "settings.json"
            mgr = downloader.DownloadManager(settings_path=sp)
            try:
                mgr.update_settings(
                    {
                        "output_dir": tmp,
                        "cookies_mode": "browser",
                        "cookies_browser": "firefox",
                        "delay_seconds": 0,
                        "auto_refresh_cookies": True,
                    }
                )
                # Pre-create target file so second attempt completes cleanly via skip_existing
                target = Path(tmp) / "Recovered Video.mp4"
                target.write_bytes(b"0" * 1024)

                calls = {"n": 0}

                def fake_extract(self_ydl, url, download=False, *a, **kw):
                    calls["n"] += 1
                    if calls["n"] == 1:
                        raise RuntimeError("[youtube] dQw4w9WgXcQ: Sign in to confirm you're not a bot.")
                    return {
                        "id": "dQw4w9WgXcQ",
                        "title": "Recovered Video",
                        "uploader": "Channel",
                        "ext": "mp4",
                        "width": 1920,
                        "height": 1080,
                    }

                with mock.patch.object(downloader, "refresh_firefox_cookies", return_value=True) as mock_ref, \
                     mock.patch.object(downloader.yt_dlp.YoutubeDL, "extract_info", fake_extract):
                    res = mgr.add_from_text("https://www.youtube.com/watch?v=dQw4w9WgXcQ", quality="1080p")
                    jid = res["added"][0]["id"]
                    for _ in range(50):
                        j = [x for x in mgr.get_state_snapshot()["jobs"] if x["id"] == jid][0]
                        if j["status"] in ("completed", "skipped", "failed", "cancelled"):
                            break
                        time.sleep(0.05)
                    self.assertEqual(mock_ref.call_count, 1)
                    self.assertEqual(calls["n"], 2)
                    self.assertEqual(j["status"], "skipped")
            finally:
                mgr.shutdown()

    def test_fail_fast_cancels_remaining_queue_on_auth_failure(self) -> None:
        import time
        from unittest import mock
        import downloader

        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "settings.json"
            mgr = downloader.DownloadManager(settings_path=sp)
            try:
                mgr.update_settings(
                    {
                        "output_dir": tmp,
                        "concurrency": 1,
                        "delay_seconds": 0,
                        "fail_fast_auth": True,
                        "auto_refresh_cookies": False,
                    }
                )
                calls = {"n": 0}

                def always_auth_fail(self_ydl, url, download=False, *a, **kw):
                    calls["n"] += 1
                    raise RuntimeError("[youtube] Sign in to confirm your age.")

                with mock.patch.object(downloader.yt_dlp.YoutubeDL, "extract_info", always_auth_fail):
                    urls = "\n".join(
                        [
                            "https://youtu.be/dQw4w9WgXcQ",
                            "https://youtu.be/aqz-KE-bpKQ",
                            "https://youtu.be/9bZkp7q19f0",
                        ]
                    )
                    mgr.add_from_text(urls, quality="1080p")
                    for _ in range(60):
                        jobs = mgr.get_state_snapshot()["jobs"]
                        if all(j["status"] in ("completed", "skipped", "failed", "cancelled") for j in jobs):
                            break
                        time.sleep(0.05)
                    self.assertEqual(calls["n"], 1)
                    statuses = sorted(j["status"] for j in jobs)
                    self.assertEqual(statuses, ["cancelled", "cancelled", "failed"])
                    self.assertTrue(all(j["auth_error"] for j in jobs))
            finally:
                mgr.shutdown()


if __name__ == "__main__":
    unittest.main()
