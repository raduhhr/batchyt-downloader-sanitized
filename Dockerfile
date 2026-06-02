FROM node:22-bookworm-slim AS node_runtime

FROM python:3.12-slim-bookworm

ARG YT_DLP_VERSION=2026.03.17
ARG YT_DLP_EJS_VERSION=0.8.0
ARG MUTAGEN_VERSION=1.46.0

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bash \
        ca-certificates \
        ffmpeg \
    && pip install --no-cache-dir \
        "yt-dlp==${YT_DLP_VERSION}" \
        "yt-dlp-ejs==${YT_DLP_EJS_VERSION}" \
        "mutagen==${MUTAGEN_VERSION}" \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=node_runtime /usr/local/bin/node /usr/local/bin/node
COPY --from=node_runtime /usr/local/bin/npm /usr/local/bin/npm
COPY --from=node_runtime /usr/local/bin/npx /usr/local/bin/npx
COPY --from=node_runtime /usr/local/lib/node_modules /usr/local/lib/node_modules

COPY batch_yt_downloader.py /app/batch_yt_downloader.py
COPY batch_yt_tui.py /app/batch_yt_tui.py
COPY liked-dl.sh /app/liked-dl.sh
COPY tag_album_from_folder.py /app/tag_album_from_folder.py
COPY docker-entrypoint.sh /app/docker-entrypoint.sh

RUN chmod +x /app/batch_yt_downloader.py /app/batch_yt_tui.py /app/liked-dl.sh /app/docker-entrypoint.sh

ENTRYPOINT ["/app/docker-entrypoint.sh"]
