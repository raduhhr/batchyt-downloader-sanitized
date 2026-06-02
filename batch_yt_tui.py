#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import batch_yt_downloader as core

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = SCRIPT_DIR / ".batch-yt-downloader.json"

CHOICE_COOKIE_MODES = ("auto", "browser", "file", "none")
CHOICE_TAG_MODES = ("incremental", "full", "off")
CHOICE_JS_RUNTIMES = ("auto", "node", "deno", "node,deno")
CHOICE_AUDIO_QUALITIES = ("0", "2", "5", "9")
CHOICE_MEDIA_FORMATS = ("mp3", "mp4")
CHOICE_PLAYLIST_LIMITS = ("0", "100")

DEFAULT_STATE = {
    "PLAYLIST_URL": core.DEFAULT_PLAYLIST_URL,
    "OUTDIR": str(SCRIPT_DIR / "downloads"),
    "PLAYLIST_DIR_NAME": "",
    "PLAYLIST_LIMIT": "0",
    "COOKIES_MODE": "auto",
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
    kind: str = "text"
    choices: tuple[str, ...] = ()
    help_text: str = ""


FIELDS = [
    FieldSpec(
        "PLAYLIST_URL",
        "Media URL",
        "shared",
        help_text="YouTube/SoundCloud playlist or single video/track URL",
    ),
    FieldSpec("OUTDIR", "Destination", "shared", help_text="Root folder for downloaded music"),
    FieldSpec(
        "PLAYLIST_DIR_NAME",
        "Folder Name",
        "shared",
        help_text="Blank = use playlist title or source default",
    ),
    FieldSpec(
        "COOKIES_MODE",
        "Cookies Mode",
        "shared",
        kind="choice",
        choices=CHOICE_COOKIE_MODES,
        help_text="auto is usually the best default",
    ),
    FieldSpec(
        "PLAYLIST_LIMIT",
        "Playlist Scan",
        "shared",
        kind="choice",
        choices=CHOICE_PLAYLIST_LIMITS,
        help_text="0 = full playlist, 100 = newest/first 100 playlist entries",
    ),
    FieldSpec(
        "COOKIES_FILE",
        "Cookies File",
        "profile",
        help_text="Netscape cookies.txt path for this runtime",
    ),
    FieldSpec(
        "BROWSER_NAME",
        "Browser Name",
        "profile",
        help_text="Used when cookies mode resolves to browser",
    ),
    FieldSpec(
        "BROWSER_PROFILE",
        "Browser Profile",
        "profile",
        help_text="Browser profile name, usually Default",
    ),
    FieldSpec(
        "JS_RUNTIMES",
        "JS Runtimes",
        "shared",
        kind="choice",
        choices=CHOICE_JS_RUNTIMES,
        help_text="auto detects installed runtimes",
    ),
    FieldSpec(
        "MAX_DURATION",
        "Max Duration",
        "shared",
        help_text="Skip videos longer than this many seconds",
    ),
    FieldSpec(
        "CONCURRENT_FRAGMENTS",
        "Fragments",
        "shared",
        help_text="yt-dlp concurrent fragment count",
    ),
    FieldSpec(
        "MEDIA_FORMAT",
        "Format",
        "shared",
        kind="choice",
        choices=CHOICE_MEDIA_FORMATS,
        help_text="mp3 extracts audio, mp4 downloads video",
    ),
    FieldSpec(
        "AUDIO_QUALITY",
        "Quality",
        "shared",
        kind="choice",
        choices=CHOICE_AUDIO_QUALITIES,
        help_text="MP3 quality: 0 best, 9 smallest file",
    ),
    FieldSpec(
        "TAG_MODE",
        "Tag Mode",
        "shared",
        kind="choice",
        choices=CHOICE_TAG_MODES,
        help_text="incremental retags only newly downloaded files",
    ),
]

FIELD_BY_KEY = {field.key: field for field in FIELDS}
SHARED_KEYS = {field.key for field in FIELDS if field.scope == "shared"}
PROFILE_KEYS = {field.key for field in FIELDS if field.scope == "profile"}

HELP_TEXT = (
    "Arrows or j/k/h/l move  Enter edit  Backspace/Delete clear  "
    "s save  d defaults  r run  q quit"
)

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
ANSI_RESET = "\x1b[0m"
ANSI_BOLD = "\x1b[1m"
ANSI_DIM = "\x1b[2m"
ANSI_CYAN = "\x1b[96m"
ANSI_BLUE = "\x1b[94m"
ANSI_GREEN = "\x1b[92m"
ANSI_YELLOW = "\x1b[93m"
ANSI_INVERSE = "\x1b[7m"
ANSI_STATUS = "\x1b[30;46m"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Terminal UI for batch_yt_downloader.py")
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG_PATH),
        help="Path to the local TUI config file",
    )
    parser.add_argument(
        "--show-state",
        action="store_true",
        help="Print the resolved TUI state as JSON and exit",
    )
    return parser.parse_args()


def load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise core.AppError(f"invalid TUI config JSON: {path} ({exc})") from exc
    if not isinstance(payload, dict):
        raise core.AppError(f"TUI config must be a JSON object: {path}")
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
            value = core.normalize_playlist_url(value) or default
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
            value = normalized if normalized in core.SUPPORTED_BROWSER_NAMES else default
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


def save_state(config_path: Path, runtime_name: str, state: dict[str, str], raw_config: dict[str, Any]) -> None:
    payload = raw_config if isinstance(raw_config, dict) else {}
    profiles = payload.get("profiles")
    if not isinstance(profiles, dict):
        profiles = {}

    payload = {
        "version": 2,
        "shared": {key: state[key] for key in sorted(SHARED_KEYS)},
        "profiles": profiles,
    }
    payload["profiles"][runtime_name] = {key: state[key] for key in sorted(PROFILE_KEYS)}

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
        media_format=state["MEDIA_FORMAT"],
        audio_quality=state["AUDIO_QUALITY"],
        tag_mode=state["TAG_MODE"],
        tagger=None,
    )


def resolve_plan(state: dict[str, str]) -> tuple[core.RuntimeInfo, core.Settings | None, str | None]:
    runtime = core.detect_runtime()
    try:
        settings = core.resolve_settings(build_namespace(state), runtime)
        return runtime, settings, None
    except core.AppError as exc:
        return runtime, None, str(exc)


def show_state_payload(config_path: Path, runtime_name: str, state: dict[str, str]) -> str:
    runtime, settings, error = resolve_plan(state)
    payload: dict[str, Any] = {
        "config_path": str(config_path),
        "runtime_profile": runtime_name,
        "effective_state": state,
        "resolved_runtime": {
            "system": runtime.system,
            "name": runtime.name,
            "is_docker": runtime.is_docker,
            "is_wsl": runtime.is_wsl,
        },
    }
    if settings is not None:
        payload["resolved_settings"] = json.loads(core.plan_as_json(settings, runtime))["settings"]
    if error is not None:
        payload["error"] = error
    return json.dumps(payload, indent=2)


def build_subprocess_env(state: dict[str, str]) -> dict[str, str]:
    env = os.environ.copy()
    for key, value in state.items():
        env[key] = value
    return env


def shorten_value(value: str, width: int) -> str:
    if width < 8:
        return value[:width]
    return textwrap.shorten(value, width=width, placeholder="...")


def style(text: str, *codes: str) -> str:
    if not codes or os.environ.get("NO_COLOR") is not None:
        return text
    return "".join(codes) + text + ANSI_RESET


def visible_length(text: str) -> int:
    return len(ANSI_RE.sub("", text))


def pad_visible(text: str, width: int) -> str:
    return text + (" " * max(0, width - visible_length(text)))


def wrap_block(text: str, width: int) -> list[str]:
    width = max(10, width)
    if not text:
        return [""]
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        wrapped = textwrap.wrap(
            paragraph,
            width=width,
            replace_whitespace=False,
            drop_whitespace=False,
        )
        lines.extend(wrapped or [""])
    return lines


def format_field_value(field: FieldSpec, state: dict[str, str], width: int) -> str:
    value = state[field.key]
    if field.key == "PLAYLIST_DIR_NAME" and not value:
        value = f"(playlist or {core.DEFAULT_DOWNLOAD_DIR_NAME})"
    if field.key == "PLAYLIST_LIMIT" and value == "0":
        value = "All items"
    elif field.key == "PLAYLIST_LIMIT":
        value = f"Last {value}"
    return shorten_value(value, width)


def render_panel(title: str, lines: list[str], width: int, title_color: str) -> list[str]:
    width = max(24, width)
    inner = width - 4
    title_cell = f" {shorten_value(title, max(8, width - 6))} "
    top = "+" + style(title_cell, ANSI_BOLD, title_color) + ("-" * max(0, width - 2 - len(title_cell))) + "+"
    body = [f"| {pad_visible(line, inner)} |" for line in lines]
    bottom = "+" + ("-" * (width - 2)) + "+"
    return [top, *body, bottom]


def cycle_choice(field: FieldSpec, state: dict[str, str], direction: int) -> None:
    choices = list(field.choices)
    current = state[field.key]
    if current not in choices:
        current = choices[0]
    index = choices.index(current)
    state[field.key] = choices[(index + direction) % len(choices)]


def make_field_prompt(field: FieldSpec, runtime_name: str, current_value: str) -> str:
    scope = "shared" if field.scope == "shared" else f"profile:{runtime_name}"
    lines = [
        f"{field.label} [{scope}]",
        f"Current value: {current_value or '(blank)'}",
    ]
    if field.kind == "choice":
        lines.append(f"Choices: {', '.join(field.choices)}")
    if field.help_text:
        lines.append(field.help_text)
    lines.append("Enter new value. Leave blank to keep current. Enter a single '.' to clear.")
    return "\n".join(lines) + "\n> "


def render_screen(
    state: dict[str, str],
    selected_index: int,
    runtime_name: str,
    config_path: Path,
    status_message: str,
) -> str:
    size = shutil.get_terminal_size((120, 34))
    terminal_width = size.columns
    height = size.lines
    runtime, settings, error = resolve_plan(state)
    screen_width = max(60, terminal_width - 2)
    if runtime.name == "docker":
        screen_width = min(screen_width, 96)
    wide_layout = runtime.name != "docker" and screen_width >= 150
    if wide_layout:
        left_width = min(60, max(46, screen_width // 2))
        right_width = max(28, screen_width - left_width - 3)
    else:
        left_width = screen_width
        right_width = screen_width
    left_inner = left_width - 4
    right_inner = right_width - 4
    gutter = "   "
    left_margin = " "
    header_lines = [style("Batch YT Downloader TUI", ANSI_BOLD, ANSI_CYAN)]
    header_lines.extend(
        style(line, ANSI_DIM)
        for line in wrap_block(
            f"Profile: {runtime_name}  |  Runtime: {runtime.name}  |  Config: {config_path.name}",
            screen_width,
        )
    )
    header_lines.extend(
        style(line, ANSI_DIM)
        for line in wrap_block(
            "Shared fields apply everywhere. Profile fields are saved separately for docker/windows/linux/wsl.",
            screen_width,
        )
    )
    header_lines.extend(
        style(line, ANSI_DIM)
        for line in wrap_block(
            f"[S] shared across all runtimes   [P] saved only for the current {runtime.name} profile",
            screen_width,
        )
    )
    header_lines.append(style("-" * screen_width, ANSI_DIM))

    field_lines: list[str] = []
    label_width = 16
    for index, field in enumerate(FIELDS):
        prefix = ">" if index == selected_index else " "
        scope = "S" if field.scope == "shared" else "P"
        value_width = max(10, left_inner - label_width - 8)
        value = format_field_value(field, state, value_width)
        scope_label = style(f"[{scope}]", ANSI_CYAN if scope == "S" else ANSI_BLUE)
        line = f"{prefix} {scope_label} {field.label:<{label_width}} {value}"
        if index == selected_index:
            selected_plain = f"{prefix} [{scope}] {field.label:<{label_width}} {value}"
            line = style(pad_visible(selected_plain, left_inner), ANSI_INVERSE)
        field_lines.append(line)

    selected_field = FIELDS[selected_index]
    help_lines = wrap_block(selected_field.help_text, left_inner)
    current_value = format_field_value(selected_field, state, max(12, left_inner - 16))
    scope_text = (
        "Shared across docker, linux, windows, and wsl"
        if selected_field.scope == "shared"
        else f"Saved only for the current {runtime_name} profile"
    )
    edit_text = (
        f"Choices: {', '.join(selected_field.choices)}"
        if selected_field.kind == "choice"
        else "Press Enter to edit this field"
    )
    left_panel_lines = field_lines + [
        "",
        style("Selected Field", ANSI_BOLD, ANSI_CYAN),
        f"Name: {selected_field.label}",
        f"Scope: {scope_text}",
        f"Current: {current_value}",
        edit_text,
        *help_lines,
    ]

    if error is None and settings is not None:
        cookie_exists = style("yes", ANSI_GREEN) if settings.cookies_file.is_file() else style("no", ANSI_YELLOW)
        right_lines = [
            f"Cookies: {settings.cookies_mode_requested} -> {settings.cookies_mode_resolved}",
            f"JS: {settings.js_runtimes_requested} -> {settings.js_runtimes_resolved or 'none'}",
            f"Format: {settings.media_format.upper()}",
            f"Quality: {settings.audio_quality} (0 best, 9 smallest)",
            f"Playlist scan: {'full playlist' if settings.playlist_limit <= 0 or core.is_single_item_url(settings.playlist_url) else f'first {settings.playlist_limit} items'}",
            f"Tag mode: {settings.tag_mode}",
            f"Target folder: {settings.target_folder_desc}",
            f"Cookies file exists: {cookie_exists}",
            "",
            style("Paths", ANSI_BOLD, ANSI_CYAN),
            f"Downloads: {settings.outdir}",
            f"Archive: {settings.archive}",
            f"Logs: {settings.log_dir}",
            f"Tagger: {settings.tagger}",
        ]
    else:
        right_lines = [style("Config error", ANSI_BOLD, ANSI_YELLOW)] + wrap_block(error or "Unknown error", right_inner)

    left_block = render_panel("Controls", left_panel_lines, left_width, ANSI_CYAN)
    right_block = render_panel("Resolved Plan", wrap_lines(right_lines, right_inner), right_width, ANSI_BLUE)

    combined: list[str] = []
    if wide_layout:
        total_lines = max(len(left_block), len(right_block))
        for index in range(total_lines):
            left = left_block[index] if index < len(left_block) else ""
            right = right_block[index] if index < len(right_block) else ""
            if right:
                combined.append(f"{left_margin}{pad_visible(left, left_width)}{gutter}{right}")
            else:
                combined.append(f"{left_margin}{left}")
    else:
        combined.extend(f"{left_margin}{line}" for line in left_block)
        combined.append("")
        combined.extend(f"{left_margin}{line}" for line in right_block)

    help_line = left_margin + style(shorten_value(HELP_TEXT, screen_width), ANSI_DIM)
    status_text = status_message or "Ready."
    status_visible = shorten_value(f" {status_text}", screen_width)
    status_line = left_margin + style(pad_visible(status_visible, screen_width), ANSI_STATUS, ANSI_BOLD)

    screen_lines = header_lines + combined + ["", help_line, status_line]
    # Raw mode disables the terminal's usual LF -> CRLF handling.
    return "\x1b[2J\x1b[H" + "\r\n".join(screen_lines[: max(0, height - 1)])


def wrap_lines(lines: list[str], width: int) -> list[str]:
    output: list[str] = []
    for line in lines:
        output.extend(wrap_block(line, width))
    return output


class TerminalController:
    def __init__(self) -> None:
        self.active = False
        self._saved_termios: Any = None
        self._saved_mode: int | None = None
        self._stdout_handle = None

    def start(self) -> None:
        if self.active:
            return
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise core.AppError("TUI requires an interactive terminal")
        self._enable_virtual_terminal()
        if os.name != "nt":
            import termios
            import tty

            fd = sys.stdin.fileno()
            self._saved_termios = termios.tcgetattr(fd)
            tty.setraw(fd)
        sys.stdout.write("\x1b[?1049h\x1b[?25l")
        sys.stdout.flush()
        self.active = True

    def stop(self) -> None:
        if not self.active:
            return
        if os.name != "nt" and self._saved_termios is not None:
            import termios

            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._saved_termios)
        sys.stdout.write("\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()
        self._restore_virtual_terminal()
        self.active = False

    @contextmanager
    def suspended(self) -> Any:
        self.stop()
        try:
            yield
        finally:
            self.start()

    def _enable_virtual_terminal(self) -> None:
        if os.name != "nt":
            return
        import ctypes

        handle = ctypes.windll.kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint()
        if ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            self._stdout_handle = handle
            self._saved_mode = mode.value
            ctypes.windll.kernel32.SetConsoleMode(handle, mode.value | 0x0004)

    def _restore_virtual_terminal(self) -> None:
        if os.name != "nt" or self._stdout_handle is None or self._saved_mode is None:
            return
        import ctypes

        ctypes.windll.kernel32.SetConsoleMode(self._stdout_handle, self._saved_mode)


def read_key() -> str:
    if os.name == "nt":
        import msvcrt

        first = msvcrt.getwch()
        if first == "\x03":
            raise KeyboardInterrupt
        if first in ("\r", "\n"):
            return "enter"
        if first == "\x08":
            return "backspace"
        if first in ("\x00", "\xe0"):
            second = msvcrt.getwch()
            mapping = {
                "H": "up",
                "P": "down",
                "K": "left",
                "M": "right",
                "S": "delete",
            }
            return mapping.get(second, "")
        if first == "\x1b":
            return "escape"
        return first

    first = read_stdin_bytes(1)
    if first == b"\x03":
        raise KeyboardInterrupt
    if first in (b"\r", b"\n"):
        return "enter"
    if first in (b"\x7f", b"\x08"):
        return "backspace"
    if first != b"\x1b":
        return first.decode("utf-8", errors="ignore") or ""
    sequence = read_escape_sequence_unix()
    return decode_escape_sequence(sequence)


def read_stdin_bytes(size: int) -> bytes:
    return os.read(sys.stdin.fileno(), size)


def read_escape_sequence_unix() -> bytes:
    import select

    fd = sys.stdin.fileno()
    sequence = b""
    timeout = 0.35
    while True:
        ready, _, _ = select.select([fd], [], [], timeout)
        if not ready:
            break
        chunk = os.read(fd, 32)
        if not chunk:
            break
        sequence += chunk
        if any(byte in b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz~" for byte in chunk):
            break
        timeout = 0.12
        if len(sequence) > 16:
            break
    return sequence


def decode_escape_sequence(sequence: bytes | str) -> str:
    if not sequence:
        return "escape"

    if isinstance(sequence, bytes):
        normalized = sequence.lstrip(b"\x1b").decode("ascii", errors="ignore")
    else:
        normalized = sequence.lstrip("\x1b")

    final = normalized[-1]
    prefix = normalized[:-1]
    if final in {"A", "B", "C", "D"} and all(char in "[;?0123456789O" for char in prefix):
        return {"A": "up", "B": "down", "C": "right", "D": "left"}[final]
    if final == "Z":
        return "shift_tab"

    digits = "".join(char for char in normalized if char.isdigit())
    if final == "~":
        return {
            "1": "home",
            "2": "insert",
            "3": "delete",
            "4": "end",
            "5": "page_up",
            "6": "page_down",
            "7": "home",
            "8": "end",
        }.get(digits, "escape")

    if final == "H":
        return "home"
    if final == "F":
        return "end"

    return f"escape_seq:{normalized!r}"


def prompt_edit(field: FieldSpec, runtime_name: str, state: dict[str, str], terminal: TerminalController) -> str | None:
    current_value = state[field.key]
    with terminal.suspended():
        try:
            new_value = input(make_field_prompt(field, runtime_name, current_value))
        except EOFError:
            return None
    if new_value == "":
        return None
    if new_value == ".":
        return ""
    return new_value


def reset_to_defaults(runtime_name: str) -> dict[str, str]:
    del runtime_name  # profile-aware defaults are already derived from script path/env
    return default_state_from_env()


def run_launcher(state: dict[str, str], terminal: TerminalController) -> tuple[int, str]:
    with terminal.suspended():
        print("[batch-yt-downloader] Starting run with the current TUI settings.\n")
        command = [sys.executable, str(SCRIPT_DIR / "batch_yt_downloader.py")]
        result = subprocess.run(
            command,
            cwd=str(SCRIPT_DIR),
            env=build_subprocess_env(state),
            check=False,
        )
        try:
            input("\nPress Enter to return to the TUI...")
        except EOFError:
            pass
    if result.returncode == 0:
        return 0, "Run completed successfully."
    return result.returncode, f"Run exited with code {result.returncode}."


def interactive_main(config_path: Path) -> int:
    runtime_name = core.detect_runtime().name
    state, raw_config = load_state(config_path, runtime_name)
    terminal = TerminalController()
    selected_index = 0
    status_message = "Ready."

    terminal.start()
    try:
        while True:
            sys.stdout.write(
                render_screen(
                    state,
                    selected_index,
                    runtime_name,
                    config_path,
                    status_message,
                )
            )
            sys.stdout.flush()
            key = read_key()
            status_message = ""
            lowered = key.lower()

            if key in {"up", "shift_tab"} or lowered == "k":
                selected_index = (selected_index - 1) % len(FIELDS)
                continue
            if key == "down" or lowered == "j":
                selected_index = (selected_index + 1) % len(FIELDS)
                continue
            if key in {"left", "right"} or lowered in {"h", "l"}:
                field = FIELDS[selected_index]
                if field.kind == "choice":
                    direction = -1 if key == "left" or lowered == "h" else 1
                    cycle_choice(field, state, direction)
                    status_message = f"{field.label} set to {state[field.key]}"
                continue
            if key in {"backspace", "delete"}:
                field = FIELDS[selected_index]
                state[field.key] = ""
                state = sanitize_state(state)
                status_message = f"{field.label} cleared."
                continue
            if key == "enter":
                field = FIELDS[selected_index]
                if field.kind == "choice":
                    cycle_choice(field, state, 1)
                    status_message = f"{field.label} set to {state[field.key]}"
                else:
                    edited = prompt_edit(field, runtime_name, state, terminal)
                    if edited is not None:
                        state[field.key] = edited
                        state = sanitize_state(state)
                        status_message = f"{field.label} updated."
                continue

            if lowered == "q" or key == "escape":
                if lowered == "q":
                    return 0
                status_message = "Use q to quit."
                continue
            if key.startswith("escape_seq:"):
                status_message = f"Unknown terminal sequence {key[len('escape_seq:'):]}"
                continue
            if lowered == "s":
                save_state(config_path, runtime_name, state, raw_config)
                raw_config = load_json(config_path)
                status_message = f"Saved {config_path.name}."
                continue
            if lowered == "d":
                state = reset_to_defaults(runtime_name)
                status_message = "Restored defaults for this terminal environment."
                continue
            if lowered == "r":
                _, _, error = resolve_plan(state)
                if error is not None:
                    status_message = f"Fix config first: {error}"
                    continue
                save_state(config_path, runtime_name, state, raw_config)
                raw_config = load_json(config_path)
                _, status_message = run_launcher(state, terminal)
                continue
    finally:
        terminal.stop()


def main() -> int:
    args = parse_args()
    config_path = Path(args.config).expanduser().resolve()
    if args.show_state:
        try:
            runtime_name = core.detect_runtime().name
            state, _ = load_state(config_path, runtime_name)
            print(show_state_payload(config_path, runtime_name, state))
            return 0
        except core.AppError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    try:
        return interactive_main(config_path)
    except core.AppError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
