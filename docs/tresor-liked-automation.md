# Tresor Liked Videos Automation

The Tresor automation should stay separate from the desktop release pipeline and be deployed only through Ansible.

The service should run the repo directly in a small Python virtual environment. It does not need the Windows GUI, installer, or update flow.

Recommended environment:

```env
ROOT=/srv/batchyt-liked/app
OUTDIR=/srv/media/music
ARCHIVE=/srv/batchyt-liked/state/archive.txt
LOG_DIR=/srv/batchyt-liked/logs
COOKIES_MODE=file
COOKIES_FILE=/srv/batchyt-liked/secrets/youtube-cookies.txt
PLAYLIST_URL=https://www.youtube.com/playlist?list=LL
PLAYLIST_DIR_NAME=UNTZ UNTZ
PLAYLIST_LIMIT=100
MEDIA_FORMAT=mp3
AUDIO_QUALITY=0
TAG_MODE=incremental
JS_RUNTIMES=auto
MAX_DURATION=14400
CONCURRENT_FRAGMENTS=3
```

Systemd shape:

```ini
[Unit]
Description=BatchYT liked videos ingest

[Service]
Type=oneshot
User=batchyt
Group=batchyt
EnvironmentFile=/etc/batchyt-liked.env
WorkingDirectory=/srv/batchyt-liked/app
ExecStart=/srv/batchyt-liked/venv/bin/python /srv/batchyt-liked/app/batch_yt_downloader.py
```

Timer shape:

```ini
[Unit]
Description=Run BatchYT liked videos ingest periodically

[Timer]
OnBootSec=5min
OnUnitInactiveSec=10min
RandomizedDelaySec=90s
Persistent=true

[Install]
WantedBy=timers.target
```

Ansible role responsibilities:

- create a locked-down `batchyt` service user
- check out or sync the application repo to `/srv/batchyt-liked/app`
- create `/srv/batchyt-liked/{state,logs,secrets}`
- create a Python venv and install runtime dependencies from `requirements-server.txt`
- deploy `/etc/batchyt-liked.env` from vaulted vars/templates
- require `/srv/batchyt-liked/secrets/youtube-cookies.txt` with mode `0600`
- install and enable `batchyt-liked.service` and `batchyt-liked.timer`

YouTube Liked Videos is private, so the automation will not work without a valid cookies file. Keep cookies out of git and out of normal logs. The first iteration can provision `youtube-cookies.txt` manually; cookie refresh can become its own small automation later.
