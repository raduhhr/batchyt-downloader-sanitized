#!/usr/bin/env bash
set -euo pipefail

cd /app

TARGET_SCRIPT="/app/batch_yt_downloader.py"
IS_TUI="0"

if [[ "${1:-}" == "--idle" ]]; then
    echo "[entrypoint] Idle console mode. Open a terminal in this container and run python3 /app/batch_yt_tui.py"
    exec tail -f /dev/null
fi

if [[ "${1:-}" == "--tui" ]]; then
    TARGET_SCRIPT="/app/batch_yt_tui.py"
    IS_TUI="1"
    shift
fi

set +e
python3 "$TARGET_SCRIPT" "$@"
RC=$?
set -e

if [[ "$RC" -ne 0 ]]; then
    exit "$RC"
fi

if [[ "$IS_TUI" == "0" && "${KEEP_CONTAINER_ALIVE:-0}" == "1" ]]; then
    echo "[entrypoint] Run finished. KEEP_CONTAINER_ALIVE=1, idling for Docker Desktop visibility."
    exec tail -f /dev/null
fi

exit "$RC"
