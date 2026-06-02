#!/usr/bin/env python3
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import batch_yt_downloader as core

SCRIPT_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", SCRIPT_DIR))
DEFAULT_CONFIG_PATH = SCRIPT_DIR / ".batch-yt-downloader.json"
APP_ICON_PATH = BUNDLE_DIR / "assets" / "app_icon.ico"
APP_ICON_PNG_PATH = BUNDLE_DIR / "assets" / "app_icon.png"
VERSION_PATH = BUNDLE_DIR / "VERSION"
UPDATE_CONFIG_PATH = BUNDLE_DIR / "update_config.json"
DEFAULT_UPDATE_MANIFEST_URL = "https://updates.raduhhr.xyz/batchyt/update.json"

CHOICE_COOKIE_MODES = ("auto", "browser", "file", "none")
CHOICE_TAG_MODES = ("incremental", "full", "off")
CHOICE_JS_RUNTIMES = ("auto", "node", "deno", "node,deno")
BROWSER_CHOICES = (
    ("Auto detect browser", "auto"),
    ("Brave", "brave"),
    ("Google Chrome", "chrome"),
    ("Microsoft Edge", "edge"),
    ("Mozilla Firefox", "firefox"),
    ("Opera", "opera"),
)
BROWSER_PROCESS_NAMES = {
    "brave": ("brave.exe",),
    "chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "firefox": ("firefox.exe",),
    "opera": ("opera.exe",),
}
MP3_QUALITY_CHOICES = (
    ("Best ~245 kbps", "0"),
    ("High ~190 kbps", "2"),
    ("Balanced ~130 kbps", "5"),
    ("Small ~65 kbps", "9"),
)
MP4_QUALITY_CHOICES = (
    ("Best available", "0"),
    ("Best ~1080p", "2"),
    ("Good ~720p", "5"),
    ("Small ~480p", "9"),
)
FORMAT_CHOICES = (
    ("MP3 audio", "mp3"),
    ("MP4 video", "mp4"),
)
COOKIE_ACCESS_CHOICES = (
    ("Auto (YouTube login/public)", "auto"),
    ("Firefox browser login", "browser"),
    ("Use cookies.txt file", "file"),
    ("Public URLs only", "none"),
)
URL_PRESETS = (
    ("Other URL (choose access)", "custom"),
    ("Liked videos (private)", "liked"),
    ("Public URL (no login)", "public"),
)
PLAYLIST_SCAN_CHOICES = (
    ("All items", "0"),
    ("Last 100", "100"),
)


def read_text_file(path: Path, default: str = "") -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return default


def read_update_config() -> dict[str, Any]:
    if not UPDATE_CONFIG_PATH.is_file():
        return {}
    try:
        payload = json.loads(UPDATE_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


APP_VERSION = read_text_file(VERSION_PATH, "0.1.3")
UPDATE_CONFIG = read_update_config()
UPDATE_MANIFEST_URL = (
    os.environ.get("BATCHYT_UPDATE_MANIFEST_URL")
    or str(UPDATE_CONFIG.get("manifest_url") or "").strip()
    or DEFAULT_UPDATE_MANIFEST_URL
)
PREFERRED_WINDOW_SIZE = (1240, 900)
MINIMUM_WINDOW_SIZE = (960, 640)

DEFAULT_STATE = {
    "PLAYLIST_URL": "",
    "OUTDIR": str(SCRIPT_DIR / "downloads"),
    "PLAYLIST_DIR_NAME": "",
    "PLAYLIST_LIMIT": "0",
    "COOKIES_MODE": "none",
    "COOKIES_FILE": str(SCRIPT_DIR / "cookies.txt"),
    "BROWSER_NAME": "auto",
    "BROWSER_PROFILE": "auto",
    "JS_RUNTIMES": "auto",
    "MAX_DURATION": "14400",
    "CONCURRENT_FRAGMENTS": "3",
    "MEDIA_FORMAT": "mp3",
    "AUDIO_QUALITY": "0",
    "TAG_MODE": "incremental",
}


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    scope: str
    choices: tuple[str, ...] = ()


FIELDS = [
    FieldSpec("PLAYLIST_URL", "Playlist/video URL", "shared"),
    FieldSpec("OUTDIR", "Destination", "shared"),
    FieldSpec("PLAYLIST_DIR_NAME", "Target folder", "shared"),
    FieldSpec("PLAYLIST_LIMIT", "Playlist scan", "shared"),
    FieldSpec("COOKIES_MODE", "Cookies mode", "shared", CHOICE_COOKIE_MODES),
    FieldSpec("MEDIA_FORMAT", "Format", "shared"),
    FieldSpec("AUDIO_QUALITY", "Quality", "shared"),
    FieldSpec("COOKIES_FILE", "Cookies file", "profile"),
    FieldSpec("BROWSER_NAME", "Browser name", "profile"),
    FieldSpec("BROWSER_PROFILE", "Browser profile", "profile"),
    FieldSpec("JS_RUNTIMES", "JS runtimes", "shared", CHOICE_JS_RUNTIMES),
    FieldSpec("MAX_DURATION", "Max duration", "shared"),
    FieldSpec("CONCURRENT_FRAGMENTS", "Fragments", "shared"),
    FieldSpec("TAG_MODE", "Tag mode", "shared", CHOICE_TAG_MODES),
]

FIELD_BY_KEY = {field.key: field for field in FIELDS}
SHARED_KEYS = {field.key for field in FIELDS if field.scope == "shared"}
PROFILE_KEYS = {field.key for field in FIELDS if field.scope == "profile"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Qt GUI for batch_yt_downloader.py")
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help="Path to the shared GUI/TUI config file",
    )
    parser.add_argument(
        "--gui-worker",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--update-helper",
        help=argparse.SUPPRESS,
    )
    return parser.parse_args()


def load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise core.AppError(f"invalid config JSON: {path} ({exc})") from exc
    if not isinstance(payload, dict):
        raise core.AppError(f"config must be a JSON object: {path}")
    return payload


def config_schema_version(raw_config: dict[str, Any]) -> int:
    try:
        return int(raw_config.get("version", 1) or 1)
    except (TypeError, ValueError):
        return 1


def default_state_from_env() -> dict[str, str]:
    state = dict(DEFAULT_STATE)
    for key in DEFAULT_STATE:
        value = os.environ.get(key)
        if value not in (None, ""):
            state[key] = value
    return sanitize_state(state)


def sanitize_state(raw_state: dict[str, Any]) -> dict[str, str]:
    state: dict[str, str] = {}
    for key, default in DEFAULT_STATE.items():
        raw_value = raw_state.get(key, default)
        value = "" if raw_value is None else str(raw_value)

        if key == "PLAYLIST_URL":
            value = core.normalize_playlist_url(value)
        elif key == "OUTDIR":
            value = value.strip() or default
        elif key == "PLAYLIST_DIR_NAME":
            value = value.strip()
        elif key == "COOKIES_MODE":
            normalized = value.strip().lower()
            value = normalized if normalized in core.VALID_COOKIE_MODES else default
        elif key == "TAG_MODE":
            normalized = value.strip().lower()
            value = normalized if normalized in core.VALID_TAG_MODES else default
        elif key == "JS_RUNTIMES":
            value = value.strip() or default
        elif key == "BROWSER_NAME":
            normalized = value.strip().lower()
            if normalized == "mozilla":
                normalized = "firefox"
            allowed = set(core.SUPPORTED_BROWSER_NAMES)
            value = normalized if normalized in allowed else default
        elif key == "BROWSER_PROFILE":
            value = value.strip() or default
        elif key == "AUDIO_QUALITY":
            normalized = value.strip()
            value = normalized if normalized in core.VALID_AUDIO_QUALITIES else default
        elif key == "MEDIA_FORMAT":
            normalized = value.strip().lower()
            value = normalized if normalized in core.VALID_MEDIA_FORMATS else default
        elif key == "PLAYLIST_LIMIT":
            try:
                value = str(max(0, int(value.strip() or default)))
            except ValueError:
                value = default
        elif key in {"MAX_DURATION", "CONCURRENT_FRAGMENTS"}:
            value = value.strip() or default
        else:
            value = value.strip() or default

        state[key] = value
    return state


def load_state(config_path: Path, runtime_name: str) -> tuple[dict[str, str], dict[str, Any]]:
    seeded = default_state_from_env()
    raw_config = load_json(config_path)

    if "shared" in raw_config or "profiles" in raw_config:
        shared = raw_config.get("shared", {})
        profile_map = raw_config.get("profiles", {})
        profile = profile_map.get(runtime_name, {}) if isinstance(profile_map, dict) else {}
    else:
        shared = {key: raw_config[key] for key in SHARED_KEYS if key in raw_config}
        profile = {key: raw_config[key] for key in PROFILE_KEYS if key in raw_config}

    state = dict(seeded)
    for key in SHARED_KEYS:
        if key in shared:
            state[key] = shared[key]
    for key in PROFILE_KEYS:
        if key in profile:
            state[key] = profile[key]
    state = sanitize_state(state)
    if config_schema_version(raw_config) < 2:
        if state.get("BROWSER_NAME") == "brave" and state.get("BROWSER_PROFILE") == "Default":
            state["BROWSER_NAME"] = "auto"
            state["BROWSER_PROFILE"] = "auto"
    return state, raw_config


def save_state(
    config_path: Path,
    runtime_name: str,
    state: dict[str, str],
    raw_config: dict[str, Any],
) -> None:
    payload = raw_config if isinstance(raw_config, dict) else {}
    profiles = payload.get("profiles")
    if not isinstance(profiles, dict):
        profiles = {}

    payload = {
        "version": 2,
        "shared": {key: state[key] for key in sorted(SHARED_KEYS)},
        "profiles": profiles,
    }
    payload["profiles"][runtime_name] = {
        key: state[key] for key in sorted(PROFILE_KEYS)
    }

    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

def build_namespace(state: dict[str, str]) -> argparse.Namespace:
    return argparse.Namespace(
        playlist_url=state["PLAYLIST_URL"],
        playlist_dir_name=state["PLAYLIST_DIR_NAME"] or None,
        show_plan=False,
        root=str(SCRIPT_DIR),
        outdir=state["OUTDIR"],
        archive=None,
        log_dir=None,
        cookies_mode=state["COOKIES_MODE"],
        cookies_file=state["COOKIES_FILE"],
        browser_name=state["BROWSER_NAME"],
        browser_profile=state["BROWSER_PROFILE"],
        js_runtimes=state["JS_RUNTIMES"],
        max_duration=state["MAX_DURATION"],
        concurrent_fragments=state["CONCURRENT_FRAGMENTS"],
        playlist_limit=state["PLAYLIST_LIMIT"],
        tag_mode=state["TAG_MODE"],
        media_format=state["MEDIA_FORMAT"],
        audio_quality=state["AUDIO_QUALITY"],
        tagger=None,
    )


def resolve_plan(
    state: dict[str, str],
) -> tuple[core.RuntimeInfo, core.Settings | None, str | None]:
    runtime = core.detect_runtime()
    if not state["PLAYLIST_URL"].strip():
        return runtime, None, "Paste a YouTube or SoundCloud link to start."
    try:
        settings = core.resolve_settings(build_namespace(state), runtime)
        return runtime, settings, None
    except core.AppError as exc:
        return runtime, None, str(exc)


def build_subprocess_env(state: dict[str, str]) -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("ROOT", str(SCRIPT_DIR))
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    for key, value in state.items():
        env[key] = value
    return env


def browser_process_names(browser_name: str) -> tuple[str, ...]:
    return BROWSER_PROCESS_NAMES.get(browser_name, ())


def windows_process_running(process_names: tuple[str, ...]) -> bool:
    if os.name != "nt" or not process_names:
        return False
    try:
        result = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return False
    output = result.stdout.lower()
    return any(f'"{name.lower()}"' in output for name in process_names)


def close_browser_processes_for_cookies(browser_name: str) -> None:
    if os.name != "nt":
        return
    process_names = browser_process_names(browser_name)
    for process_name in process_names:
        subprocess.run(
            ["taskkill", "/IM", process_name, "/T"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        if not windows_process_running(process_names):
            return
        time.sleep(0.25)


def browser_cookie_error_is_fatal(output: str) -> bool:
    text = output.lower()
    return (
        "v20 app-bound" in text
        or "app-bound format" in text
        or "failed to decrypt with dpapi" in text
    )


def app_data_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "BatchYTDownloader"
    return Path.home() / ".batch-yt-downloader"


UPDATE_MARKER_PATH = app_data_dir() / "pending-update.json"
UPDATE_RESULT_PATH = app_data_dir() / "last-update-result.json"


def version_tuple(value: str) -> tuple[int, ...]:
    parts: list[int] = []
    for item in str(value).strip().lstrip("v").split("."):
        digits = "".join(char for char in item if char.isdigit())
        parts.append(int(digits or "0"))
    return tuple(parts or [0])


def is_newer_version(candidate: str, current: str) -> bool:
    left = list(version_tuple(candidate))
    right = list(version_tuple(current))
    width = max(len(left), len(right))
    left.extend([0] * (width - len(left)))
    right.extend([0] * (width - len(right)))
    return tuple(left) > tuple(right)


def cache_busted_url(url: str) -> str:
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    query.append(("t", str(time.time_ns())))
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
    )


def write_update_result(
    result_path: Path,
    *,
    version: str,
    status: str,
    exit_code: int,
    message: str,
    installer_path: Path,
    install_dir: Path,
    log_path: Path,
) -> None:
    payload = {
        "version": version,
        "status": status,
        "exit_code": exit_code,
        "message": message,
        "installer_path": str(installer_path),
        "install_dir": str(install_dir),
        "log_path": str(log_path),
        "completed_at": time.time(),
        "log_exists": log_path.exists(),
    }
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def wait_for_process_exit(pid: int, timeout_seconds: int = 60) -> None:
    if pid <= 0:
        return
    if os.name == "nt":
        import ctypes

        synchronize = 0x00100000
        wait_timeout = 0x00000102
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(synchronize, False, pid)
        if not handle:
            return
        try:
            kernel32.WaitForSingleObject(handle, timeout_seconds * 1000)
        finally:
            kernel32.CloseHandle(handle)
        return

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.25)


def run_update_helper(config_path: Path) -> int:
    payload = json.loads(config_path.read_text(encoding="utf-8-sig"))
    version = str(payload.get("version") or "update")
    installer_path = Path(str(payload["installer_path"]))
    install_dir = Path(str(payload["install_dir"]))
    app_exe = Path(str(payload["app_exe"]))
    log_path = Path(str(payload["log_path"]))
    result_path = Path(str(payload["result_path"]))
    parent_pid = int(payload.get("parent_pid") or 0)
    installer_args = [str(arg) for arg in payload.get("installer_args") or []]

    try:
        wait_for_process_exit(parent_pid)
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        completed = subprocess.run(
            [str(installer_path), *installer_args],
            cwd=str(installer_path.parent),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
            check=False,
        )
        exit_code = int(completed.returncode)
        if exit_code == 0:
            write_update_result(
                result_path,
                version=version,
                status="succeeded",
                exit_code=exit_code,
                message="",
                installer_path=installer_path,
                install_dir=install_dir,
                log_path=log_path,
            )
            if app_exe.is_file():
                subprocess.Popen(
                    [str(app_exe)],
                    cwd=str(install_dir),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                )
            return 0

        write_update_result(
            result_path,
            version=version,
            status="failed",
            exit_code=exit_code,
            message=f"Installer exited with code {exit_code}.",
            installer_path=installer_path,
            install_dir=install_dir,
            log_path=log_path,
        )
        return exit_code or 1
    except BaseException as exc:
        try:
            write_update_result(
                result_path,
                version=version,
                status="failed",
                exit_code=-1,
                message=str(exc),
                installer_path=installer_path,
                install_dir=install_dir,
                log_path=log_path,
            )
        except OSError:
            pass
        return 1


def maybe_export_browser_cookies_for_worker() -> None:
    if os.name != "nt":
        return

    mode = os.environ.get("COOKIES_MODE", "auto").strip().lower()
    if mode not in {"auto", "browser"}:
        return

    runtime = core.detect_runtime()
    browser_requested = os.environ.get("BROWSER_NAME", "auto")
    profile_requested = os.environ.get("BROWSER_PROFILE", "auto")
    normalized_requested = browser_requested.strip().lower() or "auto"
    if normalized_requested == "mozilla":
        normalized_requested = "firefox"
    if mode == "auto":
        firefox_profile = core.most_recent_browser_profile("firefox")
        candidates = [("firefox", firefox_profile)] if firefox_profile is not None else []
    else:
        if normalized_requested != "firefox":
            return
        browser_name = core.resolve_browser_name(browser_requested, runtime)
        browser_profile = core.resolve_browser_profile(browser_name, profile_requested)
        candidates = [(browser_name, (browser_profile, Path()))]

    if not candidates and mode == "auto":
        return

    exporter = bundled_tool_path("BraveCookieExporter.exe")
    if exporter is None:
        return

    if (
        os.environ.get("BATCHYT_CLOSE_BROWSER_FOR_COOKIES", "").strip() == "1"
        and candidates
    ):
        browser_to_close = candidates[0][0]
        print(
            "[batch-yt-downloader] Closing "
            f"{browser_to_close} before browser-login cookie refresh."
        )
        close_browser_processes_for_cookies(browser_to_close)

    cookie_dir = app_data_dir()
    cookie_dir.mkdir(parents=True, exist_ok=True)

    last_output = ""
    fatal_output = ""
    fallback_browser: tuple[str, str] | None = None
    for browser_name, profile_info in candidates:
        browser_profile = profile_info[0]
        if fallback_browser is None:
            fallback_browser = (browser_name, browser_profile)
        cookie_path = cookie_dir / f"{browser_name}-youtube-cookies.txt"
        command = [
            str(exporter),
            "--browser",
            browser_name,
            "--profile",
            browser_profile,
            "--output",
            str(cookie_path),
        ]
        print(
            "[batch-yt-downloader] Refreshing browser-login cookies "
            f"from {browser_name}:{browser_profile}."
        )
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        last_output = result.stdout.strip()
        if last_output:
            print(last_output)
            if browser_cookie_error_is_fatal(last_output):
                fatal_output = last_output
        if result.returncode == 0:
            os.environ["COOKIES_MODE"] = "file"
            os.environ["COOKIES_FILE"] = str(cookie_path)
            os.environ["BROWSER_NAME"] = browser_name
            os.environ["BROWSER_PROFILE"] = browser_profile
            print(f"[batch-yt-downloader] Browser login cookies refreshed: {cookie_path}")
            return

    if fatal_output:
        os.environ["COOKIES_MODE"] = "none"
        os.environ["BATCHYT_COOKIE_EXPORT_ERROR"] = fatal_output
        os.environ["BATCHYT_COOKIE_EXPORT_REQUIRED"] = "1" if mode == "browser" else "0"
        print(
            "[batch-yt-downloader] Browser cookie export hit browser-side encryption "
            "that yt-dlp cannot bypass from outside the browser."
        )
        print(
            "[batch-yt-downloader] Choose a cookies.txt export, use Firefox if it has "
            "the same login, or try another browser/profile."
        )
        return

    print(
        "[batch-yt-downloader] Browser cookie export failed; falling back to yt-dlp browser extraction."
    )
    if last_output:
        print(f"[batch-yt-downloader] Last browser-cookie error: {last_output}")
    print(
        "[batch-yt-downloader] Close the selected browser and retry, choose a cookies.txt file, "
        "or switch to another logged-in browser if this download needs private/login access."
    )
    if fallback_browser is not None:
        os.environ["COOKIES_MODE"] = "browser"
        os.environ["BROWSER_NAME"] = fallback_browser[0]
        os.environ["BROWSER_PROFILE"] = fallback_browser[1]
        print(
            "[batch-yt-downloader] yt-dlp will try "
            f"{fallback_browser[0]}:{fallback_browser[1]} directly."
        )


def run_worker() -> int:
    # Keep the packaged GUI and the source GUI using the same core entry point.
    prime_packaged_path()
    maybe_export_browser_cookies_for_worker()
    if getattr(sys, "frozen", False):
        os.environ["YTDLP_COMMAND_JSON"] = json.dumps(
            [sys.executable, "--yt-dlp-worker"]
        )
        os.environ["TAGGER_COMMAND_JSON"] = json.dumps(
            [sys.executable, "--tagger-worker"]
        )
    sys.argv = [str(SCRIPT_DIR / "batch_yt_downloader.py")]
    return core.main()


def run_ytdlp_worker() -> int:
    index = sys.argv.index("--yt-dlp-worker")
    sys.argv = ["yt-dlp", *sys.argv[index + 1 :]]
    try:
        from yt_dlp import main as yt_dlp_main

        yt_dlp_main()
        return 0
    except SystemExit as exc:
        return int(exc.code or 0)
    except (BrokenPipeError, OSError) as exc:
        if getattr(exc, "errno", None) in {errno.EPIPE, errno.EINVAL}:
            return 130
        print(f"yt-dlp worker error: {exc}", file=sys.stderr)
        return 1
    except BaseException:
        traceback.print_exc()
        return 1


def run_tagger_worker() -> int:
    import tag_album_from_folder

    try:
        tag_album_from_folder.main()
        return 0
    except SystemExit as exc:
        return int(exc.code or 0)
    except BaseException:
        traceback.print_exc()
        return 1


def prime_packaged_path() -> None:
    bundle_root = getattr(sys, "_MEIPASS", None)
    if not bundle_root:
        return
    os.environ["PATH"] = str(bundle_root) + os.pathsep + os.environ.get("PATH", "")


def set_windows_app_id() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "BatchYTDownloader.App"
        )
    except Exception:
        pass


def bundled_tool_path(name: str) -> Path | None:
    bundle_root = getattr(sys, "_MEIPASS", None)
    candidates: list[Path] = []
    if bundle_root:
        candidates.append(Path(bundle_root) / name)
    candidates.extend(
        [
            SCRIPT_DIR / name,
            SCRIPT_DIR / ".generated" / "gui-bin" / name,
            Path(__file__).resolve().parent / ".generated" / "gui-bin" / name,
        ]
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def run_gui(config_path: Path) -> int:
    try:
        from PySide6.QtCore import QProcess, QTimer, Qt, QUrl
        from PySide6.QtGui import QDesktopServices, QFont, QIcon, QTextCursor
        from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
        from PySide6.QtWidgets import (
            QApplication,
            QBoxLayout,
            QComboBox,
            QDialog,
            QDialogButtonBox,
            QFileDialog,
            QFormLayout,
            QFrame,
            QGridLayout,
            QGroupBox,
            QHBoxLayout,
            QLayout,
            QLabel,
            QLineEdit,
            QMainWindow,
            QMessageBox,
            QPlainTextEdit,
            QPushButton,
            QScrollArea,
            QSizePolicy,
            QSpinBox,
            QTabWidget,
            QTextBrowser,
            QVBoxLayout,
            QWidget,
        )
    except ModuleNotFoundError:
        print(
            "PySide6 is required for the Qt GUI. Install it with:\n"
            "  py -3 -m pip install -r requirements-gui.txt\n"
            "or on Linux:\n"
            "  python3 -m pip install -r requirements-gui.txt",
            file=sys.stderr,
        )
        return 1

    def app_icon() -> QIcon:
        icon = QIcon()
        if APP_ICON_PNG_PATH.is_file():
            icon.addFile(str(APP_ICON_PNG_PATH))
        if APP_ICON_PATH.is_file():
            icon.addFile(str(APP_ICON_PATH))
        return icon

    class NoWheelComboBox(QComboBox):
        def wheelEvent(self, event: Any) -> None:
            event.ignore()

    class NoWheelSpinBox(QSpinBox):
        def wheelEvent(self, event: Any) -> None:
            event.ignore()

    class DownloaderWindow(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.runtime_name = core.detect_runtime().name
            self.config_path = config_path
            self.state, self.raw_config = load_state(config_path, self.runtime_name)
            self.process: QProcess | None = None
            self.stopping = False
            self.widgets: dict[str, Any] = {}
            self.network = QNetworkAccessManager(self)
            self.update_info: dict[str, Any] | None = None
            self.update_download_path: Path | None = None
            self.update_download_reply: Any | None = None
            self.prompted_update_version: str | None = None

            self.setWindowTitle(f"Batch YouTube Downloader {APP_VERSION}")
            self.setWindowIcon(app_icon())
            self.setMinimumSize(*MINIMUM_WINDOW_SIZE)
            self._build_ui()
            self._apply_state_to_widgets()
            self._connect_change_signals()
            self.refresh_plan()
            QTimer.singleShot(250, self.show_last_update_result)
            QTimer.singleShot(750, self.check_for_updates)

        def _build_ui(self) -> None:
            root = QScrollArea()
            root.setWidgetResizable(True)
            root.setFrameShape(QFrame.Shape.NoFrame)
            root.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            page = QWidget()
            page.setMinimumWidth(0)
            outer = QVBoxLayout(page)
            outer.setContentsMargins(26, 22, 26, 20)
            outer.setSpacing(16)
            self.root_scroll = root
            self.page = page
            self.outer = outer

            header = QHBoxLayout()
            header.setSpacing(12)
            self.header_layout = header
            title = QLabel("Batch YouTube Downloader")
            title.setObjectName("Title")
            self.title_label = title
            self.help_button = QPushButton("?")
            self.help_button.setObjectName("HelpButton")
            self.help_button.setToolTip("Help")
            self.help_button.setFixedSize(38, 38)
            self.help_button.clicked.connect(self.show_help)
            header.addWidget(title, stretch=1)
            header.addWidget(self.help_button)
            subtitle = QLabel(
                "Paste a YouTube or SoundCloud link, choose access, then start the run."
            )
            subtitle.setObjectName("Subtitle")
            subtitle.setWordWrap(True)
            self.subtitle_label = subtitle
            outer.addLayout(header)
            outer.addWidget(subtitle)

            self.primary_layout = QBoxLayout(QBoxLayout.LeftToRight)
            self.primary_layout.setSpacing(20)
            outer.addLayout(self.primary_layout, stretch=1)

            settings_box = QGroupBox("Quick Start")
            self.settings_box = settings_box
            settings_layout = QFormLayout(settings_box)
            settings_layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            settings_layout.setLabelAlignment(Qt.AlignRight)
            settings_layout.setVerticalSpacing(14)
            settings_layout.setHorizontalSpacing(10)
            self.settings_layout = settings_layout

            self.url_preset = NoWheelComboBox()
            self.url_preset.setMinimumHeight(38)
            self.url_preset.setToolTip(
                "Liked videos fills the private list=LL URL and uses Auto access. "
                "Public URL forces no login/cookies. Other URL leaves the access choice below alone. "
                "SoundCloud direct links are public/no-login in Auto."
            )
            for label, value in URL_PRESETS:
                self.url_preset.addItem(label, value)
            settings_layout.addRow("Source", self.url_preset)

            self.widgets["PLAYLIST_URL"] = QLineEdit()
            self.widgets["PLAYLIST_URL"].setMinimumHeight(38)
            self.widgets["PLAYLIST_URL"].setPlaceholderText(
                "Paste a YouTube video/playlist or SoundCloud track/playlist URL."
            )
            settings_layout.addRow("Media link", self.widgets["PLAYLIST_URL"])

            destination_row = QHBoxLayout()
            destination_row.setSpacing(8)
            self.widgets["OUTDIR"] = QLineEdit()
            self.widgets["OUTDIR"].setMinimumHeight(38)
            self.widgets["OUTDIR"].setPlaceholderText("Where downloaded music is saved")
            browse_outdir = QPushButton("Browse")
            browse_outdir.setMinimumWidth(92)
            browse_outdir.clicked.connect(self.browse_output_dir)
            self.browse_outdir_button = browse_outdir
            destination_row.addWidget(self.widgets["OUTDIR"], stretch=1)
            destination_row.addWidget(browse_outdir)
            settings_layout.addRow("Destination", destination_row)

            self.widgets["PLAYLIST_DIR_NAME"] = QLineEdit()
            self.widgets["PLAYLIST_DIR_NAME"].setMinimumHeight(38)
            self.widgets["PLAYLIST_DIR_NAME"].setPlaceholderText(
                "Optional. Blank = playlist title or source default"
            )
            settings_layout.addRow("Folder name", self.widgets["PLAYLIST_DIR_NAME"])

            self.widgets["PLAYLIST_LIMIT"] = NoWheelComboBox()
            self.widgets["PLAYLIST_LIMIT"].setMinimumHeight(38)
            for label, value in PLAYLIST_SCAN_CHOICES:
                self.widgets["PLAYLIST_LIMIT"].addItem(label, value)
            settings_layout.addRow("Scan", self.widgets["PLAYLIST_LIMIT"])

            self.widgets["COOKIES_MODE"] = NoWheelComboBox()
            self.widgets["COOKIES_MODE"].setMinimumHeight(38)
            for label, value in COOKIE_ACCESS_CHOICES:
                self.widgets["COOKIES_MODE"].addItem(label, value)
            settings_layout.addRow("Access", self.widgets["COOKIES_MODE"])

            self.widgets["MEDIA_FORMAT"] = NoWheelComboBox()
            self.widgets["MEDIA_FORMAT"].setMinimumHeight(38)
            for label, value in FORMAT_CHOICES:
                self.widgets["MEDIA_FORMAT"].addItem(label, value)
            settings_layout.addRow("Format", self.widgets["MEDIA_FORMAT"])

            self.widgets["AUDIO_QUALITY"] = NoWheelComboBox()
            self.widgets["AUDIO_QUALITY"].setMinimumHeight(38)
            self.refresh_quality_choices(
                DEFAULT_STATE["MEDIA_FORMAT"], DEFAULT_STATE["AUDIO_QUALITY"]
            )
            settings_layout.addRow("Quality", self.widgets["AUDIO_QUALITY"])

            self.cookie_hint = QLabel("")
            self.cookie_hint.setObjectName("Hint")
            self.cookie_hint.setWordWrap(True)
            settings_layout.addRow("", self.cookie_hint)

            self.advanced_button = QPushButton("Show Advanced Settings")
            self.advanced_button.setCheckable(True)
            self.advanced_button.clicked.connect(self.toggle_advanced)
            settings_layout.addRow("", self.advanced_button)

            self.advanced_panel = QWidget()
            self.advanced_panel.setObjectName("AdvancedPanel")
            advanced_layout = QFormLayout(self.advanced_panel)
            advanced_layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            advanced_layout.setLabelAlignment(Qt.AlignRight)
            advanced_layout.setContentsMargins(0, 12, 0, 0)
            advanced_layout.setHorizontalSpacing(12)
            advanced_layout.setVerticalSpacing(12)
            self.advanced_layout = advanced_layout

            self.widgets["BROWSER_NAME"] = NoWheelComboBox()
            self.widgets["BROWSER_NAME"].setMinimumHeight(38)
            for label, value in BROWSER_CHOICES:
                self.widgets["BROWSER_NAME"].addItem(label, value)
            self.widgets["BROWSER_NAME"].setToolTip(
                "Browser login on Windows uses Firefox. Chromium browsers should use cookies.txt or public URL mode."
            )
            advanced_layout.addRow("Browser", self.widgets["BROWSER_NAME"])

            cookies_row = QHBoxLayout()
            cookies_row.setSpacing(8)
            self.widgets["COOKIES_FILE"] = QLineEdit()
            self.widgets["COOKIES_FILE"].setMinimumHeight(38)
            browse_cookies = QPushButton("Browse")
            browse_cookies.setMinimumWidth(92)
            browse_cookies.clicked.connect(self.browse_cookies_file)
            self.browse_cookies_button = browse_cookies
            cookies_row.addWidget(self.widgets["COOKIES_FILE"], stretch=1)
            cookies_row.addWidget(browse_cookies)
            advanced_layout.addRow("cookies.txt file", cookies_row)

            self.widgets["BROWSER_PROFILE"] = QLineEdit()
            self.widgets["BROWSER_PROFILE"].setMinimumHeight(38)
            advanced_layout.addRow("Browser profile", self.widgets["BROWSER_PROFILE"])

            self.widgets["JS_RUNTIMES"] = self._combo(CHOICE_JS_RUNTIMES)
            advanced_layout.addRow("JS runtimes", self.widgets["JS_RUNTIMES"])

            self.widgets["MAX_DURATION"] = self._spinbox(1, 999999)
            advanced_layout.addRow("Max duration", self.widgets["MAX_DURATION"])

            self.widgets["CONCURRENT_FRAGMENTS"] = self._spinbox(1, 32)
            advanced_layout.addRow("Fragments", self.widgets["CONCURRENT_FRAGMENTS"])

            self.widgets["TAG_MODE"] = self._combo(CHOICE_TAG_MODES)
            advanced_layout.addRow("Tag mode", self.widgets["TAG_MODE"])

            self.advanced_panel.setVisible(False)
            settings_layout.addRow(self.advanced_panel)

            self.primary_layout.addWidget(settings_box, 5)

            plan_box = QGroupBox("Ready Check")
            self.plan_box = plan_box
            plan_layout = QVBoxLayout(plan_box)
            plan_layout.setSpacing(10)
            self.plan_layout = plan_layout
            self.destination_card = QLabel("")
            self.destination_card.setObjectName("Card")
            self.destination_card.setWordWrap(True)
            self.destination_card.setMinimumHeight(74)
            self.auth_card = QLabel("")
            self.auth_card.setObjectName("Card")
            self.auth_card.setWordWrap(True)
            self.auth_card.setMinimumHeight(62)
            self.status_card = QLabel("")
            self.status_card.setObjectName("Card")
            self.status_card.setWordWrap(True)
            self.status_card.setMinimumHeight(62)
            plan_layout.addWidget(self.destination_card)
            plan_layout.addWidget(self.auth_card)
            plan_layout.addWidget(self.status_card)

            self.plan_text = QPlainTextEdit()
            self.plan_text.setReadOnly(True)
            self.plan_text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.plan_text.setMinimumHeight(190)
            self.plan_text.setObjectName("PlanText")
            plan_layout.addWidget(self.plan_text)

            plan_buttons = QBoxLayout(QBoxLayout.LeftToRight)
            plan_buttons.setSpacing(12)
            self.plan_buttons_layout = plan_buttons
            self.open_downloads_button = QPushButton("Open Downloads")
            self.open_logs_button = QPushButton("Open Logs")
            self.diagnostics_button = QPushButton("Diagnostics")
            self.clean_archive_button = QPushButton("Clean Archive")
            self.open_downloads_button.setMinimumHeight(42)
            self.open_logs_button.setMinimumHeight(42)
            self.diagnostics_button.setMinimumHeight(42)
            self.clean_archive_button.setMinimumHeight(42)
            self.open_downloads_button.clicked.connect(self.open_downloads)
            self.open_logs_button.clicked.connect(self.open_logs)
            self.diagnostics_button.clicked.connect(self.show_diagnostics)
            self.clean_archive_button.clicked.connect(self.clean_archive)
            plan_buttons.addWidget(self.open_downloads_button)
            plan_buttons.addWidget(self.open_logs_button)
            plan_buttons.addWidget(self.diagnostics_button)
            plan_buttons.addWidget(self.clean_archive_button)
            plan_layout.addLayout(plan_buttons)

            self.primary_layout.addWidget(plan_box, 3)

            log_box = QGroupBox("Run Log")
            self.log_box = log_box
            log_layout = QVBoxLayout(log_box)
            self.log_layout = log_layout
            self.log_text = QPlainTextEdit()
            self.log_text.setReadOnly(True)
            self.log_text.setFont(QFont("Cascadia Mono", 10))
            self.log_text.setMinimumHeight(120)
            log_layout.addWidget(self.log_text)
            outer.addWidget(log_box)

            divider = QFrame()
            divider.setFrameShape(QFrame.HLine)
            divider.setObjectName("Divider")
            self.divider = divider
            outer.addWidget(divider)

            actions = QHBoxLayout()
            actions.setSpacing(12)
            self.actions_layout = actions
            self.status_label = QLabel("Ready.")
            self.status_label.setObjectName("Status")
            self.update_check_button = QPushButton("Check Updates")
            self.update_button = QPushButton("Update")
            self.update_button.setObjectName("UpdateButton")
            self.update_button.setVisible(False)
            self.save_button = QPushButton("Save")
            self.reset_button = QPushButton("Defaults")
            self.start_button = QPushButton("Start Download")
            self.stop_button = QPushButton("Stop")
            self.start_button.setObjectName("StartButton")
            self.stop_button.setEnabled(False)
            for button in (
                self.update_check_button,
                self.update_button,
                self.reset_button,
                self.save_button,
                self.stop_button,
                self.start_button,
            ):
                button.setMinimumHeight(42)

            self.update_check_button.clicked.connect(self.check_for_updates)
            self.update_button.clicked.connect(self.download_update)
            self.save_button.clicked.connect(self.save_config)
            self.reset_button.clicked.connect(self.reset_defaults)
            self.start_button.clicked.connect(self.start_download)
            self.stop_button.clicked.connect(self.stop_download)

            actions.addWidget(self.update_check_button)
            actions.addWidget(self.status_label, stretch=1)
            actions.addWidget(self.update_button)
            actions.addWidget(self.reset_button)
            actions.addWidget(self.save_button)
            actions.addWidget(self.stop_button)
            actions.addWidget(self.start_button)
            outer.addLayout(actions)

            root.setWidget(page)
            self.setCentralWidget(root)
            self.setStyleSheet(
                """
                QWidget {
                    background: #020305;
                    color: #f7fbff;
                    font-family: Cascadia Mono, JetBrains Mono, Consolas, monospace;
                    font-size: 10.5pt;
                }
                QGroupBox {
                    border: 1px solid #8f5cff;
                    border-radius: 6px;
                    margin-top: 14px;
                    padding: 14px;
                    background: #05070b;
                    font-weight: 700;
                }
                QGroupBox::title {
                    subcontrol-origin: margin;
                    left: 14px;
                    padding: 0 10px;
                    color: #58e6ff;
                    background: #020305;
                    letter-spacing: 1px;
                }
                QWidget#AdvancedPanel {
                    background: transparent;
                }
                QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
                    border: 1px solid #312646;
                    border-radius: 5px;
                    padding: 7px 9px;
                    background: #03050a;
                    color: #f7fbff;
                    selection-background-color: #7c5cff;
                    selection-color: #ffffff;
                }
                QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {
                    border: 1px solid #58e6ff;
                }
                QPlainTextEdit {
                    padding: 10px;
                }
                QPlainTextEdit#PlanText {
                    color: #d7c8ff;
                }
                QPushButton {
                    border: 1px solid #8f5cff;
                    border-radius: 5px;
                    padding: 10px 16px;
                    background: #05070b;
                    color: #f7fbff;
                    font-weight: 700;
                }
                QPushButton:hover {
                    background: #08101a;
                    border: 1px solid #58e6ff;
                }
                QPushButton:checked {
                    background: #07101a;
                    color: #58e6ff;
                }
                QPushButton:disabled {
                    background: #05060a;
                    border: 1px solid #1b2632;
                    color: #66717f;
                }
                QPushButton#StartButton {
                    background: #6857d8;
                    border: 1px solid #a79bff;
                    color: #ffffff;
                }
                QPushButton#StartButton:hover {
                    background: #7767ed;
                    border: 1px solid #58e6ff;
                }
                QPushButton#UpdateButton {
                    background: #0c5f5c;
                    border: 1px solid #58e6ff;
                    color: #ffffff;
                }
                QPushButton#UpdateButton:hover {
                    background: #0f7672;
                }
                QPushButton#HelpButton {
                    border-radius: 19px;
                    padding: 0;
                    font-size: 14pt;
                    color: #58e6ff;
                }
                QLabel#Title {
                    font-size: 24pt;
                    font-weight: 800;
                    color: #ffffff;
                }
                QLabel#Subtitle, QLabel#Status {
                    color: #bdefff;
                }
                QLabel#Hint {
                    color: #91a8b7;
                    padding: 4px 0;
                }
                QLabel#Card {
                    border: 1px solid #312646;
                    border-radius: 6px;
                    padding: 13px;
                    background: #03050a;
                    color: #f7fbff;
                }
                QFrame#Divider {
                    color: #271d38;
                }
                QComboBox::drop-down, QSpinBox::up-button, QSpinBox::down-button {
                    border: 0;
                    background: #05070b;
                }
                QComboBox QAbstractItemView {
                    background: #03050a;
                    color: #f7fbff;
                    border: 1px solid #8f5cff;
                    selection-background-color: #7c5cff;
                }
                """
            )
            self._apply_responsive_layout()

        def _apply_responsive_layout(self) -> None:
            width = max(1, self.width())
            height = max(1, self.height())
            narrow = width < 1040
            compact = height < 900
            short = height < 740

            self.primary_layout.setDirection(
                QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight
            )
            self.primary_layout.setSpacing(12 if compact else 16)
            self.primary_layout.setStretch(0, 5)
            self.primary_layout.setStretch(1, 3)

            self.outer.setContentsMargins(
                16 if compact else 22,
                14 if compact else 18,
                16 if compact else 22,
                12 if compact else 16,
            )
            self.outer.setSpacing(10 if compact else 14)

            row_policy = QFormLayout.DontWrapRows
            label_alignment = Qt.AlignRight
            self.settings_layout.setRowWrapPolicy(row_policy)
            self.settings_layout.setLabelAlignment(label_alignment)
            self.settings_layout.setVerticalSpacing(7 if short else 9 if compact else 12)
            self.settings_layout.setHorizontalSpacing(8)

            self.advanced_layout.setRowWrapPolicy(row_policy)
            self.advanced_layout.setLabelAlignment(label_alignment)
            self.advanced_layout.setVerticalSpacing(7 if short else 9 if compact else 10)
            self.advanced_layout.setHorizontalSpacing(8)

            self.settings_box.setMinimumWidth(0)
            self.plan_box.setMinimumWidth(0)
            self.browse_outdir_button.setMinimumWidth(76 if narrow else 92)
            self.browse_cookies_button.setMinimumWidth(76 if narrow else 92)

            card_height = 54 if compact else 68
            self.destination_card.setMinimumHeight(card_height + 10)
            self.auth_card.setMinimumHeight(card_height)
            self.status_card.setMinimumHeight(card_height)

            plan_height = 110 if short else 128 if compact else 150
            log_height = 68 if short else 96 if compact else 112
            self.plan_text.setFixedHeight(plan_height)
            self.log_text.setFixedHeight(log_height)

            button_height = 38 if compact else 42
            for button in (
                self.update_button,
                self.update_check_button,
                self.open_downloads_button,
                self.open_logs_button,
                self.diagnostics_button,
                self.clean_archive_button,
                self.reset_button,
                self.save_button,
                self.stop_button,
                self.start_button,
            ):
                button.setMinimumHeight(button_height)
            self.help_button.setFixedSize(34 if compact else 38, 34 if compact else 38)

            self.plan_buttons_layout.setDirection(QBoxLayout.LeftToRight)
            self.plan_buttons_layout.setSpacing(8 if compact else 10)
            self.actions_layout.setSpacing(8 if compact else 10)

        def resizeEvent(self, event: Any) -> None:
            super().resizeEvent(event)
            self._apply_responsive_layout()

        def _combo(self, choices: tuple[str, ...]) -> QComboBox:
            combo = NoWheelComboBox()
            combo.addItems(choices)
            combo.setMinimumHeight(38)
            return combo

        def _spinbox(self, minimum: int, maximum: int) -> QSpinBox:
            spinbox = NoWheelSpinBox()
            spinbox.setRange(minimum, maximum)
            spinbox.setMinimumHeight(38)
            return spinbox

        def toggle_advanced(self) -> None:
            visible = self.advanced_button.isChecked()
            self.advanced_panel.setVisible(visible)
            self.advanced_button.setText(
                "Hide Advanced Settings" if visible else "Show Advanced Settings"
            )

        def _connect_change_signals(self) -> None:
            self.url_preset.currentIndexChanged.connect(self.on_url_preset_changed)
            for key, widget in self.widgets.items():
                if isinstance(widget, QLineEdit):
                    widget.textChanged.connect(self.on_form_changed)
                elif isinstance(widget, QComboBox):
                    if key == "MEDIA_FORMAT":
                        widget.currentIndexChanged.connect(self.on_media_format_changed)
                    else:
                        widget.currentTextChanged.connect(self.on_form_changed)
                elif isinstance(widget, QSpinBox):
                    widget.valueChanged.connect(self.on_form_changed)

        def _apply_state_to_widgets(self) -> None:
            for key, value in self.state.items():
                if key == "AUDIO_QUALITY":
                    continue
                widget = self.widgets[key]
                if isinstance(widget, QLineEdit):
                    widget.setText(value)
                elif isinstance(widget, QComboBox):
                    index = (
                        widget.findData(value)
                        if key
                        in {
                            "COOKIES_MODE",
                            "AUDIO_QUALITY",
                            "MEDIA_FORMAT",
                            "BROWSER_NAME",
                            "PLAYLIST_LIMIT",
                        }
                        else widget.findText(value)
                    )
                    widget.setCurrentIndex(max(0, index))
                    if key == "MEDIA_FORMAT":
                        self.refresh_quality_choices(
                            value, self.state.get("AUDIO_QUALITY", "0")
                        )
                elif isinstance(widget, QSpinBox):
                    try:
                        widget.setValue(int(value))
                    except ValueError:
                        widget.setValue(int(DEFAULT_STATE[key]))
            quality_widget = self.widgets["AUDIO_QUALITY"]
            quality_index = quality_widget.findData(self.state.get("AUDIO_QUALITY", "0"))
            quality_widget.setCurrentIndex(max(0, quality_index))
            self.update_url_preset()
            self.update_access_controls()

        def quality_choices(self, media_format: str) -> tuple[tuple[str, str], ...]:
            return MP4_QUALITY_CHOICES if media_format == "mp4" else MP3_QUALITY_CHOICES

        def refresh_quality_choices(
            self, media_format: str, selected: str | None = None
        ) -> None:
            combo = self.widgets["AUDIO_QUALITY"]
            current = selected or str(combo.currentData() or DEFAULT_STATE["AUDIO_QUALITY"])
            combo.blockSignals(True)
            combo.clear()
            for label, value in self.quality_choices(media_format):
                combo.addItem(label, value)
            index = combo.findData(current)
            combo.setCurrentIndex(max(0, index))
            combo.blockSignals(False)

        def on_media_format_changed(self, *_args: Any) -> None:
            media_format = str(self.widgets["MEDIA_FORMAT"].currentData() or "mp3")
            self.refresh_quality_choices(
                media_format, self.state.get("AUDIO_QUALITY", "0")
            )
            self.on_form_changed()

        def update_url_preset(self) -> None:
            playlist_url = self.widgets["PLAYLIST_URL"].text().strip()
            access_mode = str(self.widgets["COOKIES_MODE"].currentData() or "auto")
            if core.is_liked_videos_url(playlist_url):
                preset = "liked"
            elif access_mode == "none" or (
                access_mode == "auto" and core.is_soundcloud_url(playlist_url)
            ):
                preset = "public"
            else:
                preset = "custom"
            index = self.url_preset.findData(preset)
            if index >= 0 and self.url_preset.currentData() != preset:
                self.url_preset.blockSignals(True)
                self.url_preset.setCurrentIndex(index)
                self.url_preset.blockSignals(False)

        def on_url_preset_changed(self, *_args: Any) -> None:
            preset = str(self.url_preset.currentData() or "custom")
            if preset == "liked":
                self.widgets["PLAYLIST_URL"].setText(core.DEFAULT_PLAYLIST_URL)
                access_index = self.widgets["COOKIES_MODE"].findData("auto")
                if access_index >= 0:
                    self.widgets["COOKIES_MODE"].setCurrentIndex(access_index)
            elif preset == "public":
                if core.is_liked_videos_url(self.widgets["PLAYLIST_URL"].text()):
                    self.widgets["PLAYLIST_URL"].clear()
                access_index = self.widgets["COOKIES_MODE"].findData("none")
                if access_index >= 0:
                    self.widgets["COOKIES_MODE"].setCurrentIndex(access_index)
            self.on_form_changed()

        def update_access_controls(self) -> None:
            mode = str(self.widgets["COOKIES_MODE"].currentData() or "auto")
            browser_combo = self.widgets["BROWSER_NAME"]
            if mode == "browser" or (
                mode == "auto" and core.most_recent_browser_profile("firefox") is not None
            ):
                firefox_index = browser_combo.findData("firefox")
                if firefox_index >= 0 and browser_combo.currentData() != "firefox":
                    browser_combo.blockSignals(True)
                    browser_combo.setCurrentIndex(firefox_index)
                    browser_combo.blockSignals(False)
            browser_combo.setEnabled(False)
            browser_combo.setToolTip(
                "Firefox is used for browser login. Use cookies.txt or public URL mode for Brave, Chrome, Edge, and Opera."
            )
            cookies_enabled = mode in {"auto", "file"}
            self.widgets["COOKIES_FILE"].setEnabled(cookies_enabled)
            self.browse_cookies_button.setEnabled(cookies_enabled)

        def collect_state(self) -> dict[str, str]:
            state: dict[str, str] = {}
            for key in DEFAULT_STATE:
                widget = self.widgets[key]
                if isinstance(widget, QLineEdit):
                    state[key] = widget.text()
                elif isinstance(widget, QComboBox):
                    if key in {
                        "COOKIES_MODE",
                        "AUDIO_QUALITY",
                        "MEDIA_FORMAT",
                        "BROWSER_NAME",
                        "PLAYLIST_LIMIT",
                    }:
                        fallback = {
                            "COOKIES_MODE": DEFAULT_STATE["COOKIES_MODE"],
                            "AUDIO_QUALITY": "0",
                            "MEDIA_FORMAT": "mp3",
                            "BROWSER_NAME": "auto",
                            "PLAYLIST_LIMIT": "0",
                        }[key]
                        state[key] = str(widget.currentData() or fallback)
                    else:
                        state[key] = widget.currentText()
                elif isinstance(widget, QSpinBox):
                    state[key] = str(widget.value())
            state = sanitize_state(state)
            if state["COOKIES_MODE"] == "auto":
                state["BROWSER_NAME"] = "auto"
                state["BROWSER_PROFILE"] = "auto"
            if state["COOKIES_MODE"] == "browser":
                state["BROWSER_NAME"] = "firefox"
            return state

        def on_form_changed(self) -> None:
            self.state = self.collect_state()
            self.update_url_preset()
            self.update_access_controls()
            self.refresh_plan()

        def refresh_plan(self) -> None:
            self.state = self.collect_state()
            self.update_access_controls()
            runtime, settings, error = resolve_plan(self.state)
            self.cookie_hint.setText(self.cookie_help_text(self.state["COOKIES_MODE"]))
            if error is not None or settings is None:
                self.plan_text.setPlainText(f"Config error:\n{error}")
                self.destination_card.setText("Destination\nChoose where downloads should go.")
                self.auth_card.setText(
                    f"Access\n{self.cookie_mode_label(self.state['COOKIES_MODE'])}"
                )
                self.status_card.setText(f"Standby\n{error}")
                self.status_label.setText(error)
                self.start_button.setEnabled(False)
                return

            payload = json.loads(core.plan_as_json(settings, runtime))
            ready_lines = self.ready_check_lines(settings, runtime)
            self.destination_card.setText(
                f"Destination\n{settings.target_folder_desc}\n{settings.outdir}"
            )
            auth_lines = [
                "Access",
                f"{self.cookie_mode_label(settings.cookies_mode_requested)} "
                f"-> {settings.cookies_mode_resolved}",
            ]
            if settings.cookies_mode_resolved == "browser":
                auth_lines.append(f"{settings.browser_name}:{settings.browser_profile}")
            elif settings.cookies_mode_resolved == "file":
                auth_lines.append(settings.cookies_file.name)
            self.auth_card.setText("\n".join(auth_lines))
            self.status_card.setText(
                "Ready\n"
                f"Runtime: {payload['runtime']['name']} | "
                f"{settings.media_format.upper()} | "
                f"Quality: {self.quality_label(settings)} | "
                f"Scan: {self.playlist_scan_label(settings)}"
            )
            lines = [
                f"Runtime: {payload['runtime']['name']} ({payload['runtime']['system']})",
                f"Cookies: {settings.cookies_mode_requested} -> {settings.cookies_mode_resolved}",
                f"JS runtimes: {settings.js_runtimes_requested} -> {settings.js_runtimes_resolved or 'none'}",
                f"Format: {settings.media_format.upper()}",
                f"Quality: {self.quality_label(settings)}",
                f"Playlist scan: {self.playlist_scan_label(settings)}",
                f"Tag mode: {settings.tag_mode}",
                f"Target folder: {settings.target_folder_desc}",
                "",
                f"Downloads: {settings.outdir}",
                f"Archive: {settings.archive}",
                f"Logs: {settings.log_dir}",
                f"Cookies file: {settings.cookies_file}",
                f"Browser: {settings.browser_name}:{settings.browser_profile}",
                "",
                "Ready checks:",
                *ready_lines,
                "",
                "The GUI saves the same config file as the TUI:",
                str(self.config_path),
            ]
            self.plan_text.setPlainText("\n".join(lines))
            if self.process is None:
                self.status_label.setText("Ready.")
                self.start_button.setEnabled(True)

        def ready_check_lines(
            self, settings: core.Settings, runtime: core.RuntimeInfo
        ) -> list[str]:
            firefox_profile = core.most_recent_browser_profile("firefox")
            cookies_exists = settings.cookies_file.is_file()
            liked = core.is_liked_videos_url(settings.playlist_url)
            soundcloud = core.is_soundcloud_url(settings.playlist_url)
            archive_exists = settings.archive.is_file()
            output_parent = settings.outdir if settings.outdir.exists() else settings.outdir.parent
            output_writable = output_parent.exists() and os.access(output_parent, os.W_OK)
            private_access = settings.cookies_mode_resolved in {"browser", "file"}
            if soundcloud:
                return [
                    "Source: SoundCloud public URL",
                    "SoundCloud access: no login/cookies needed",
                    f"Archive file exists: {'yes' if archive_exists else 'will be created'}",
                    f"Output writable: {'yes' if output_writable else 'check path'} ({settings.outdir})",
                ]
            return [
                f"Firefox profile found: {'yes' if firefox_profile else 'no'}",
                f"cookies.txt exists: {'yes' if cookies_exists else 'no'} ({settings.cookies_file})",
                f"Liked videos private access: {'ok' if not liked or private_access else 'needed'}",
                f"Archive file exists: {'yes' if archive_exists else 'will be created'}",
                f"Output writable: {'yes' if output_writable else 'check path'} ({settings.outdir})",
            ]

        def cookie_mode_label(self, mode: str) -> str:
            for label, value in COOKIE_ACCESS_CHOICES:
                if value == mode:
                    return label
            return mode

        def browser_label(self, browser_name: str) -> str:
            for label, value in BROWSER_CHOICES:
                if value == browser_name:
                    return label
            return browser_name

        def audio_quality_label(self, media_format: str, quality: str) -> str:
            for label, value in self.quality_choices(media_format):
                if value == quality:
                    return label
            return quality

        def quality_label(self, settings: core.Settings) -> str:
            return self.audio_quality_label(settings.media_format, settings.audio_quality)

        def playlist_scan_label(self, settings: core.Settings) -> str:
            if settings.playlist_limit > 0 and not core.is_single_item_url(settings.playlist_url):
                return f"first {settings.playlist_limit} items"
            return "full playlist"

        def cookie_help_text(self, mode: str) -> str:
            if mode == "auto":
                return (
                    "Recommended. YouTube tries Firefox login, then cookies.txt, then public mode. "
                    "SoundCloud direct links use public mode automatically."
                )
            if mode == "browser":
                return (
                    "Uses a logged-in Firefox profile. Chromium browser login is blocked on many "
                    "Windows systems by App-Bound cookie encryption."
                )
            if mode == "file":
                return (
                    "Uses the cookies.txt export from Advanced Settings. This is the "
                    "Chromium-friendly private playlist option."
                )
            return "No login/cookies. Best for public YouTube and SoundCloud links."

        def save_config(self) -> None:
            self.state = self.collect_state()
            save_state(self.config_path, self.runtime_name, self.state, self.raw_config)
            self.raw_config = load_json(self.config_path)
            self.status_label.setText(f"Saved {self.config_path.name}.")

        def reset_defaults(self) -> None:
            self.state = default_state_from_env()
            self._apply_state_to_widgets()
            self.refresh_plan()
            self.status_label.setText("Defaults restored for this machine.")

        def browse_cookies_file(self) -> None:
            current = Path(self.widgets["COOKIES_FILE"].text()).expanduser()
            start_dir = str(current.parent if current.parent.exists() else SCRIPT_DIR)
            selected, _ = QFileDialog.getOpenFileName(
                self,
                "Select cookies.txt",
                start_dir,
                "Cookie files (*.txt);;All files (*)",
            )
            if selected:
                self.widgets["COOKIES_FILE"].setText(selected)

        def browse_output_dir(self) -> None:
            current = Path(self.widgets["OUTDIR"].text()).expanduser()
            start_dir = str(current if current.exists() else SCRIPT_DIR)
            selected = QFileDialog.getExistingDirectory(
                self,
                "Select destination folder",
                start_dir,
            )
            if selected:
                self.widgets["OUTDIR"].setText(selected)

        def open_downloads(self) -> None:
            _, settings, error = resolve_plan(self.collect_state())
            if error is None and settings is not None:
                settings.outdir.mkdir(parents=True, exist_ok=True)
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(settings.outdir)))

        def open_logs(self) -> None:
            _, settings, error = resolve_plan(self.collect_state())
            if error is None and settings is not None:
                settings.log_dir.mkdir(parents=True, exist_ok=True)
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(settings.log_dir)))

        def command_first_line(self, command: list[str]) -> str:
            try:
                result = subprocess.run(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    timeout=8,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                return f"unavailable ({exc})"
            return (result.stdout.splitlines() or ["unavailable"])[0].strip()

        def show_diagnostics(self) -> None:
            state = self.collect_state()
            runtime, settings, error = resolve_plan(state)
            yt_dlp_exe = bundled_tool_path("yt-dlp.exe")
            ffmpeg_exe = bundled_tool_path("ffmpeg.exe")
            node_exe = bundled_tool_path("node.exe")
            yt_dlp_command = [str(yt_dlp_exe)] if yt_dlp_exe else core.yt_dlp_command()
            ffmpeg_command = [str(ffmpeg_exe) if ffmpeg_exe else "ffmpeg", "-version"]
            lines = [
                f"App version: {APP_VERSION}",
                f"Install path: {SCRIPT_DIR}",
                f"Bundle path: {BUNDLE_DIR}",
                f"Config: {self.config_path}",
                f"Runtime: {runtime.name} ({runtime.system})",
                f"Update manifest: {UPDATE_MANIFEST_URL or 'disabled'}",
                f"Bundled yt-dlp: {yt_dlp_exe or 'not bundled'}",
                f"Bundled ffmpeg: {ffmpeg_exe or 'not bundled'}",
                f"Bundled node: {node_exe or 'not bundled'}",
                f"yt-dlp version: {self.command_first_line([*yt_dlp_command, '--version'])}",
                f"ffmpeg version: {self.command_first_line(ffmpeg_command)}",
            ]
            if error is not None or settings is None:
                lines.extend(["", f"Plan error: {error}"])
            else:
                lines.extend(
                    [
                        "",
                        f"URL: {settings.playlist_url}",
                        f"Access: {settings.cookies_mode_requested} -> {settings.cookies_mode_resolved}",
                        f"Firefox profile: {core.most_recent_browser_profile('firefox') or 'not found'}",
                        f"cookies.txt: {settings.cookies_file} ({'exists' if settings.cookies_file.is_file() else 'missing'})",
                        f"Output: {settings.outdir}",
                        f"Archive: {settings.archive}",
                        f"Logs: {settings.log_dir}",
                        f"Format: {settings.media_format.upper()} / {self.quality_label(settings)}",
                    ]
                )
            QMessageBox.information(self, "Diagnostics", "\n".join(lines))

        def show_help(self) -> None:
            dialog = QDialog(self)
            dialog.setWindowTitle("Help")
            dialog.setWindowIcon(app_icon())
            dialog.setModal(True)
            dialog.setStyleSheet(
                """
                QDialog {
                    background: #020305;
                    color: #f7fbff;
                }
                QTabWidget::pane {
                    border: 1px solid #312646;
                    background: #03050a;
                    top: -1px;
                }
                QTabBar::tab {
                    background: #080b12;
                    color: #c9d6e8;
                    border: 1px solid #312646;
                    border-bottom-color: #312646;
                    padding: 8px 18px;
                    min-width: 86px;
                    font-weight: 700;
                }
                QTabBar::tab:selected {
                    background: #101727;
                    color: #58e6ff;
                    border-color: #58e6ff;
                    border-bottom-color: #101727;
                }
                QTabBar::tab:hover:!selected {
                    background: #0d1220;
                    color: #f7fbff;
                }
                QTextBrowser {
                    border: 0;
                    background: #03050a;
                    color: #f7fbff;
                }
                QDialogButtonBox QPushButton {
                    background: #101727;
                    color: #f7fbff;
                    border: 1px solid #58e6ff;
                    border-radius: 5px;
                    padding: 8px 20px;
                    min-width: 84px;
                }
                QDialogButtonBox QPushButton:hover {
                    background: #16213a;
                }
                """
            )
            layout = QVBoxLayout(dialog)
            layout.setContentsMargins(16, 16, 16, 12)
            layout.setSpacing(12)

            tabs = QTabWidget()
            tabs.addTab(
                self.help_page(
                    """
                    <h2>First Run</h2>
                    <ol>
                      <li><b>Pick Source.</b> Use Public URL for normal YouTube or SoundCloud links. Use Liked videos only for your private YouTube liked list.</li>
                      <li><b>Paste the link.</b> A video, playlist, Shorts link, SoundCloud track, or SoundCloud playlist works.</li>
                      <li><b>Choose Destination.</b> This is the root music folder.</li>
                      <li><b>Set Folder name only if you want one stable album folder.</b> Leave it blank to use the playlist title or the source default.</li>
                      <li><b>Leave Access on Auto.</b> The app will choose public mode for SoundCloud and browser/cookies only when needed.</li>
                      <li><b>Press Start Download.</b> Watch Ready Check first; it tells you where files will go and what login mode will be used.</li>
                    </ol>
                    <h3>Good defaults</h3>
                    <p><b>Format:</b> MP3 audio. <b>Quality:</b> Best. <b>Scan:</b> All items for the first run.</p>
                    """,
                ),
                "Start",
            )
            tabs.addTab(
                self.help_page(
                    """
                    <h2>Which Access Mode?</h2>
                    <table>
                      <tr><th>Use case</th><th>Choose</th></tr>
                      <tr><td>Public SoundCloud track or playlist</td><td><b>Auto</b> or Public URLs only</td></tr>
                      <tr><td>Public YouTube video or playlist</td><td><b>Auto</b> or Public URLs only</td></tr>
                      <tr><td>YouTube Liked videos</td><td><b>Auto</b>, with Firefox logged in</td></tr>
                      <tr><td>Brave, Chrome, or Edge login</td><td>Use a browser-exported <b>cookies.txt</b> file</td></tr>
                    </table>
                    <h3>What Auto does</h3>
                    <p>SoundCloud direct links run without login. Private YouTube links try Firefox login first, then cookies.txt, then public mode when safe.</p>
                    <h3>Browser warning</h3>
                    <p>If Firefox is open, the app may ask to close it briefly so cookies can be read. This matters for private YouTube playlists.</p>
                    """,
                ),
                "Access",
            )
            tabs.addTab(
                self.help_page(
                    """
                    <h2>Folders, Archive, and Scan</h2>
                    <h3>Destination</h3>
                    <p>The root folder where downloads are saved. Example: your music library folder.</p>
                    <h3>Folder name</h3>
                    <p>Forces every item in this run into one subfolder. Use it for stable library albums like Rap, ROCK, or SoundCloud. Leave blank when the playlist title is fine.</p>
                    <h3>Archive</h3>
                    <p>The archive remembers downloaded items globally. Re-running a playlist skips old tracks and only downloads new ones.</p>
                    <h3>Clean Archive</h3>
                    <p>Use only when you intentionally want old items to download again.</p>
                    <h3>Scan</h3>
                    <p>Use All items for first runs. Use Last 100 later for large YouTube Liked Videos runs where you only want recent additions checked.</p>
                    """,
                ),
                "Library",
            )
            tabs.addTab(
                self.help_page(
                    """
                    <h2>When Something Fails</h2>
                    <h3>No downloads start</h3>
                    <p>Check Ready Check for config errors. Then open Diagnostics to confirm yt-dlp and ffmpeg are available.</p>
                    <h3>Private YouTube fails</h3>
                    <p>Make sure Firefox is logged into YouTube, close Firefox when prompted, or switch to a cookies.txt export.</p>
                    <h3>SoundCloud previews look wrong</h3>
                    <p>New MP3 downloads embed JPEG cover art and compatibility-friendly ID3 tags. For old files, run once with Advanced Settings -> Tag mode -> full.</p>
                    <h3>Need the full error</h3>
                    <p>Use Open Logs after a run. The log has the complete yt-dlp output.</p>
                    """,
                ),
                "Fixes",
            )
            layout.addWidget(tabs)

            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
            buttons.accepted.connect(dialog.accept)
            layout.addWidget(buttons)

            screen = self.screen() or QApplication.primaryScreen()
            available = screen.availableGeometry() if screen is not None else self.geometry()
            width = min(860, max(620, available.width() - 140))
            height = min(680, max(520, available.height() - 140))
            dialog.resize(width, height)
            dialog.exec()

        def help_page(self, html: str) -> QTextBrowser:
            page = QTextBrowser()
            page.setOpenExternalLinks(False)
            page.setReadOnly(True)
            page.setHtml(
                f"""
                <style>
                  body {{
                    background: #03050a;
                    color: #f7fbff;
                    font-family: Cascadia Mono, JetBrains Mono, Consolas, monospace;
                    font-size: 10.5pt;
                    line-height: 1.45;
                  }}
                  h2 {{
                    color: #58e6ff;
                    margin: 0 0 10px 0;
                  }}
                  h3 {{
                    color: #ffcf5a;
                    margin: 18px 0 6px 0;
                  }}
                  p, li {{
                    margin-bottom: 8px;
                  }}
                  table {{
                    border-collapse: collapse;
                    width: 100%;
                    margin-top: 8px;
                  }}
                  th, td {{
                    border: 1px solid #312646;
                    padding: 8px;
                    vertical-align: top;
                  }}
                  th {{
                    color: #58e6ff;
                    background: #05070b;
                    text-align: left;
                  }}
                </style>
                {html}
                """
            )
            return page

        def make_request(self, url: str) -> QNetworkRequest:
            request = QNetworkRequest(QUrl(url))
            request.setRawHeader(
                b"User-Agent",
                f"BatchYTDownloader/{APP_VERSION}".encode("ascii", errors="ignore"),
            )
            request.setRawHeader(b"Cache-Control", b"no-cache")
            request.setRawHeader(b"Pragma", b"no-cache")
            try:
                request.setTransferTimeout(30000)
            except AttributeError:
                pass
            try:
                request.setAttribute(
                    QNetworkRequest.Attribute.RedirectPolicyAttribute,
                    QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy,
                )
            except AttributeError:
                pass
            return request

        def check_for_updates(self) -> None:
            if not UPDATE_MANIFEST_URL:
                self.status_label.setText("Ready. Update check is disabled in this build.")
                return
            self.update_check_button.setEnabled(False)
            self.status_label.setText("Checking for updates...")
            reply = self.network.get(self.make_request(cache_busted_url(UPDATE_MANIFEST_URL)))
            reply.finished.connect(lambda reply=reply: self.update_check_finished(reply))

        def update_check_finished(self, reply: Any) -> None:
            try:
                error = reply.error()
                if error != QNetworkReply.NetworkError.NoError:
                    self.status_label.setText(
                        f"Update check failed: {reply.errorString()}"
                    )
                    return
                status_code = reply.attribute(
                    QNetworkRequest.Attribute.HttpStatusCodeAttribute
                )
                if status_code and int(status_code) >= 400:
                    self.status_label.setText(
                        f"Update check failed: HTTP {int(status_code)}"
                    )
                    return
                raw = bytes(reply.readAll()).decode("utf-8-sig", errors="replace")
                payload = json.loads(raw)
            except (OSError, ValueError, json.JSONDecodeError):
                self.status_label.setText("Update check failed: invalid manifest JSON.")
                return
            finally:
                reply.deleteLater()
                self.update_check_button.setEnabled(True)

            if not isinstance(payload, dict):
                self.status_label.setText("Update check failed: invalid manifest format.")
                return
            version = str(payload.get("version") or "").strip()
            installer_url = str(
                payload.get("installer_url") or payload.get("url") or ""
            ).strip()
            if not version or not installer_url:
                self.status_label.setText("Update check failed: manifest is missing fields.")
                return
            if not is_newer_version(version, APP_VERSION):
                if self.process is None:
                    self.status_label.setText(f"Ready. App is up to date ({APP_VERSION}).")
                return

            self.update_info = payload
            self.update_button.setText(f"Update to {version}")
            self.update_button.setVisible(True)
            notes = payload.get("notes")
            suffix = ""
            if isinstance(notes, list) and notes:
                suffix = f" {str(notes[0])}"
            self.status_label.setText(f"Update {version} available.{suffix}")
            self.prompt_for_update(version, suffix.strip())

        def prompt_for_update(self, version: str, note: str = "") -> None:
            if self.prompted_update_version == version:
                return
            self.prompted_update_version = version
            message = f"Update {version} is available."
            if note:
                message += f"\n\n{note}"
            message += "\n\nDownload and install it now?"
            answer = QMessageBox.question(self, "Update available", message)
            if answer == QMessageBox.StandardButton.Yes:
                self.download_update()

        def show_last_update_result(self) -> None:
            if not UPDATE_MARKER_PATH.is_file():
                return
            try:
                payload = json.loads(UPDATE_MARKER_PATH.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                payload = {}
            result_payload: dict[str, Any] = {}
            raw_result_path = str(payload.get("result_path") or UPDATE_RESULT_PATH).strip()
            result_path = Path(raw_result_path) if raw_result_path else UPDATE_RESULT_PATH
            if result_path.is_file():
                try:
                    parsed_result = json.loads(result_path.read_text(encoding="utf-8"))
                    if isinstance(parsed_result, dict):
                        result_payload = parsed_result
                except (OSError, json.JSONDecodeError):
                    result_payload = {}
            try:
                UPDATE_MARKER_PATH.unlink(missing_ok=True)
            except OSError:
                pass
            version = str(payload.get("version") or "").strip()
            raw_log_path = str(payload.get("log_path") or "").strip()
            log_path = Path(raw_log_path) if raw_log_path else None
            install_dir = str(payload.get("install_dir") or SCRIPT_DIR)
            if version and not is_newer_version(version, APP_VERSION):
                title = "Update Installed"
                text = f"BatchYTDownloader updated to {APP_VERSION}."
                icon = QMessageBox.Icon.Information
            else:
                title = "Update May Not Have Installed"
                status = str(result_payload.get("status") or "").strip()
                message = str(result_payload.get("message") or "").strip()
                exit_code = result_payload.get("exit_code")
                if status == "failed":
                    text = (
                        f"The installer for {version or 'the update'} failed"
                        + (f" with exit code {exit_code}" if exit_code is not None else "")
                        + "."
                    )
                    if message:
                        text += f"\n\n{message}"
                elif not result_payload and log_path is not None and not log_path.exists():
                    text = (
                        f"The update to {version or 'the new version'} did not produce an "
                        "installer log, so the installer may not have started."
                    )
                else:
                    text = (
                        f"The last update target was {version or 'unknown'}, but this app is "
                        f"still {APP_VERSION}."
                    )
                icon = QMessageBox.Icon.Warning
            box = QMessageBox(self)
            box.setIcon(icon)
            box.setWindowTitle(title)
            box.setText(text)
            details = [f"Install folder: {install_dir}"]
            if result_payload:
                status = str(result_payload.get("status") or "unknown")
                details.append(f"Installer status: {status}")
                if "exit_code" in result_payload:
                    details.append(f"Installer exit code: {result_payload.get('exit_code')}")
            if log_path is not None:
                details.append(f"Installer log: {log_path}")
            box.setInformativeText("\n".join(details))
            open_log_button = None
            if log_path is not None and log_path.exists():
                open_log_button = box.addButton("Open Log", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Ok)
            box.exec()
            if open_log_button is not None and box.clickedButton() is open_log_button:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_path)))

        def download_update(self) -> None:
            if self.update_info is None:
                return
            if self.update_download_reply is not None:
                return
            installer_url = str(
                self.update_info.get("installer_url") or self.update_info.get("url") or ""
            ).strip()
            if not installer_url:
                QMessageBox.warning(self, "Update error", "Update manifest has no installer URL.")
                return

            self.update_button.setEnabled(False)
            self.update_button.setText("Downloading...")
            self.status_label.setText("Downloading update installer...")
            self.update_download_path = None
            reply = self.network.get(self.make_request(installer_url))
            self.update_download_reply = reply
            reply.finished.connect(lambda reply=reply: self.update_download_finished(reply))

        def update_download_finished(self, reply: Any) -> None:
            try:
                if self.update_download_reply is reply:
                    self.update_download_reply = None
                error = reply.error()
                if error != QNetworkReply.NetworkError.NoError:
                    message = reply.errorString()
                    QMessageBox.warning(self, "Update error", f"Download failed:\n{message}")
                    self.update_button.setText("Update")
                    return

                data = bytes(reply.readAll())
                expected_hash = str(
                    (self.update_info or {}).get("sha256") or ""
                ).strip().lower()
                if expected_hash:
                    actual_hash = hashlib.sha256(data).hexdigest().lower()
                    if actual_hash != expected_hash:
                        QMessageBox.warning(
                            self,
                            "Update error",
                            "Downloaded installer did not match the expected SHA256.",
                        )
                        self.update_button.setText("Update")
                        return

                version = str((self.update_info or {}).get("version") or "update")
                safe_version = "".join(
                    char if char.isalnum() or char in ".-_" else "_"
                    for char in version
                )
                path = Path(tempfile.gettempdir()) / f"BatchYTDownloaderSetup-{safe_version}.exe"
                path.write_bytes(data)
                self.update_download_path = path
            finally:
                reply.deleteLater()
                self.update_button.setEnabled(True)

            if self.update_download_path is None:
                self.update_button.setText("Update")
                return
            self.launch_update_installer(self.update_download_path)

        def launch_update_installer(self, path: Path) -> None:
            if self.process is not None:
                QMessageBox.information(
                    self,
                    "Download running",
                    "Stop the current download before installing the update.",
                )
                self.update_button.setText("Install update")
                return

            answer = QMessageBox.question(
                self,
                "Install update",
                "Install the update now? The app will close while the installer runs, then reopen.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.update_button.setText("Install update")
                return

            version = str((self.update_info or {}).get("version") or "update")
            safe_version = "".join(
                char if char.isalnum() or char in ".-_" else "_"
                for char in version
            )
            install_dir = SCRIPT_DIR.resolve()
            log_path = Path(tempfile.gettempdir()) / (
                f"BatchYTDownloaderUpdate-{safe_version}.log"
            )
            result_path = UPDATE_RESULT_PATH
            try:
                UPDATE_MARKER_PATH.parent.mkdir(parents=True, exist_ok=True)
                result_path.unlink(missing_ok=True)
                UPDATE_MARKER_PATH.write_text(
                    json.dumps(
                        {
                            "version": version,
                            "installer_path": str(path),
                            "install_dir": str(install_dir),
                            "log_path": str(log_path),
                            "result_path": str(result_path),
                            "started_at": time.time(),
                        },
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )
            except OSError:
                pass
            installer_args = [
                "/SP-",
                "/VERYSILENT",
                "/SUPPRESSMSGBOXES",
                "/NORESTART",
                "/CLOSEAPPLICATIONS",
                "/FORCECLOSEAPPLICATIONS",
                f"/DIR={install_dir}",
                f"/LOG={log_path}",
            ]
            helper_config_path = Path(tempfile.gettempdir()) / (
                f"BatchYTDownloaderUpdate-{safe_version}.json"
            )
            helper_config_path.write_text(
                json.dumps(
                    {
                        "version": version,
                        "installer_path": str(path),
                        "install_dir": str(install_dir),
                        "app_exe": str(install_dir / "BatchYTDownloader.exe"),
                        "log_path": str(log_path),
                        "result_path": str(result_path),
                        "parent_pid": os.getpid(),
                        "installer_args": installer_args,
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            if getattr(sys, "frozen", False):
                helper_path = Path(tempfile.gettempdir()) / (
                    f"BatchYTUpdateHelper-{safe_version}-{os.getpid()}.exe"
                )
                shutil.copy2(sys.executable, helper_path)
                command = [str(helper_path), "--update-helper", str(helper_config_path)]
            else:
                command = [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--update-helper",
                    str(helper_config_path),
                ]
            creationflags = 0
            if os.name == "nt":
                creationflags = (
                    getattr(subprocess, "DETACHED_PROCESS", 0)
                    | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    | getattr(subprocess, "CREATE_NO_WINDOW", 0)
                )
            try:
                subprocess.Popen(
                    command,
                    cwd=str(path.parent),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    creationflags=creationflags,
                )
            except OSError as exc:
                QMessageBox.warning(self, "Update error", f"Could not start installer:\n{exc}")
                self.update_button.setText("Install update")
                return

            QApplication.instance().quit()

        def archive_path(self) -> Path:
            return (
                Path(os.environ.get("ARCHIVE") or SCRIPT_DIR / "archive.txt")
                .expanduser()
                .resolve()
            )

        def clean_archive(self) -> None:
            if self.process is not None:
                QMessageBox.information(
                    self,
                    "Download running",
                    "Stop the current download before cleaning the archive.",
                )
                return

            archive = self.archive_path()
            existing_count = 0
            if archive.is_file():
                try:
                    with archive.open("r", encoding="utf-8", errors="replace") as handle:
                        existing_count = sum(1 for line in handle if line.strip())
                except OSError:
                    existing_count = 0

            answer = QMessageBox.question(
                self,
                "Clean archive",
                (
                    "Clear the download archive?\n\n"
                    "This lets previously archived videos download again."
                ),
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

            try:
                archive.parent.mkdir(parents=True, exist_ok=True)
                archive.write_text("", encoding="utf-8")
            except OSError as exc:
                QMessageBox.warning(self, "Archive error", f"Could not clean archive:\n{exc}")
                return

            self.refresh_plan()
            self.status_label.setText(f"Archive cleaned ({existing_count} entries removed).")

        def worker_command(self) -> tuple[str, list[str]]:
            if getattr(sys, "frozen", False):
                return sys.executable, ["--gui-worker"]
            return sys.executable, [str(Path(__file__).resolve()), "--gui-worker"]

        def start_download(self) -> None:
            if self.process is not None:
                self.status_label.setText("Download already running.")
                return

            _, settings, error = resolve_plan(self.collect_state())
            if error is not None:
                self.log_text.clear()
                self.log_text.appendPlainText(f"[config] {error}")
                QMessageBox.warning(self, "Config error", error)
                return

            close_browser_for_cookies = False
            if (
                settings is not None
                and os.name == "nt"
                and settings.cookies_mode_resolved == "browser"
                and windows_process_running(browser_process_names(settings.browser_name))
            ):
                label = self.browser_label(settings.browser_name)
                answer = QMessageBox.question(
                    self,
                    "Browser login",
                    (
                        f"{label} is open. Browser login cookies are often locked while "
                        "the browser is running.\n\n"
                        "Close it now for this cookie sync?"
                    ),
                    (
                        QMessageBox.StandardButton.Yes
                        | QMessageBox.StandardButton.No
                        | QMessageBox.StandardButton.Cancel
                    ),
                )
                if answer == QMessageBox.StandardButton.Cancel:
                    return
                close_browser_for_cookies = answer == QMessageBox.StandardButton.Yes

            self.save_config()
            self.start_button.setEnabled(False)
            self.clean_archive_button.setEnabled(False)
            self.log_text.clear()
            self.log_text.appendPlainText("[batch-yt-downloader] Starting Qt-launched run.\n")
            self.process = QProcess(self)
            self.stopping = False
            self.process.setWorkingDirectory(str(SCRIPT_DIR))
            env_values = build_subprocess_env(self.state)
            if close_browser_for_cookies:
                env_values["BATCHYT_CLOSE_BROWSER_FOR_COOKIES"] = "1"
            self.process.setProcessEnvironment(self._qt_environment(env_values))
            self.process.setProcessChannelMode(QProcess.MergedChannels)
            self.process.readyReadStandardOutput.connect(self.read_process_output)
            self.process.finished.connect(self.process_finished)

            program, args = self.worker_command()
            self.process.start(program, args)
            if not self.process.waitForStarted(3000):
                self.log_text.appendPlainText(
                    f"Could not start worker process: {self.process.errorString()}"
                )
                self.process = None
                self.start_button.setEnabled(True)
                self.clean_archive_button.setEnabled(True)
                return

            self.stop_button.setEnabled(True)
            self.status_label.setText("Download running.")

        def _qt_environment(self, values: dict[str, str]):
            from PySide6.QtCore import QProcessEnvironment

            env = QProcessEnvironment.systemEnvironment()
            for key, value in values.items():
                env.insert(key, value)
            return env

        def read_process_output(self) -> None:
            if self.process is None:
                return
            chunk = bytes(self.process.readAllStandardOutput()).decode(
                "utf-8", errors="replace"
            )
            if chunk:
                self.log_text.moveCursor(QTextCursor.MoveOperation.End)
                self.log_text.insertPlainText(chunk)
                self.log_text.moveCursor(QTextCursor.MoveOperation.End)

        def extract_run_summary(self, text: str) -> str:
            fields = (
                "Downloaded",
                "Already archived",
                "Unavailable/private/removed",
                "Skipped by filter",
                "Tagging failures",
            )
            values: dict[str, str] = {}
            for line in text.splitlines():
                for field in fields:
                    marker = f"{field}:"
                    if marker in line:
                        values[field] = line.split(marker, 1)[1].strip()
            if not values:
                return ""
            return " | ".join(
                f"{field}: {values[field]}" for field in fields if field in values
            )

        def process_finished(self, exit_code: int, _exit_status: Any = None) -> None:
            self.read_process_output()
            was_stopping = self.stopping
            full_log_text = self.log_text.toPlainText()
            summary = self.extract_run_summary(full_log_text)
            log_text = full_log_text.lower()
            completed_with_warnings = (
                "done with warnings" in log_text
                or "continuing to tagging for successfully downloaded files" in log_text
            )
            if exit_code != 0 and not was_stopping:
                if completed_with_warnings:
                    self.log_text.appendPlainText(
                        "\n[hint] The playlist was reached and new files were handled. "
                        "Some unavailable/private/removed videos may still be listed as warnings."
                    )
                elif (
                    "browser login cookies could not be read" in log_text
                    or "browser login cookies could not be exported" in log_text
                    or "app-bound" in log_text
                    or "could not copy chrome cookie database" in log_text
                ):
                    self.log_text.appendPlainText(
                        "\n[hint] Close the selected browser completely, then retry. "
                        "If it still fails, use Firefox browser login or a cookies.txt export."
                    )
                else:
                    self.log_text.appendPlainText(
                        "\n[hint] If you used the default Liked videos playlist, switch "
                        "access to Firefox browser login or paste a public YouTube/SoundCloud URL."
                    )
                    self.log_text.appendPlainText(
                        "[hint] Use Open Logs for the full yt-dlp error text if this panel "
                        "is scrolled near the bottom."
                    )
            if was_stopping:
                self.log_text.appendPlainText("\n[batch-yt-downloader] Stopped by user.")
            else:
                self.log_text.appendPlainText(f"\n[batch-yt-downloader] Exited with code {exit_code}.")
            self.process = None
            self.stopping = False
            self.stop_button.setEnabled(False)
            self.start_button.setEnabled(True)
            self.clean_archive_button.setEnabled(True)
            if summary:
                self.status_card.setText(f"Last run\n{summary}")
            if was_stopping:
                self.status_label.setText("Run stopped.")
            elif completed_with_warnings:
                self.status_label.setText("Run completed with warnings.")
            else:
                self.status_label.setText(
                    "Run completed successfully." if exit_code == 0 else f"Run exited with code {exit_code}."
                )

        def stop_download(self) -> None:
            if self.process is None:
                return
            self.stopping = True
            self.status_label.setText("Stopping download...")
            self.process.terminate()
            if not self.process.waitForFinished(2500):
                self.process.kill()

        def closeEvent(self, event: Any) -> None:
            if self.process is not None:
                answer = QMessageBox.question(
                    self,
                    "Download running",
                    "A download is still running. Stop it and close the GUI?",
                )
                if answer != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
                self.stop_download()
            event.accept()

    set_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("Batch YouTube Downloader")
    app.setWindowIcon(app_icon())
    window = DownloaderWindow()
    preferred_width, preferred_height = PREFERRED_WINDOW_SIZE
    screen = app.primaryScreen()
    if screen is not None:
        available = screen.availableGeometry()
        width = min(preferred_width, max(window.minimumWidth(), int(available.width() * 0.92)))
        height = min(preferred_height, max(window.minimumHeight(), int(available.height() * 0.90)))
        window.resize(width, height)
        window.move(
            available.x() + max(0, (available.width() - width) // 2),
            available.y() + max(0, (available.height() - height) // 2),
        )
    else:
        window.resize(preferred_width, preferred_height)
    window.show()
    return app.exec()


def main() -> int:
    if "--yt-dlp-worker" in sys.argv:
        return run_ytdlp_worker()

    if "--tagger-worker" in sys.argv:
        index = sys.argv.index("--tagger-worker")
        sys.argv = [sys.argv[0], *sys.argv[index + 1 :]]
        return run_tagger_worker()

    args = parse_args()
    if args.update_helper:
        return run_update_helper(Path(args.update_helper).expanduser().resolve())

    if args.gui_worker:
        try:
            return run_worker()
        except BaseException:
            traceback.print_exc()
            return 1

    try:
        return run_gui(Path(args.config).expanduser().resolve())
    except core.AppError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
