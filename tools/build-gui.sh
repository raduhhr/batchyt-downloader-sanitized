#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ROOT/.venv-gui"
PYTHON="$VENV/bin/python"
PYINSTALLER="$VENV/bin/pyinstaller"
MODE="${1:---onefile}"
GENERATED_BIN="$ROOT/.generated/gui-bin"
NODE_VERSION="22.22.0"
UPDATE_MANIFEST_URL="${BATCHYT_UPDATE_MANIFEST_URL:-}"
UPDATE_CONFIG="$GENERATED_BIN/update_config.json"

if [[ ! -x "$PYTHON" ]]; then
    python3 -m venv "$VENV"
fi

"$PYTHON" -m pip install --upgrade pip
"$PYTHON" -m pip install -r "$ROOT/requirements-gui.txt"
"$PYTHON" "$ROOT/tools/generate-assets.py"

mkdir -p "$GENERATED_BIN"
printf '{"manifest_url":"%s"}\n' "$UPDATE_MANIFEST_URL" > "$UPDATE_CONFIG"
IMAGEIO_FFMPEG="$("$PYTHON" -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')"
if [[ -n "$IMAGEIO_FFMPEG" && -f "$IMAGEIO_FFMPEG" ]]; then
    cp "$IMAGEIO_FFMPEG" "$GENERATED_BIN/ffmpeg"
    chmod +x "$GENERATED_BIN/ffmpeg"
fi

if [[ -x "$ROOT/tools/bin/node" ]]; then
    cp "$ROOT/tools/bin/node" "$GENERATED_BIN/node"
    chmod +x "$GENERATED_BIN/node"
elif [[ ! -x "$GENERATED_BIN/node" ]]; then
    NODE_TARBALL="$GENERATED_BIN/node-v$NODE_VERSION-linux-x64.tar.xz"
    CHECKSUM_FILE="$GENERATED_BIN/SHASUMS256.txt"
    NODE_URL="https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-linux-x64.tar.xz"
    CHECKSUM_URL="https://nodejs.org/dist/v$NODE_VERSION/SHASUMS256.txt"
    curl -L "$NODE_URL" -o "$NODE_TARBALL"
    curl -L "$CHECKSUM_URL" -o "$CHECKSUM_FILE"
    (cd "$GENERATED_BIN" && grep "  $(basename "$NODE_TARBALL")$" SHASUMS256.txt | sha256sum -c -)
    tar -xJf "$NODE_TARBALL" -C "$GENERATED_BIN"
    cp "$GENERATED_BIN/node-v$NODE_VERSION-linux-x64/bin/node" "$GENERATED_BIN/node"
    chmod +x "$GENERATED_BIN/node"
fi

ARGS=(
    --noconfirm
    --clean
    --windowed
    --name BatchYTDownloader
    --collect-all yt_dlp
    --icon "$ROOT/assets/app_icon.ico"
    --add-data "$ROOT/assets/app_icon.ico:assets"
    --add-data "$ROOT/assets/app_icon.png:assets"
    --add-data "$ROOT/VERSION:."
    --add-data "$UPDATE_CONFIG:."
)

if [[ "$MODE" != "--onedir" ]]; then
    ARGS+=(--onefile)
fi

YTDLP_EXE="$VENV/bin/yt-dlp"
if [[ -x "$YTDLP_EXE" ]]; then
    ARGS+=(--add-binary "$YTDLP_EXE:.")
fi

if [[ -x "$ROOT/tools/bin/ffmpeg" ]]; then
    ARGS+=(--add-binary "$ROOT/tools/bin/ffmpeg:.")
elif [[ -x "$GENERATED_BIN/ffmpeg" ]]; then
    ARGS+=(--add-binary "$GENERATED_BIN/ffmpeg:.")
fi

if [[ -x "$ROOT/tools/bin/ffprobe" ]]; then
    ARGS+=(--add-binary "$ROOT/tools/bin/ffprobe:.")
fi

if [[ -x "$GENERATED_BIN/node" ]]; then
    ARGS+=(--add-binary "$GENERATED_BIN/node:.")
fi

ARGS+=("$ROOT/batch_yt_qt.py")
"$PYINSTALLER" "${ARGS[@]}"

printf '\nBuild finished. Output is in:\n  %s\n\n' "$ROOT/dist"
printf 'ffmpeg is bundled automatically through imageio-ffmpeg unless tools/bin/ffmpeg exists.\n'
printf 'node is bundled automatically for yt-dlp JavaScript challenges unless tools/bin/node exists.\n'
printf 'Tip: put ffprobe in tools/bin before building if you also want ffprobe bundled.\n'
