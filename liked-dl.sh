#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-}"
TARGET_SCRIPT="$SCRIPT_DIR/batch_yt_downloader.py"

if [[ "${1:-}" == "--tui" ]]; then
    TARGET_SCRIPT="$SCRIPT_DIR/batch_yt_tui.py"
    shift
fi

if [[ "${1:-}" == "--gui" ]]; then
    TARGET_SCRIPT="$SCRIPT_DIR/batch_yt_qt.py"
    shift
fi

if [[ -z "$PYTHON_BIN" ]]; then
    for candidate in python3 python; do
        if command -v "$candidate" >/dev/null 2>&1; then
            PYTHON_BIN="$candidate"
            break
        fi
    done
fi

if [[ -z "$PYTHON_BIN" ]]; then
    echo "Error: python3 or python is required to run this launcher" >&2
    exit 1
fi

exec "$PYTHON_BIN" "$TARGET_SCRIPT" "$@"
