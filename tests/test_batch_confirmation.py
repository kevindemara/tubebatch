"""Confirmation must happen before queue mutation or download workers start."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import cli
import mcp_server
import server
from downloader import AppSettings, DownloadManager


def video(i):
    vid = f"{i:011d}"
    return {"video_id": vid, "url": f"https://youtu.be/{vid}"}


def complete(manager, job_id):
    with manager._lock:
        manager._jobs[job_id].status = "completed"


class BatchConfirmationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "settings.json"
        AppSettings(output_dir=tmp.name).save(self.path)
        self.manager = DownloadManager(self.path)
        self.addCleanup(self.manager.shutdown)
        self.channel = "https://www.youtube.com/@example/videos"
        self.urls = [video(i)["url"] for i in range(26)]

    def test_default_boundary_and_active_duplicates(self):
        with patch.object(self.manager._executor, "submit") as submit:
            preview = self.manager.add_from_text(" ".join(self.urls))
            self.assertEqual(preview["resolved_count"], 26)
            self.assertEqual(preview["batch_confirm_threshold"], 25)
            self.assertEqual(self.manager.get_state_snapshot()["jobs"], [])
            submit.assert_not_called()
            result = self.manager.add_from_text(" ".join(self.urls[:25]))
            self.assertEqual(len(result["added"]), 25)
            result = self.manager.add_from_text(" ".join(self.urls))
            self.assertEqual(len(result["added"]), 1)
            self.assertEqual(result["duplicates_skipped"], 25)
            self.assertEqual(submit.call_count, 26)

    def test_mcp_channel_expansion_approval_and_changed_membership(self):
        def call(**kwargs):
            response = mcp_server.handle_rpc_request({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "download_youtube_videos", "arguments": {
                    "urls": [self.channel, self.urls[0]], **kwargs,
                }},
            }, settings_path=self.path)
            self.assertFalse(response["result"]["isError"])
            return json.loads(response["result"]["content"][0]["text"])

        entries = [video(i) for i in range(26)] + [video(0)]
        with patch.object(DownloadManager, "_expand_collection", return_value=entries), \
             patch.object(DownloadManager, "_run_job", autospec=True, side_effect=complete) as worker:
            preview = call()
            self.assertTrue(preview["confirmation_required"])
            self.assertFalse(preview["ok"])
            self.assertEqual(preview["resolved_count"], 26)
            self.assertEqual(preview["duplicates_skipped"], 2)
            self.assertEqual(preview["results"], [])
            entries[1] = video(100)
            changed = call(confirmation_token=preview["confirmation_token"])
            self.assertTrue(changed["confirmation_required"])
            self.assertNotEqual(changed["confirmation_token"], preview["confirmation_token"])
            worker.assert_not_called()
            done = call(confirmation_token=changed["confirmation_token"])
            self.assertTrue(done["ok"])
            self.assertEqual(done["completed_count"], 26)
            self.assertEqual(worker.call_count, 26)

    def test_inspect_and_download_agree_on_overlapping_collections(self):
        text = f"{self.channel} https://www.youtube.com/playlist?list=PLexample {self.urls[0]}"
        self.manager.update_settings({"batch_confirm_threshold": 2})
        with patch.object(self.manager, "_expand_collection", side_effect=[
            [video(0), video(1)], [video(1), video(2)],
        ] * 2):
            inspected = self.manager.inspect_text(text)
            preview = self.manager.add_from_text(text)
        self.assertEqual(inspected["count"], 3)
        self.assertEqual(inspected["duplicates_skipped"], 2)
        self.assertEqual(preview["resolved_count"], inspected["count"])
        self.assertEqual(preview["duplicates_skipped"], 2)

    def test_api_setting_and_confirmation(self):
        with patch.object(server, "manager", self.manager), patch.object(self.manager._executor, "submit") as submit:
            client = TestClient(server.app)
            for invalid in (-1, True, 1.5):
                self.assertEqual(client.put("/api/settings", json={"batch_confirm_threshold": invalid}).status_code, 422)
            client.put("/api/settings", json={"batch_confirm_threshold": 0}).raise_for_status()
            self.assertEqual(AppSettings.load(self.path).batch_confirm_threshold, 0)
            req = {"text": self.urls[0]}
            preview = client.post("/api/downloads", json=req).json()
            self.assertEqual(preview["resolved_count"], 1)
            req.update(confirmation_token=preview["confirmation_token"], quality="720p")
            changed = client.post("/api/downloads", json=req).json()
            self.assertTrue(changed["confirmation_required"])
            submit.assert_not_called()
            req.update(confirmation_token=changed["confirmation_token"])
            self.assertEqual(len(client.post("/api/downloads", json=req).json()["added"]), 1)
            submit.assert_called_once()

    def test_nested_collection_cannot_download_as_one_video(self):
        with patch("downloader.yt_dlp.YoutubeDL") as ydl, \
             patch.object(self.manager._executor, "submit"):
            inner = ydl.return_value.__enter__.return_value
            inner.extract_info.return_value = {"_type": "playlist", "entries": [video(i) for i in range(50)]}
            added = self.manager.add_from_text(self.urls[0])
            self.manager._run_job(added["added"][0]["id"])
            inner.process_ie_result.assert_not_called()
            self.assertIn("collection", self.manager.get_state_snapshot()["jobs"][0]["error"])

    def test_cli_json_confirmation_across_runs(self):
        self.manager.update_settings({"batch_confirm_threshold": 1})
        args = ["--json", "--quiet", *self.urls[:2]]
        with patch.object(DownloadManager, "_run_job", autospec=True, side_effect=complete) as worker:
            with redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(cli.run_cli(args, self.path), 3)
            result = json.loads(buf.getvalue())
            self.assertTrue(result["confirmation_required"])
            self.assertEqual(result["resolved_count"], 2)
            worker.assert_not_called()
            with redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(cli.run_cli([*args, "--confirm-batch", result["confirmation_token"]], self.path), 0)
            self.assertEqual(json.loads(buf.getvalue())["completed_count"], 2)

    def test_cli_decline_and_approve(self):
        with patch("cli.sys.stdin") as stdin, redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()), \
             patch.object(DownloadManager, "_run_job", autospec=True, side_effect=complete) as worker:
            stdin.isatty.return_value = True
            stdin.readline.side_effect = ["\n", "yes\n"]
            self.assertEqual(cli.run_cli(self.urls, self.path), 3)
            worker.assert_not_called()
            self.assertEqual(cli.run_cli(self.urls, self.path), 0)
            self.assertEqual(worker.call_count, 26)
