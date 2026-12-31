<p align="center">
  <img src="assets/banner.svg" alt="TubeBatch — Local bulk downloader for YouTube" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Default_Quality-1080p_H.264_MP4-dc2626" alt="Default quality is 1080p H.264 MP4">
  <img src="https://img.shields.io/badge/FFmpeg-Bundled-007808" alt="FFmpeg Bundled">
  <img src="https://img.shields.io/badge/MCP-Ready-6d28d9" alt="MCP Ready">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-475569" alt="Windows | macOS | Linux">
  <img src="https://img.shields.io/badge/License-MIT-16a34a" alt="MIT License">
</p>

**TubeBatch** is a local bulk downloader for YouTube. Paste video links, YouTube Studio links, playlists, or a channel’s `/videos` page. Choose a quality preset for the batch, from 720p to the highest available resolution, or save audio only. TubeBatch bundles `ffmpeg` so you can start without installing it separately.

Use it through the **local browser UI**, run it **on demand from the CLI** (zero background resource usage), route traffic through **HTTP/HTTPS/SOCKS5 proxies**, or connect it natively to **Codex**, **Claude Code**, and **Antigravity** via CLI or its built-in **MCP server**.

## Demo

This 23-second silent demo shows a sample download queue, proxy settings, and how an MCP agent spots duplicate links.

https://github.com/user-attachments/assets/6f5ab6d5-9878-46fd-b7d9-0c084187e648

---

## Highlights

| Capability | Details |
|---|---|
| **1080p MP4 by Default** | Automatically fetches 1080p H.264 video + AAC audio and merges into `.mp4` via bundled `ffmpeg` (`imageio-ffmpeg`). Presets also include Best-Codec 1080p, Highest Available (up to 4K), 720p, and Audio-Only M4A. |
| **Smart Bulk Link Parsing** | Extracts and deduplicates links from pasted lists or messy text: `youtube.com/watch`, `youtu.be`, Shorts, Live, **YouTube Studio** (`studio.youtube.com/video/<id>/edit`), playlists, and channel `/videos` pages. |
| **Large batch confirmation** | Review the count before queuing more than 25 videos in the [web UI, CLI or MCP](#large-batch-confirmation). Adjust the limit in Settings. |
| **Modern Local Browser UI** | Adaptive light/dark UI with live SSE progress, speed & ETA, parallel downloads (1–4), in-browser folder picker, retry/cancel, skip-existing files, and automatic dependency update checks + one-click **Update All**. |
| **Configurable Proxy Support** | Supports `http://`, `https://`, `socks4://`, `socks4a://`, `socks5://`, and `socks5h://` (with optional `user:pass@` authentication), geo-verification proxy, live **Test Proxy**, and automatic credential redaction. |
| **Cookies & Auth** | Optional browser cookies (Firefox recommended on Windows) or Netscape `cookies.txt` for age-restricted, private, or members-only videos on your own channel. |
| **AI Agent Ready** | Includes both an on-demand JSON CLI (`tubebatch.cmd` / `tubebatch.sh`) and a zero-dependency **MCP stdio server** (`mcp_server.py`) for **Codex**, **Claude Code**, and **Antigravity**. |

---

## Requirements

- **Python 3.10+**
- **Node.js** *(recommended — automatically used by `yt-dlp` to solve YouTube JS challenges for 1080p+ formats)*
- `ffmpeg` is installed automatically inside `.venv` via `imageio-ffmpeg` (no separate download required)

---

## Quick Start

```bash
git clone https://github.com/kevindemara/tubebatch.git
cd tubebatch
```

### Launch the Browser UI
- **Windows:** Double-click **`Launch TubeBatch.bat`** (auto-creates `.venv`, installs dependencies on first launch, starts the local server, and opens `http://127.0.0.1:8765`).
- **macOS / Linux:**
  ```bash
  chmod +x launch.sh tubebatch.sh
  ./launch.sh
  ```

### Manual Environment Setup (Optional)
```bash
python -m venv .venv

# Windows
.venv\Scripts\pip install -r requirements.txt

# macOS / Linux
.venv/bin/pip install -r requirements.txt
```

---

## Browser UI Workflow

1. Start TubeBatch (`Launch TubeBatch.bat` or `./launch.sh`).
2. Paste one or many YouTube links into the text box (or click **Paste Clipboard**).
3. Click **Change…** to pick your output folder with the built-in folder picker (or keep `./downloads`).
4. Choose a **Quality** preset (1080p by default), start the download, and monitor live per-video progress, speed, ETA, and resolution badges.
5. Click **Show File** on any completed video to reveal it in Explorer / Finder, or click **Quit** in the top-right bar to stop the local server cleanly.

All UI settings persist locally to `settings.json` (git-ignored).

## Large batch confirmation

By default, **up to 25 videos** start automatically. If one channel link resolves to 26 or more videos, TubeBatch queues **none** of them until you approve. The same rule applies to playlists, pasted links and mixed batches.

TubeBatch expands collections, removes duplicates and excludes videos already active in the same queue. The count includes files that may later be skipped on disk. To change the limit across all three interfaces, open **Settings → Confirm batches over this many videos** or set `batch_confirm_threshold` in `settings.json`. Set it to `0` to confirm every nonempty batch.

- **Web UI** — Review the count, quality and destination. Select **Queue** to proceed or **Cancel** to keep editing the links.
- **CLI** — Respond to the terminal prompt. Pressing Enter declines. With `--json`, `--quiet` or noninteractive input, the CLI exits with code `3` without waiting for input. After approval, repeat the command with `--confirm-batch <TOKEN>`. JSON callers get the token in `confirmation_token`.
- **MCP** — Call `download_youtube_videos` without a token. When `confirmation_required` is true, the agent should show the count and destination, ask the user, and stop until they approve. The tool returns a normal MCP result with `ok: false` and no downloads.

Example response excerpt for a channel with 142 videos

```json
{
  "ok": false,
  "confirmation_required": true,
  "resolved_count": 142,
  "batch_confirm_threshold": 25,
  "confirmation_token": "<returned token>",
  "results": []
}
```

After approval, repeat the same MCP call with `"confirmation_token": "<returned token>"` added to its arguments. TubeBatch resolves the links again. If the videos, their order, quality, destination or overwrite setting changed, review the new request. The token identifies a batch and can be reused for that exact batch, so agents must ask before submitting it.

To preview links without starting even a small batch, use `inspect_youtube_urls`.

---

## On-Demand CLI (Zero Background Process)

`tubebatch.cmd` (Windows) and `./tubebatch.sh` (macOS/Linux) run **only while downloading** and exit cleanly as soon as the batch finishes—no persistent background server or idle memory usage. CLI runs reuse your saved `settings.json` (cookies, proxy, quality, folder) while allowing per-run overrides without modifying `settings.json`.

### Examples

```powershell
# Windows — single or multiple URLs with JSON output
tubebatch.cmd "https://www.youtube.com/watch?v=VIDEO_ID" --out "C:\Videos\YouTube" --quality 1080p --json
```

```bash
# macOS / Linux — batch from a text file
./tubebatch.sh --urls-file links.txt --out "$HOME/Videos/YouTube" --quality 1080p --json --quiet
```

### CLI Options

| Flag | Description |
|---|---|
| `--out`, `-o <DIR>` | Override destination folder for this run |
| `--quality`, `-q <PRESET>` | `1080p` (default), `1080p_best`, `best`, `720p`, `audio` |
| `--urls-file`, `-f <FILE>` | Read YouTube URLs from a text file |
| `--confirm-batch <TOKEN>` | Approve the previously reviewed batch of videos |
| `--concurrency <1-4>` | Number of parallel downloads |
| `--filename-template <NAME>` | `title`, `title_id`, or `date_title` |
| `--overwrite` | Re-download even if the output file already exists |
| `--proxy <URL>` | Route this run through an HTTP, HTTPS, or SOCKS proxy |
| `--geo-verification-proxy <URL>` | Optional proxy used only for geo verification |
| `--no-proxy` | Bypass any saved or environment proxy for this run |
| `--test-proxy <URL>` | Test proxy reachability to YouTube and exit |
| `--check-updates` | Check PyPI for newer versions of all `requirements.txt` dependencies and exit |
| `--update` | Upgrade all `requirements.txt` dependencies to their latest versions and exit |
| `--cookies-browser <NAME>` | `firefox`, `chrome`, `edge`, or `brave` |
| `--cookies-profile <NAME>` | Optional browser profile name (e.g. a dedicated closed Firefox profile) |
| `--cookies-file <PATH>` | Path to a Netscape `cookies.txt` file |
| `--no-cookies` | Disable cookies for this run |
| `--delay <SECONDS>` | Seconds to pause between consecutive videos in a batch (`0`–`30`, default `3`) |
| `--no-fail-fast-auth` | Continue queued videos even if YouTube returns an auth/cookie failure |
| `--json` | Emit structured JSON to `stdout` (progress goes to `stderr`) |
| `--quiet` | Suppress `stderr` progress lines |

### JSON Response Schema (`--json`)

Exit code `0` means every item completed or was skipped because the file already exists. Codes `1` and `2` indicate errors. Code `3` means [batch confirmation](#large-batch-confirmation) is pending or was declined.

```json
{
  "ok": true,
  "output_dir": "/path/to/downloads",
  "quality": "1080p",
  "proxy_active": false,
  "completed_count": 1,
  "failed_count": 0,
  "results": [
    {
      "id": "a1b2c3d4e5f6",
      "url": "https://www.youtube.com/watch?v=VIDEO_ID",
      "video_id": "VIDEO_ID",
      "title": "Example Video",
      "channel": "Example Channel",
      "status": "completed",
      "resolution": "1920×1080",
      "filepath": "/path/to/downloads/Example Video.mp4",
      "filename": "Example Video.mp4",
      "filesize": 123456789,
      "error": ""
    }
  ],
  "errors": []
}
```

---

## Dependency Updates & Auto-Update

YouTube frequently changes video delivery formats, so keeping `yt-dlp` and related packages current prevents download errors:

- **Automatic check on load:** Enabled by default. When the browser UI opens, TubeBatch checks every package in `requirements.txt` (`yt-dlp`, `fastapi`, `uvicorn`, `imageio-ffmpeg`, `PySocks`) against PyPI in the background and shows an **↑ Updates** button in the top bar whenever newer versions are available.
- **One-click Update All:** Open **Settings → Dependencies & Updates** (or click the **↑ Updates** header pill) to view installed vs. latest versions for every dependency and click **Check Now** or **Update All**.
- **Auto-update on startup:** Enable **Automatically install updates on startup** in **Settings → Dependencies & Updates** to have `run.py` automatically upgrade outdated dependencies before starting the server (avoiding Windows file locks on native libraries). Pass `--skip-auto-update` to `run.py` to skip it for a single launch.
- **CLI updates:** Run `tubebatch.cmd --check-updates` / `tubebatch.cmd --update` (or `./tubebatch.sh --check-updates` / `./tubebatch.sh --update`), optionally with `--json`.

---

## Proxy Configuration

TubeBatch supports `http://`, `https://`, `socks4://`, `socks4a://`, `socks5://`, and `socks5h://` proxies, including authenticated URLs (`socks5://user:pass@host:1080`). Embedded credentials are automatically redacted (`***@host:port`) in tooltips, error logs, and MCP status responses.

### 1. Browser UI
Open **Settings → Proxy Settings**, check **Route downloads through a proxy server**, enter your proxy URL, click **Test Proxy** to check reachability and latency, and click **Save Settings**. When active, a clickable **Proxy On** badge appears in the top bar.

### 2. CLI Flags
```bash
# Download via SOCKS5 proxy
./tubebatch.sh "https://www.youtube.com/watch?v=VIDEO_ID" --proxy "socks5://127.0.0.1:1080" --json

# Test proxy reachability before downloading
./tubebatch.sh --test-proxy "http://127.0.0.1:8080" --json

# Ignore saved proxy for a single run
./tubebatch.sh "https://www.youtube.com/watch?v=VIDEO_ID" --no-proxy --json
```

### 3. Environment Variable
When proxy is disabled in `settings.json`, setting `TUBEBATCH_PROXY` applies automatically to CLI and MCP calls without writing proxy credentials to disk:
```bash
# PowerShell
$env:TUBEBATCH_PROXY = "socks5://127.0.0.1:1080"

# bash / zsh
export TUBEBATCH_PROXY="socks5://127.0.0.1:1080"
```

---

## Cookies & Age-Restricted / Private Videos

If YouTube asks for sign-in (age-restricted videos, bot verification, or private/members-only videos on your channel):

1. **Dedicated closed Firefox profile (zero extensions):** Run `firefox -P`, create a dedicated profile (e.g. `ytdl`), sign in to `https://www.youtube.com` once, then **close that profile** and never browse YouTube in it. In **Settings → Cookies & Channel Authentication**, pick **Read from browser → Firefox** and set **Profile Name** to `ytdl` (or pass `--cookies-browser firefox --cookies-profile ytdl`).
2. **Exported `cookies.txt` (best for Chrome/Edge/Brave & 24/7 automations):** Chrome and Edge on Windows lock/encrypt their cookie databases while running, and active browser sessions periodically rotate YouTube cookies. For long-lived unattended runs:
   - Open a **Private / Incognito** window (with a Netscape cookie exporter like *Get cookies.txt LOCALLY* enabled in Incognito).
   - Sign in to `https://www.youtube.com`, then navigate to `https://www.youtube.com/robots.txt` in that same tab.
   - Export `cookies.txt` and **immediately close the Private/Incognito window** so the browser does not rotate the exported session.
   - Select the file in **Settings → Cookies & Channel Authentication → `cookies.txt` file → Browse…** (or pass `--cookies-file`).

**Built-in batch & cookie safeguards:**
- **Auto-refresh Firefox cookies:** Enabled by default when using Firefox cookies. If YouTube rotates a session token mid-batch, TubeBatch automatically triggers Firefox to load `https://www.youtube.com/robots.txt` (headlessly if Firefox is closed or using a dedicated profile) to flush fresh cookies and retries once seamlessly.
- **Polite batch pacing:** Defaults to a **3-second delay** between consecutive videos in a batch (0s delay on single-video downloads).
- **Fail-fast auth detection:** If authentication still fails after cookie refresh, TubeBatch immediately stops remaining queued items and sets `"auth_failed": true` + `"auth_hint"` in CLI/MCP JSON output so automated agents alert cleanly instead of failing through an entire list.

Keep `cookies.txt` and `settings.json` private—both are excluded in `.gitignore`.

---

## AI Agent Integrations (Codex, Claude Code & Antigravity)

TubeBatch works with **Codex**, **Claude Code**, and **Antigravity** in two ways:

1. **On-Demand CLI (`tubebatch.cmd` / `tubebatch.sh`)** — Zero background server; spawns only during a download, returns clean JSON on `stdout`, and exits immediately.
2. **Built-in MCP stdio Server (`mcp_server.py`)** — Zero extra dependencies; exposes four native tools:
   - `download_youtube_videos` — Download one or more URLs with the selected quality (`output_dir`, `quality`, `proxy`, `no_proxy`, `overwrite`, `cookies_browser`, `cookies_file`, `concurrency`). [Large batches](#large-batch-confirmation) require a second call with `confirmation_token` after user approval.
   - `inspect_youtube_urls` — Parse/normalize pasted URLs and expand playlists or channels without downloading.
   - `get_downloader_status` — Inspect `yt-dlp`/`ffmpeg`/Node.js readiness and redacted settings.
   - `test_proxy` — Verify HTTP/HTTPS/SOCKS proxy connectivity to YouTube.

Initialize `.venv` once before connecting an agent, and replace `C:\path\to\tubebatch` (or `/path/to/tubebatch`) with your clone path.

---

### Codex

#### Option 1: On-Demand CLI (Recommended for 24/7 automations)
Add this block to `~/.codex/AGENTS.md` or your project's `AGENTS.md`:

```markdown
## Downloading YouTube Videos (1080p MP4)

Whenever you need to download one or more YouTube videos (including age-restricted videos), run TubeBatch on demand rather than installing or invoking bare `yt-dlp`:

- Windows: `C:\path\to\tubebatch\tubebatch.cmd "<URL>" --out "<OUTPUT_DIR>" --quality 1080p --json --quiet`
- macOS/Linux: `/path/to/tubebatch/tubebatch.sh "<URL>" --out "<OUTPUT_DIR>" --quality 1080p --json --quiet`

Rules:
- Do not start `run.py` or `Launch TubeBatch.bat`; the CLI runs on demand and exits automatically when done.
- Optional flags: `--urls-file <path>`, `--proxy <url>`, `--no-proxy`, `--overwrite`.
- Parse `stdout` as JSON and read `results[].filepath`. Exit code `0` means success (`completed` or `skipped`).
- On exit code `3`, show `resolved_count` and ask for approval. Only then repeat with `--confirm-batch <confirmation_token>`.
```

*(Ensure your Codex automation profile permits outbound network access and read access to the `tubebatch` folder plus your Firefox profile or `cookies.txt` file if authentication is required.)*

#### Option 2: Native MCP Server (`~/.codex/config.toml`)
```toml
[mcp_servers.tubebatch]
command = "C:\\path\\to\\tubebatch\\.venv\\Scripts\\python.exe"
args = ["C:\\path\\to\\tubebatch\\mcp_server.py"]
```
*(macOS/Linux: use `/path/to/tubebatch/.venv/bin/python` and `/path/to/tubebatch/mcp_server.py`.)*

---

### Claude Code

#### Option 1: Native MCP Server (One-command setup)
```powershell
# Windows
claude mcp add tubebatch -- "C:\path\to\tubebatch\.venv\Scripts\python.exe" "C:\path\to\tubebatch\mcp_server.py"
```

```bash
# macOS / Linux
claude mcp add tubebatch -- "/path/to/tubebatch/.venv/bin/python" "/path/to/tubebatch/mcp_server.py"
```

Claude Code can then invoke `download_youtube_videos`, `inspect_youtube_urls`, `test_proxy`, and `get_downloader_status` directly.

#### Option 2: On-Demand CLI (`CLAUDE.md`)
Add to your project `CLAUDE.md` or `~/.claude/CLAUDE.md`:

```markdown
## YouTube Downloads
Download YouTube videos on demand in 1080p MP4 via:
`C:\path\to\tubebatch\tubebatch.cmd "<URL>" --out "<OUTPUT_DIR>" --quality 1080p --json --quiet`
(or `/path/to/tubebatch/tubebatch.sh` on macOS/Linux).
Parse `stdout` as JSON and read `results[].filepath`. Pass `--proxy "<URL>"` when routing through a proxy.
On exit code `3`, show `resolved_count` and ask for approval. Only then repeat with `--confirm-batch <confirmation_token>`.
```

---

### Antigravity

#### Option 1: Native MCP Server (`mcp_config.json`)
```json
{
  "mcpServers": {
    "tubebatch": {
      "command": "C:\\path\\to\\tubebatch\\.venv\\Scripts\\python.exe",
      "args": [
        "C:\\path\\to\\tubebatch\\mcp_server.py"
      ]
    }
  }
}
```
*(macOS/Linux: point `command` to `/path/to/tubebatch/.venv/bin/python` and `args` to `["/path/to/tubebatch/mcp_server.py"]`.)*

#### Option 2: On-Demand Antigravity Skill
Create `~/.gemini/antigravity/skills/tubebatch/SKILL.md` (or `<workspace>/.agent/skills/tubebatch/SKILL.md`):

```markdown
---
name: tubebatch
description: Download YouTube videos, Shorts, playlists, or channel videos on demand in 1080p MP4 with optional proxy and cookies.
---

When downloading YouTube videos, invoke the local TubeBatch CLI instead of launching the web UI or calling bare `yt-dlp`:

- Windows: `C:\path\to\tubebatch\tubebatch.cmd "<URL>" --out "<OUTPUT_DIR>" --quality 1080p --json --quiet`
- macOS/Linux: `/path/to/tubebatch/tubebatch.sh "<URL>" --out "<OUTPUT_DIR>" --quality 1080p --json --quiet`

Optional flags: `--urls-file <path>`, `--proxy <url>`, `--no-proxy`, `--quality <1080p|1080p_best|best|720p|audio>`, `--overwrite`.
Parse JSON from `stdout` and read `results[].filepath`. The CLI exits cleanly when finished.
On exit code `3`, show `resolved_count` and ask for approval. Only then repeat with `--confirm-batch <confirmation_token>`.
```

---

## Testing

```bash
# Windows
.venv\Scripts\python.exe -m unittest discover -s tests -v

# macOS / Linux
.venv/bin/python -m unittest discover -s tests -v
```

---

## Disclaimer & Terms of Use

- **Intended Use & Legal Compliance:** TubeBatch is provided for backing up your own videos/channel content, archiving authorized or Creative Commons/public-domain media, and other lawful personal uses. You are solely responsible for ensuring your use of this software complies with YouTube's Terms of Service, copyright laws, and all applicable local, national, and international regulations. Do not use this tool to infringe intellectual property rights or bypass access controls on content you do not have permission to download.
- **No Affiliation:** TubeBatch is an independent open-source project and is not affiliated with, endorsed by, or sponsored by YouTube, Google, OpenAI, Anthropic, or any third-party service mentioned in this repository.
- **Credentials & Proxies:** If you configure browser cookies, `cookies.txt`, or third-party proxies, you are solely responsible for keeping your credentials private and adhering to the terms of your account and proxy providers.
- **No Warranty & Limitation of Liability:** This software is provided **"AS IS"**, without warranty of any kind, express or implied. In no event shall the authors or contributors be liable for any claim, damages, account suspension, data loss, or other liability arising from the use or misuse of this software.

---

## License

MIT — see [LICENSE](LICENSE).
