"""Local FastAPI server providing REST API, SSE live progress, and browser UI."""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import string
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from downloader import (
    BASE_DIR,
    DEFAULT_DOWNLOAD_DIR,
    DownloadManager,
    test_proxy_connection,
)
import updater

STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="TubeBatch", docs_url=None, redoc_url=None)
manager = DownloadManager()

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class DownloadRequest(BaseModel):
    text: str
    quality: str | None = None
    confirmation_token: str | None = None


class OpenFolderRequest(BaseModel):
    path: str | None = None
    reveal_file: str | None = None


class SettingsUpdateRequest(BaseModel):
    output_dir: str | None = None
    batch_confirm_threshold: int | None = Field(default=None, ge=0, strict=True)
    quality: str | None = None
    concurrency: int | None = None
    filename_template: str | None = None
    skip_existing: bool | None = None
    embed_metadata: bool | None = None
    write_subtitles: bool | None = None
    cookies_mode: str | None = None
    cookies_browser: str | None = None
    cookies_profile: str | None = None
    cookies_file: str | None = None
    proxy_enabled: bool | None = None
    proxy_url: str | None = None
    geo_verification_proxy: str | None = None
    delay_seconds: int | None = None
    fail_fast_auth: bool | None = None
    auto_refresh_cookies: bool | None = None
    auto_check_updates: bool | None = None
    auto_update_on_start: bool | None = None


class ProxyTestRequest(BaseModel):
    proxy_url: str


class MkdirRequest(BaseModel):
    parent: str
    name: str


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/state")
async def get_state() -> JSONResponse:
    return JSONResponse(manager.get_state_snapshot())


@app.get("/api/events")
async def sse_events(request: Request) -> StreamingResponse:
    loop = asyncio.get_running_loop()
    queue = manager.subscribe(loop)

    async def event_stream():
        try:
            init_data = json.dumps(manager.get_state_snapshot())
            yield f"event: init\ndata: {init_data}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"event: {msg['event']}\ndata: {json.dumps(msg['data'])}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            manager.unsubscribe(queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/downloads")
async def add_downloads(req: DownloadRequest) -> JSONResponse:
    if not req.text or not req.text.strip():
        raise HTTPException(status_code=400, detail="Please paste at least one YouTube link.")
    result = await asyncio.to_thread(manager.add_from_text, req.text, req.quality, req.confirmation_token)
    return JSONResponse(result)


@app.post("/api/downloads/{job_id}/cancel")
async def cancel_download(job_id: str) -> JSONResponse:
    data = manager.cancel_job(job_id)
    if not data:
        raise HTTPException(status_code=404, detail="Download job not found.")
    return JSONResponse(data)


@app.post("/api/downloads/{job_id}/retry")
async def retry_download(job_id: str) -> JSONResponse:
    data = manager.retry_job(job_id)
    if not data:
        raise HTTPException(status_code=404, detail="Job cannot be retried.")
    return JSONResponse(data)


@app.delete("/api/downloads/{job_id}")
async def delete_download(job_id: str) -> JSONResponse:
    ok = manager.remove_job(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Download job not found.")
    return JSONResponse({"removed": job_id})


@app.post("/api/downloads/cancel-all")
async def cancel_all() -> JSONResponse:
    count = manager.cancel_all()
    return JSONResponse({"cancelled": count})


@app.post("/api/downloads/retry-failed")
async def retry_failed() -> JSONResponse:
    count = manager.retry_failed()
    return JSONResponse({"retried": count})


@app.post("/api/downloads/clear-finished")
async def clear_finished() -> JSONResponse:
    count = manager.clear_finished()
    return JSONResponse({"cleared": count})


@app.get("/api/settings")
async def get_settings() -> JSONResponse:
    return JSONResponse(manager.settings.to_dict())


@app.put("/api/settings")
async def put_settings(req: SettingsUpdateRequest) -> JSONResponse:
    patch = req.model_dump(exclude_none=True)
    if "output_dir" in patch and not patch["output_dir"].strip():
        raise HTTPException(status_code=400, detail="Download folder cannot be empty.")
    try:
        updated = manager.update_settings(patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not save settings: {exc}") from exc
    return JSONResponse(updated)


@app.post("/api/test-proxy")
async def test_proxy(req: ProxyTestRequest) -> JSONResponse:
    try:
        result = await asyncio.to_thread(test_proxy_connection, req.proxy_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(result)


@app.post("/api/open-folder")
async def open_folder(req: OpenFolderRequest) -> JSONResponse:
    if req.reveal_file:
        target = Path(req.reveal_file)
        if target.exists():
            resolved = str(target.resolve())
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", resolved])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", resolved])
            else:
                subprocess.Popen(["xdg-open", str(target.parent.resolve())])
            return JSONResponse({"opened": resolved})

    folder = Path(req.path or manager.settings.output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    resolved_dir = str(folder.resolve())
    if sys.platform == "win32":
        os.startfile(resolved_dir)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", resolved_dir])
    else:
        subprocess.Popen(["xdg-open", resolved_dir])
    return JSONResponse({"opened": resolved_dir})


def _get_drives() -> list[str]:
    if sys.platform != "win32":
        return ["/"]
    drives: list[str] = []
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if os.path.exists(root):
            drives.append(root)
    return drives


def _get_folder_shortcuts() -> list[dict[str, str]]:
    home = Path.home()
    candidates = [
        ("Videos", home / "Videos"),
        ("Movies", home / "Movies"),
        ("Downloads", home / "Downloads"),
        ("Desktop", home / "Desktop"),
        ("Documents", home / "Documents"),
        ("App Default", DEFAULT_DOWNLOAD_DIR),
    ]
    shortcuts: list[dict[str, str]] = []
    seen: set[str] = set()
    for label, path in candidates:
        if path.exists():
            resolved = str(path.resolve())
            if resolved.lower() not in seen:
                seen.add(resolved.lower())
                shortcuts.append({"label": label, "path": resolved})
    return shortcuts


@app.get("/api/fs/list")
async def list_filesystem(
    path: str | None = Query(default=None),
    mode: str = Query(default="folder"),
) -> JSONResponse:
    raw_target = (path or "").strip()
    if raw_target:
        target = Path(raw_target).expanduser()
        if target.is_file():
            target = target.parent
    else:
        target = Path(manager.settings.output_dir)

    if not target.exists():
        fallback = target
        while fallback != fallback.parent and not fallback.exists():
            fallback = fallback.parent
        target = fallback if fallback.exists() else DEFAULT_DOWNLOAD_DIR
        target.mkdir(parents=True, exist_ok=True)

    try:
        resolved = target.resolve()
    except OSError:
        resolved = target

    parent_path = str(resolved.parent) if resolved.parent != resolved else None
    folders: list[dict[str, str]] = []
    files: list[dict[str, str]] = []

    try:
        with os.scandir(resolved) as it:
            for entry in it:
                name = entry.name
                if name.startswith("$") or name in ("System Volume Information", "Recovery"):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        folders.append({"name": name, "path": entry.path})
                    elif mode == "file" and entry.is_file(follow_symlinks=False):
                        if name.lower().endswith(".txt"):
                            files.append({"name": name, "path": entry.path})
                except OSError:
                    continue
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=f"Permission denied reading {resolved}") from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Could not read folder: {exc}") from exc

    folders.sort(key=lambda x: x["name"].lower())
    files.sort(key=lambda x: x["name"].lower())

    return JSONResponse(
        {
            "current_path": str(resolved),
            "parent_path": parent_path,
            "drives": _get_drives(),
            "shortcuts": _get_folder_shortcuts(),
            "folders": folders,
            "files": files,
        }
    )


@app.post("/api/fs/mkdir")
async def create_folder(req: MkdirRequest) -> JSONResponse:
    name = (req.name or "").strip()
    if not name or any(ch in name for ch in ("/", "\\", ":", "*", "?", '"', "<", ">", "|")) or name in (".", ".."):
        raise HTTPException(status_code=400, detail="Enter a valid folder name.")
    parent = Path(req.parent).expanduser()
    if not parent.exists() or not parent.is_dir():
        raise HTTPException(status_code=400, detail="Parent folder does not exist.")
    target = parent / name
    try:
        target.mkdir(parents=False, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Could not create folder: {exc}") from exc
    return JSONResponse({"path": str(target.resolve()), "name": target.name})


@app.get("/api/updates/check")
async def check_updates(force: bool = Query(default=False)) -> JSONResponse:
    proxy_url = manager.settings.effective_proxy()
    try:
        result = await asyncio.to_thread(updater.check_all_updates, proxy_url=proxy_url, force=force)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Update check failed: {exc}") from exc
    return JSONResponse(result)


@app.post("/api/updates/install")
async def install_dependency_updates() -> JSONResponse:
    if manager.has_active_downloads():
        raise HTTPException(
            status_code=409,
            detail="Please wait for active downloads to finish before updating dependencies.",
        )
    proxy_url = manager.settings.effective_proxy()

    def _run_upgrade() -> dict[str, Any]:
        res = updater.install_updates(proxy_url=proxy_url)
        try:
            import yt_dlp.version as ytdlp_ver

            importlib.reload(ytdlp_ver)
        except Exception:
            pass
        res["system"] = manager.get_system_info()
        return res

    try:
        result = await asyncio.to_thread(_run_upgrade)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return JSONResponse(result)


@app.post("/api/update-ytdlp")
async def update_ytdlp() -> JSONResponse:
    return await install_dependency_updates()


@app.post("/api/shutdown")
async def shutdown_server() -> JSONResponse:
    manager.shutdown()

    def _exit_soon() -> None:
        os._exit(0)

    threading.Timer(0.35, _exit_soon).start()
    return JSONResponse({"status": "stopping"})
