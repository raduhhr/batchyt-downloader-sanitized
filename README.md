# BatchYT Downloader

BatchYT Downloader is a local media-ingest app around `yt-dlp`, `ffmpeg`, and a small amount of library hygiene. It has a PySide6 desktop GUI, a terminal UI, Docker/native runtimes, playlist dedupe, saved runtime profiles, Windows installer builds, and a self-hosted update channel that verifies SHA256 before launching an installer.

The public repo is intentionally sanitized. It includes the application code, build scripts, CI/CD shape, installer tooling, Docker runtime, and documentation. It does not include cookies, downloaded media, archives, logs, local config, release artifacts, or private runtime state.

![BatchYT GUI](docs/assets/batchyt-qt-gui-official.png)

## What It Does

- Normalizes YouTube, YouTube Music, Shorts, `youtu.be`, and SoundCloud URLs before download.
- Supports direct URLs, playlists, and a private Liked Videos workflow when the operator provides cookies outside git.
- Writes media into stable folders so Jellyfin/Finamp see clean album groupings.
- Uses a global archive file so the same video is not downloaded repeatedly across folders.
- Retags newly downloaded MP3 files so album tags match the parent folder.
- Offers GUI, TUI, native script, and Docker entrypoints over the same core downloader.
- Builds a Windows installer with bundled `yt-dlp`, `ffmpeg`, Node, icons, and update metadata.
- Publishes installer updates through a tag-driven GitHub Actions path and a restricted VPS promote script.

## Interfaces

### Desktop GUI

The GUI keeps the download process in a worker process so the window stays responsive while logs stream in. It saves runtime profiles, exposes cookie/runtime decisions, and can check a public update manifest on startup.

```powershell
py -3 -m pip install -r requirements-gui.txt
py -3 batch_yt_qt.py
```

### Terminal UI

The TUI is useful inside Docker Desktop, WSL, or a plain terminal. It shows the resolved runtime plan before execution, including cookie mode, media format, playlist limit, output folder, and tag mode.

![BatchYT TUI](docs/assets/batchyt-tui-docker.png)

```bash
python3 batch_yt_tui.py
./liked-dl.sh --tui
```

```powershell
.\liked-dl.ps1 --tui
```

### Docker Runtime

Docker ships Python, `ffmpeg`, Node 22, `yt-dlp`, and `yt-dlp-ejs`. It defaults to public/no-cookie mode unless a local `cookies.txt` is mounted or configured.

```bash
cp .env.example .env
docker compose up --build downloader
docker compose up --build console
docker compose exec console python3 /app/batch_yt_tui.py
```

Windows helper scripts are included for Docker Desktop and local Brave cookie export:

```powershell
.\docker-up.cmd
.\sync-brave-cookies.cmd
```

## Release And Update Path

Normal pushes run a lightweight compile check. Production builds happen from `v*` tags. The release workflow builds a Windows installer, writes `update.json`, uploads both files to VPS staging, promotes the installer first, promotes the manifest last, then verifies the public manifest hash.

![Release pipeline](docs/assets/batchyt-release-map.png)

The installed app checks the update manifest, downloads the installer only when a newer version is available, verifies SHA256, then launches the installer silently.

![Release artifacts](docs/assets/batchyt-release-artifacts-proof.png)

See [docs/ci-cd.md](docs/ci-cd.md) for workflow details and [ops/batchyt-promote-update.sh](ops/batchyt-promote-update.sh) for the restricted promote script.

## Tresor Liked Videos Automation

Part of the project also runs as a small Tresor-hosted automation for a private Liked Videos playlist. That path is deliberately separate from the desktop release pipeline: Ansible deploys the app, a locked-down service user, a Python venv, a systemd service/timer, and a cookies file stored outside git.

See [docs/tresor-liked-automation.md](docs/tresor-liked-automation.md).

## Configuration

Common environment settings:

- `PLAYLIST_URL`: URL to download.
- `PLAYLIST_DIR_NAME`: stable folder name; useful when playlist titles change.
- `PLAYLIST_LIMIT`: `0` for full scan, or a bounded value such as `100` for newest entries.
- `COOKIES_MODE`: `auto`, `browser`, `file`, or `none`.
- `COOKIES_FILE`: path to a Netscape-format cookies file when using file mode.
- `JS_RUNTIMES`: `auto`, `node`, `deno`, or explicit runtime paths.
- `MEDIA_FORMAT`: `mp3` or `mp4`.
- `AUDIO_QUALITY`: `0` through `9`; `0` is best.
- `TAG_MODE`: `incremental`, `full`, or `off`.

Host examples:

```bash
./liked-dl.sh "https://www.youtube.com/playlist?list=PL..."
./liked-dl.sh "https://soundcloud.com/artist/track" "SoundCloud"
python3 batch_yt_downloader.py --show-plan
```

Windows examples:

```powershell
.\liked-dl.ps1 "https://www.youtube.com/watch?v=..."
.\liked-dl.ps1 --gui
py -3 batch_yt_downloader.py --show-plan
```

## Public Repo Boundaries

Included:

- Python app source and wrappers.
- GUI/TUI/server requirements.
- Docker runtime and entrypoints.
- GitHub Actions sanity and release workflows.
- Build scripts, Inno Setup script, icons, and public proof screenshots.
- Sanitized docs for CI/CD and Tresor automation shape.

Excluded:

- `cookies.txt`, browser cookie exports, `.env`, and local config.
- `downloads/`, `logs/`, `state/`, and `archive.txt`.
- `dist/`, `batchyt-dist/`, `.generated/`, virtualenvs, and installer artifacts.
- Machine-specific PyInstaller `.spec` files.

## Local Build

Windows GUI build:

```powershell
.\tools\build-gui.ps1
.\tools\build-windows-installer.ps1
```

Linux GUI build:

```bash
bash tools/build-gui.sh
```

The build scripts are path-relative and create generated files under `.generated/` and `dist/`.
