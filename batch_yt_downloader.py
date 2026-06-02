#!/usr/bin/env python3
from __future__ import annotations

import argparse
import functools
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TextIO
from urllib.parse import parse_qsl, urlsplit

DEFAULT_PLAYLIST_URL = "https://www.youtube.com/playlist?list=LL"
DEFAULT_DOWNLOAD_DIR_NAME = "Youtube downloads"
SOUNDCLOUD_DOWNLOAD_DIR_NAME = "SoundCloud downloads"
VALID_COOKIE_MODES = {"auto", "browser", "file", "none"}
VALID_TAG_MODES = {"incremental", "full", "off"}
VALID_AUDIO_QUALITIES = {str(value) for value in range(10)}
VALID_MEDIA_FORMATS = {"mp3", "mp4"}
VALID_PLAYLIST_WRITE_MODES = {"always", "downloads"}
SUPPORTED_BROWSER_NAMES = ("auto", "brave", "chrome", "edge", "firefox", "opera")
URL_RE = re.compile(
    r"https?://[^\s<>'\"]+|"
    r"(?:www\.|m\.|music\.)?youtube\.com/[^\s<>'\"]+|"
    r"(?:www\.)?youtu\.be/[^\s<>'\"]+|"
    r"(?:www\.|on\.)?soundcloud\.com/[^\s<>'\"]+",
    re.IGNORECASE,
)


class AppError(RuntimeError):
    pass


@dataclass(frozen=True)
class RuntimeInfo:
    system: str
    is_docker: bool
    is_wsl: bool

    @property
    def name(self) -> str:
        if self.is_docker:
            return "docker"
        if self.is_wsl:
            return "wsl"
        return self.system.lower()


@dataclass(frozen=True)
class Settings:
    root: Path
    outdir: Path
    archive: Path
    log_dir: Path
    cookies_file: Path
    browser_name: str
    browser_profile: str
    cookies_mode_requested: str
    cookies_mode_resolved: str
    js_runtimes_requested: str
    js_runtimes_resolved: str
    max_duration: int
    concurrent_fragments: int
    playlist_limit: int
    media_format: str
    audio_quality: str
    tag_mode: str
    playlist_url: str
    playlist_dir_name: str
    playlist_write_mode: str
    output_template: str
    target_folder_desc: str
    tagger: Path


def detect_runtime() -> RuntimeInfo:
    system = platform.system()
    release = platform.release().lower()
    is_docker = Path("/.dockerenv").exists() or os.environ.get("container") == "docker"
    is_wsl = not is_docker and system == "Linux" and "microsoft" in release
    return RuntimeInfo(system=system, is_docker=is_docker, is_wsl=is_wsl)


def env_or_default(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def resolve_int(name: str, raw_value: str) -> int:
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise AppError(f"{name} must be an integer, got: {raw_value!r}") from exc
    if value <= 0:
        raise AppError(f"{name} must be greater than 0, got: {value}")
    return value


def resolve_nonnegative_int(name: str, raw_value: str) -> int:
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise AppError(f"{name} must be an integer, got: {raw_value!r}") from exc
    if value < 0:
        raise AppError(f"{name} must be 0 or greater, got: {value}")
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Cross-platform YouTube and SoundCloud audio downloader and tagger."
    )
    parser.add_argument("playlist_url", nargs="?", help="Playlist, video, or track URL")
    parser.add_argument(
        "playlist_dir_name",
        nargs="?",
        help="Optional forced target folder name",
    )
    parser.add_argument(
        "--show-plan",
        action="store_true",
        help="Print resolved runtime/config as JSON and exit",
    )
    parser.add_argument("--root", help="Override workspace root")
    parser.add_argument("--outdir", help="Override downloads directory")
    parser.add_argument("--archive", help="Override archive file path")
    parser.add_argument("--log-dir", dest="log_dir", help="Override logs directory")
    parser.add_argument(
        "--cookies-mode",
        choices=sorted(VALID_COOKIE_MODES),
        help="Auth mode: auto, browser, file, or none",
    )
    parser.add_argument("--cookies-file", help="Path to Netscape-format cookies.txt")
    parser.add_argument("--browser-name", help="Browser name for yt-dlp extraction")
    parser.add_argument("--browser-profile", help="Browser profile name")
    parser.add_argument(
        "--js-runtimes",
        help="yt-dlp JS runtime list, or 'auto' to detect installed runtimes",
    )
    parser.add_argument("--max-duration", help="Skip videos longer than this many seconds")
    parser.add_argument(
        "--concurrent-fragments", help="yt-dlp concurrent fragment download count"
    )
    parser.add_argument(
        "--playlist-limit",
        help="Only scan the first N playlist items; 0 scans the whole playlist",
    )
    parser.add_argument(
        "--playlist-write-mode",
        choices=sorted(VALID_PLAYLIST_WRITE_MODES),
        help="Write the M3U playlist always, or only when downloads occurred",
    )
    parser.add_argument(
        "--tag-mode",
        choices=sorted(VALID_TAG_MODES),
        help="Tag mode: incremental, full, or off",
    )
    parser.add_argument(
        "--audio-quality",
        choices=sorted(VALID_AUDIO_QUALITIES),
        help="Quality level: 0 best through 9 smallest",
    )
    parser.add_argument(
        "--media-format",
        choices=sorted(VALID_MEDIA_FORMATS),
        help="Output media format: mp3 audio or mp4 video",
    )
    parser.add_argument("--tagger", help="Path to tag_album_from_folder.py")
    return parser.parse_args()


def prompt_for_playlist_url(default_url: str) -> str:
    if not sys.stdin.isatty():
        return default_url
    try:
        user_value = input("Enter YouTube/SoundCloud URL [default: Liked videos]: ").strip()
    except EOFError:
        return default_url
    return user_value or default_url


def normalize_playlist_url(raw_value: str) -> str:
    value = (raw_value or "").strip().strip("<>")
    value = value.replace("\u200b", "").replace("\ufeff", "")
    match = URL_RE.search(value)
    if match:
        value = match.group(0).strip().strip("<>")
    value = value.rstrip(".,;")
    while value.endswith(")") and "(" not in value:
        value = value[:-1]
    lowered = value.lower()
    if lowered.startswith(
        (
            "www.",
            "m.",
            "music.",
            "youtube.com/",
            "youtu.be/",
            "soundcloud.com/",
            "on.soundcloud.com/",
        )
    ):
        value = f"https://{value}"
    return value


def normalized_url_host(url: str) -> str:
    url = normalize_playlist_url(url)
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    host = parsed.netloc.lower()
    if "@" in host:
        host = host.rsplit("@", 1)[1]
    return host.split(":", 1)[0]


def is_youtube_url(url: str) -> bool:
    host = normalized_url_host(url)
    return host in {"youtu.be", "www.youtu.be", "youtube.com"} or host.endswith(
        ".youtube.com"
    )


def is_soundcloud_url(url: str) -> bool:
    host = normalized_url_host(url)
    return host in {
        "soundcloud.com",
        "www.soundcloud.com",
        "m.soundcloud.com",
        "on.soundcloud.com",
    } or host.endswith(".soundcloud.com")


def source_name(url: str) -> str:
    if is_soundcloud_url(url):
        return "SoundCloud"
    if is_youtube_url(url):
        return "YouTube"
    return "URL"


def default_download_dir_name(url: str) -> str:
    if is_soundcloud_url(url):
        return SOUNDCLOUD_DOWNLOAD_DIR_NAME
    return DEFAULT_DOWNLOAD_DIR_NAME


def is_single_item_url(url: str) -> bool:
    url = normalize_playlist_url(url)
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False

    host = normalized_url_host(url)
    path = parsed.path.lower().rstrip("/")

    if host in {"youtu.be", "www.youtu.be"} and path not in {"", "/"}:
        return True
    if host == "youtube.com" or host.endswith(".youtube.com"):
        return (
            path == "/watch"
            or path.startswith("/shorts/")
            or path.startswith("/clip/")
            or path.startswith("/embed/")
            or path.startswith("/live/")
        )
    if (
        (host == "soundcloud.com" or host.endswith(".soundcloud.com"))
        and not host.startswith("on.")
    ):
        parts = [part for part in path.split("/") if part]
        return len(parts) >= 2 and parts[1] != "sets"
    return False


def is_liked_videos_url(url: str) -> bool:
    url = normalize_playlist_url(url)
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    if not is_youtube_url(url):
        return False
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    return query.get("list", "").upper() == "LL"


def validate_playlist_dir_name(name: str) -> None:
    if not name.strip():
        raise AppError("PLAYLIST_DIR_NAME may not be blank or whitespace-only")
    if name in {".", ".."}:
        raise AppError("PLAYLIST_DIR_NAME may not be '.' or '..'")
    if any(char in '\\/:*?"<>|' for char in name):
        raise AppError("PLAYLIST_DIR_NAME contains a filesystem-invalid character")


def warn_case_conflict(outdir: Path, requested: str, log) -> None:
    requested_lc = requested.lower()
    if not outdir.exists():
        return
    for existing_dir in outdir.iterdir():
        if not existing_dir.is_dir():
            continue
        existing_name = existing_dir.name
        if existing_name == requested:
            continue
        if existing_name.lower() == requested_lc:
            log(
                f"Warning: existing folder '{existing_name}' differs only by case from "
                f"PLAYLIST_DIR_NAME='{requested}'"
            )
            log(
                "Warning: on mixed Windows/Linux setups this can split one logical "
                "folder into two"
            )
            return


def resolve_runtime_token(token: str) -> str:
    token = token.strip()
    if not token:
        return ""
    if ":" in token:
        return token

    normalized = token.lower()
    if normalized in {"node", "nodejs"}:
        path = shutil.which("node") or shutil.which("nodejs")
        return f"node:{path}" if path else "node"
    if normalized == "deno":
        path = shutil.which("deno")
        return f"deno:{path}" if path else "deno"
    return token


def auto_js_runtimes() -> str:
    resolved: list[str] = []
    for token in ("node", "deno"):
        item = resolve_runtime_token(token)
        if ":" in item and item not in resolved:
            resolved.append(item)
    return ",".join(resolved)


def resolve_js_runtimes(requested: str) -> str:
    if requested in {"", "auto"}:
        return auto_js_runtimes()

    resolved: list[str] = []
    for token in requested.split(","):
        item = resolve_runtime_token(token)
        if item:
            resolved.append(item)
    return ",".join(resolved)


def resolve_cookie_mode(
    requested: str,
    runtime: RuntimeInfo,
    cookies_file: Path,
    browser_name: str,
    playlist_url: str,
) -> str:
    if requested not in VALID_COOKIE_MODES:
        raise AppError(
            f"unsupported COOKIES_MODE={requested} "
            f"(expected: {', '.join(sorted(VALID_COOKIE_MODES))})"
        )

    if requested == "auto":
        if not is_youtube_url(playlist_url):
            return "none"
        if runtime.is_docker:
            return "file" if cookies_file.is_file() else "none"
        if runtime.is_wsl and cookies_file.is_file():
            return "file"
        if runtime.name == "windows":
            if most_recent_browser_profile("firefox") is not None:
                return "browser"
            return "file" if cookies_file.is_file() else "none"
        return "browser"

    if requested == "browser" and runtime.is_docker:
        raise AppError("COOKIES_MODE=browser is not supported in Docker; use file or none")

    if requested == "browser" and runtime.name == "windows" and browser_name != "firefox":
        raise AppError(
            "Browser login on Windows is only supported for Firefox. "
            "Use cookies.txt file or public URL mode for Brave, Chrome, Edge, and Opera."
        )
    if (
        requested == "browser"
        and runtime.name == "windows"
        and browser_name == "firefox"
        and most_recent_browser_profile("firefox") is None
    ):
        raise AppError(
            "Firefox browser login was selected, but no Firefox cookie profile was found. "
            "Log into YouTube in Firefox first, or use cookies.txt file."
        )

    if requested == "file" and not cookies_file.is_file():
        raise AppError(f"COOKIES_FILE not found: {cookies_file}")

    return requested


def browser_root_candidates(browser_name: str) -> list[Path]:
    local_app_data = Path(os.environ.get("LOCALAPPDATA") or "")
    roaming_app_data = Path(os.environ.get("APPDATA") or "")
    if browser_name == "brave":
        return [local_app_data / "BraveSoftware" / "Brave-Browser" / "User Data"]
    if browser_name == "chrome":
        return [local_app_data / "Google" / "Chrome" / "User Data"]
    if browser_name == "edge":
        return [local_app_data / "Microsoft" / "Edge" / "User Data"]
    if browser_name == "firefox":
        return [roaming_app_data / "Mozilla" / "Firefox" / "Profiles"]
    if browser_name == "opera":
        return [
            roaming_app_data / "Opera Software" / "Opera Stable",
            roaming_app_data / "Opera Software" / "Opera GX Stable",
        ]
    return []


def profile_cookie_path(browser_name: str, root: Path, profile: str) -> Path:
    if browser_name == "firefox":
        return root / profile / "cookies.sqlite"
    if browser_name == "opera":
        return root / "Network" / "Cookies"
    return root / profile / "Network" / "Cookies"


def discover_browser_profiles(browser_name: str) -> list[tuple[str, Path]]:
    profiles: list[tuple[str, Path]] = []
    for root in browser_root_candidates(browser_name):
        if not root.exists():
            continue
        if browser_name == "firefox":
            for path in root.iterdir():
                if path.is_dir() and (path / "cookies.sqlite").is_file():
                    profiles.append((path.name, path / "cookies.sqlite"))
        elif browser_name == "opera":
            cookie_path = root / "Network" / "Cookies"
            if cookie_path.is_file():
                profiles.append(("Default", cookie_path))
        else:
            preferred = ["Default"]
            discovered = sorted(
                path.name
                for path in root.iterdir()
                if path.is_dir() and re.fullmatch(r"Profile \d+", path.name)
            )
            for profile in [*preferred, *discovered]:
                cookie_path = profile_cookie_path(browser_name, root, profile)
                if cookie_path.is_file():
                    profiles.append((profile, cookie_path))
    return profiles


def most_recent_browser_profile(browser_name: str) -> tuple[str, Path] | None:
    profiles = discover_browser_profiles(browser_name)
    if not profiles:
        return None
    return max(
        profiles,
        key=lambda item: item[1].stat().st_mtime if item[1].exists() else 0,
    )


def resolve_browser_name(requested: str, runtime: RuntimeInfo) -> str:
    normalized = (requested or "auto").strip().lower()
    if normalized == "mozilla":
        normalized = "firefox"
    if normalized not in SUPPORTED_BROWSER_NAMES:
        normalized = "auto"
    if normalized != "auto":
        return normalized
    if runtime.name != "windows":
        return "brave"

    firefox_profile = most_recent_browser_profile("firefox")
    if firefox_profile is not None:
        return "firefox"

    candidates: list[tuple[str, Path]] = []
    for browser in ("brave", "chrome", "edge", "opera"):
        profile = most_recent_browser_profile(browser)
        if profile is not None:
            candidates.append((browser, profile[1]))
    if not candidates:
        return "brave"
    return max(
        candidates,
        key=lambda item: item[1].stat().st_mtime if item[1].exists() else 0,
    )[0]


def resolve_browser_profile(browser_name: str, requested_profile: str) -> str:
    requested = (requested_profile or "auto").strip()
    if requested and requested.lower() != "auto":
        return requested
    if browser_name == "auto":
        return "auto"
    profile = most_recent_browser_profile(browser_name)
    return profile[0] if profile is not None else "Default"


def resolve_settings(
    args: argparse.Namespace,
    runtime: RuntimeInfo,
    allow_prompt: bool = True,
) -> Settings:
    script_root = Path(__file__).resolve().parent
    root = Path(args.root or env_or_default("ROOT", str(script_root))).expanduser().resolve()
    outdir = Path(args.outdir or env_or_default("OUTDIR", str(root / "downloads"))).expanduser().resolve()
    archive = Path(
        args.archive or env_or_default("ARCHIVE", str(root / "archive.txt"))
    ).expanduser().resolve()
    log_dir = Path(
        args.log_dir or env_or_default("LOG_DIR", str(root / "logs"))
    ).expanduser().resolve()
    cookies_file = Path(
        args.cookies_file or env_or_default("COOKIES_FILE", str(root / "cookies.txt"))
    ).expanduser().resolve()
    browser_name_requested = args.browser_name or env_or_default("BROWSER_NAME", "auto")
    browser_profile_requested = args.browser_profile or env_or_default("BROWSER_PROFILE", "auto")
    browser_name = resolve_browser_name(browser_name_requested, runtime)
    browser_profile = resolve_browser_profile(
        browser_name,
        browser_profile_requested,
    )
    cookies_mode_requested = (
        args.cookies_mode or env_or_default("COOKIES_MODE", "auto")
    ).lower()
    js_runtimes_requested = args.js_runtimes or env_or_default("JS_RUNTIMES", "auto")
    tag_mode = (args.tag_mode or env_or_default("TAG_MODE", "incremental")).lower()
    audio_quality = (
        getattr(args, "audio_quality", None) or env_or_default("AUDIO_QUALITY", "0")
    ).strip()
    media_format = (
        getattr(args, "media_format", None) or env_or_default("MEDIA_FORMAT", "mp3")
    ).strip().lower()
    playlist_write_mode = (
        getattr(args, "playlist_write_mode", None)
        or env_or_default("PLAYLIST_WRITE_MODE", "always")
    ).strip().lower()
    playlist_limit = resolve_nonnegative_int(
        "PLAYLIST_LIMIT",
        getattr(args, "playlist_limit", None) or env_or_default("PLAYLIST_LIMIT", "0"),
    )
    if tag_mode not in VALID_TAG_MODES:
        raise AppError(
            f"unsupported TAG_MODE={tag_mode} "
            f"(expected: {', '.join(sorted(VALID_TAG_MODES))})"
        )
    if audio_quality not in VALID_AUDIO_QUALITIES:
        raise AppError("AUDIO_QUALITY must be a value from 0 (best) to 9 (smallest)")
    if media_format not in VALID_MEDIA_FORMATS:
        raise AppError("MEDIA_FORMAT must be mp3 or mp4")
    if playlist_write_mode not in VALID_PLAYLIST_WRITE_MODES:
        raise AppError("PLAYLIST_WRITE_MODE must be always or downloads")

    playlist_url = normalize_playlist_url(
        args.playlist_url
        or os.environ.get("PLAYLIST_URL")
        or (
            prompt_for_playlist_url(DEFAULT_PLAYLIST_URL)
            if allow_prompt
            else DEFAULT_PLAYLIST_URL
        )
    )
    playlist_dir_name = args.playlist_dir_name or os.environ.get("PLAYLIST_DIR_NAME", "")
    if playlist_dir_name:
        validate_playlist_dir_name(playlist_dir_name)
        output_template = str(outdir / playlist_dir_name / "%(title).200B.%(ext)s")
        target_folder_desc = f"{playlist_dir_name} (forced)"
    else:
        fallback_download_dir = default_download_dir_name(playlist_url)
        output_template = str(
            outdir
            / f"%(playlist_title|{fallback_download_dir})s"
            / "%(title).200B.%(ext)s"
        )
        target_folder_desc = f"playlist title / {fallback_download_dir}"

    js_runtimes_resolved = resolve_js_runtimes(js_runtimes_requested)
    cookies_mode_resolved = resolve_cookie_mode(
        cookies_mode_requested, runtime, cookies_file, browser_name, playlist_url
    )
    if (
        runtime.name == "windows"
        and cookies_mode_requested == "auto"
        and cookies_mode_resolved == "browser"
    ):
        browser_name = "firefox"
        profile_for_auto = (
            browser_profile_requested
            if (browser_name_requested or "").strip().lower() in {"firefox", "mozilla"}
            else "auto"
        )
        if profile_for_auto.strip().lower() != "auto" and not any(
            profile == profile_for_auto
            for profile, _cookie_path in discover_browser_profiles("firefox")
        ):
            profile_for_auto = "auto"
        browser_profile = resolve_browser_profile(browser_name, profile_for_auto)
    tagger = Path(
        args.tagger or env_or_default("TAGGER", str(root / "tag_album_from_folder.py"))
    ).expanduser().resolve()

    return Settings(
        root=root,
        outdir=outdir,
        archive=archive,
        log_dir=log_dir,
        cookies_file=cookies_file,
        browser_name=browser_name,
        browser_profile=browser_profile,
        cookies_mode_requested=cookies_mode_requested,
        cookies_mode_resolved=cookies_mode_resolved,
        js_runtimes_requested=js_runtimes_requested,
        js_runtimes_resolved=js_runtimes_resolved,
        max_duration=resolve_int("MAX_DURATION", args.max_duration or env_or_default("MAX_DURATION", "14400")),
        concurrent_fragments=resolve_int(
            "CONCURRENT_FRAGMENTS",
            args.concurrent_fragments or env_or_default("CONCURRENT_FRAGMENTS", "3"),
        ),
        playlist_limit=playlist_limit,
        media_format=media_format,
        audio_quality=audio_quality,
        tag_mode=tag_mode,
        playlist_url=playlist_url,
        playlist_dir_name=playlist_dir_name,
        playlist_write_mode=playlist_write_mode,
        output_template=output_template,
        target_folder_desc=target_folder_desc,
        tagger=tagger,
    )


def plan_as_json(settings: Settings, runtime: RuntimeInfo) -> str:
    payload = {
        "runtime": {
            "system": runtime.system,
            "name": runtime.name,
            "is_docker": runtime.is_docker,
            "is_wsl": runtime.is_wsl,
        },
        "settings": {
            "root": str(settings.root),
            "outdir": str(settings.outdir),
            "archive": str(settings.archive),
            "log_dir": str(settings.log_dir),
            "cookies_file": str(settings.cookies_file),
            "browser_name": settings.browser_name,
            "browser_profile": settings.browser_profile,
            "cookies_mode_requested": settings.cookies_mode_requested,
            "cookies_mode_resolved": settings.cookies_mode_resolved,
            "js_runtimes_requested": settings.js_runtimes_requested,
            "js_runtimes_resolved": settings.js_runtimes_resolved,
            "max_duration": settings.max_duration,
            "concurrent_fragments": settings.concurrent_fragments,
            "playlist_limit": settings.playlist_limit,
            "media_format": settings.media_format,
            "audio_quality": settings.audio_quality,
            "tag_mode": settings.tag_mode,
            "playlist_url": settings.playlist_url,
            "playlist_dir_name": settings.playlist_dir_name,
            "playlist_write_mode": settings.playlist_write_mode,
            "target_folder_desc": settings.target_folder_desc,
            "tagger": str(settings.tagger),
        },
    }
    return json.dumps(payload, indent=2)


def require_command(name: str) -> None:
    if shutil.which(name) is None:
        raise AppError(f"{name} not installed or not on PATH")


def yt_dlp_supports_option(option: str) -> bool:
    return option in yt_dlp_help_text()


@functools.lru_cache(maxsize=1)
def yt_dlp_help_text() -> str:
    result = subprocess.run(
        [*yt_dlp_command(), "--help"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return result.stdout


def yt_dlp_command() -> list[str]:
    return command_from_json_env("YTDLP_COMMAND_JSON") or ["yt-dlp"]


def playlist_limit_args(settings: Settings) -> list[str]:
    if settings.playlist_limit <= 0 or is_single_item_url(settings.playlist_url):
        return []
    return ["--playlist-items", f"1:{settings.playlist_limit}"]


def run_and_tee(
    command: list[str],
    log_handle: TextIO,
    cwd: Path,
    captured_lines: list[str] | None = None,
) -> int:
    process = subprocess.Popen(
        command,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=force_utf8_env(os.environ.copy()),
    )
    assert process.stdout is not None
    for line in process.stdout:
        if captured_lines is not None:
            captured_lines.append(line)
        write_stdout_utf8(line)
        log_handle.write(line)
        log_handle.flush()
    return process.wait()


def output_mentions_browser_cookie_problem(lines: list[str]) -> bool:
    text = "".join(lines).lower()
    phrases = (
        "could not copy chrome cookie database",
        "could not copy chromium cookie database",
        "could not read the browser cookie database",
        "could not open chromium cookie database",
        "browser cookie database",
        "cookie database is locked",
        "database is locked",
        "unable to open database file",
        "cookies-from-browser",
    )
    return any(phrase in text for phrase in phrases)


def log_browser_cookie_failure(settings: Settings, log) -> None:
    browser = f"{settings.browser_name}:{settings.browser_profile}"
    log(
        "Browser login cookies could not be read. The selected browser may still be "
        f"locking its cookie database ({browser})."
    )
    log(
        "Close every window/process for that browser and retry, switch to another "
        "logged-in browser, or choose a cookies.txt export."
    )
    if is_liked_videos_url(settings.playlist_url):
        log("Liked videos (list=LL) is private, so this URL cannot work without valid login cookies.")


@dataclass
class YtDlpRunReport:
    archived: int = 0
    skipped_by_filter: int = 0
    unavailable: list[str] | None = None

    def __post_init__(self) -> None:
        if self.unavailable is None:
            self.unavailable = []


def nonblank_line_count(path: Path) -> int:
    if not path.is_file():
        return 0
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        return sum(1 for line in handle if line.strip())


def parse_yt_dlp_run_report(lines: list[str]) -> YtDlpRunReport:
    report = YtDlpRunReport()
    seen_unavailable: set[str] = set()
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if "has already been recorded in the archive" in line:
            report.archived += 1
        if "does not pass filter" in line:
            report.skipped_by_filter += 1
        if line.startswith("ERROR: [youtube]"):
            item = line.removeprefix("ERROR: [youtube]").strip()
            if item and item not in seen_unavailable:
                seen_unavailable.add(item)
                report.unavailable.append(item)
    return report


ARCHIVED_VIDEO_PATTERN = re.compile(
    r"^\[download\]\s+([A-Za-z0-9_-]{11}): .*has already been recorded"
)


def parse_playlist_order(lines: list[str]) -> list[str]:
    order: list[str] = []
    seen: set[str] = set()
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        match = ARCHIVED_VIDEO_PATTERN.search(line)
        if match is None:
            match = re.search(r"watch\?v=([A-Za-z0-9_-]{11})", line)
        if match is None:
            continue

        video_id = match.group(1)
        if video_id in seen:
            continue
        seen.add(video_id)
        order.append(video_id)
    return order


def canonical_soundcloud_url(value: str) -> str | None:
    match = URL_RE.search(value)
    if match is None:
        return None
    url = normalize_playlist_url(match.group(0))
    if not is_soundcloud_url(url):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    path = parsed.path.rstrip("/")
    if not path:
        return None
    return f"{parsed.scheme.lower()}://{normalized_url_host(url)}{path}"


def unique_playlist_keys(lines: list[str], settings: Settings) -> list[str]:
    order: list[str] = []
    seen: set[str] = set()
    for raw_line in lines:
        value = raw_line.strip()
        if is_soundcloud_url(settings.playlist_url):
            key = canonical_soundcloud_url(value)
        else:
            key = value if re.fullmatch(r"[A-Za-z0-9_-]{11}", value) else None
        if not key or key in seen:
            continue
        seen.add(key)
        order.append(key)
    return order


def fetch_current_playlist_order(
    settings: Settings,
    cookie_args: list[str],
    js_runtimes_supported: bool,
    remote_components_supported: bool,
    log,
) -> list[str]:
    if settings.media_format != "mp3":
        return []

    cmd = [
        *yt_dlp_command(),
        *cookie_args,
        "--ignore-errors",
        "--no-abort-on-error",
        *playlist_limit_args(settings),
        "--flat-playlist",
        "--print",
        "%(webpage_url)s" if is_soundcloud_url(settings.playlist_url) else "%(id)s",
    ]
    if is_single_item_url(settings.playlist_url):
        cmd.append("--no-playlist")
    if settings.js_runtimes_resolved and remote_components_supported:
        cmd.extend(["--remote-components", "ejs:github"])
    if settings.js_runtimes_resolved and js_runtimes_supported:
        cmd.extend(["--js-runtimes", settings.js_runtimes_resolved])
    cmd.append(settings.playlist_url)

    log("Refreshing playlist order for M3U file")
    result = subprocess.run(
        cmd,
        cwd=str(settings.root),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=force_utf8_env(os.environ.copy()),
        check=False,
    )
    lines = result.stdout.splitlines()
    order = unique_playlist_keys(lines, settings)
    if result.returncode != 0:
        log(
            f"Warning: could not refresh playlist order with yt-dlp "
            f"(exit {result.returncode}); falling back to download log"
        )
        return []
    if not order:
        log("Warning: yt-dlp returned no playlist order; falling back to download log")
        return []
    log(f"Playlist order refreshed: {len(order)} items")
    return order


def media_key_from_metadata(path: Path, settings: Settings) -> str | None:
    if path.suffix.lower() != ".mp3":
        return None
    try:
        from mutagen.id3 import ID3
    except ImportError:
        return None
    try:
        tags = ID3(str(path))
    except Exception:
        return None

    values: list[str] = []
    for frame in tags.values():
        frame_id = getattr(frame, "FrameID", "")
        desc = str(getattr(frame, "desc", "")).lower()
        if frame_id.startswith("WO"):
            values.append(str(getattr(frame, "url", "")))
        elif desc in {"purl", "comment"}:
            values.extend(str(value) for value in getattr(frame, "text", []) or [])

    for value in values:
        if is_soundcloud_url(settings.playlist_url):
            key = canonical_soundcloud_url(value)
            if key:
                return key
        match = re.search(r"watch\?v=([A-Za-z0-9_-]{11})", value)
        if match:
            return match.group(1)
        match = re.search(r"youtu\.be/([A-Za-z0-9_-]{11})", value)
        if match:
            return match.group(1)
    return None


def playlist_order_file_path(settings: Settings) -> Path:
    if is_liked_videos_url(settings.playlist_url):
        name = "YouTube liked order.m3u8"
    else:
        name = f"{source_name(settings.playlist_url)} order.m3u8"
    if settings.playlist_dir_name:
        return settings.outdir / settings.playlist_dir_name / name
    return settings.outdir / name


def read_existing_playlist_paths(path: Path) -> list[Path]:
    if not path.is_file():
        return []

    paths: list[Path] = []
    seen: set[Path] = set()
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        candidate = Path(line)
        if not candidate.is_absolute():
            candidate = (path.parent / candidate).resolve()
        else:
            candidate = candidate.resolve()
        if candidate.suffix.lower() != ".mp3" or candidate in seen:
            continue
        seen.add(candidate)
        paths.append(candidate)
    return paths


def write_playlist_order_file(
    settings: Settings,
    playlist_order: list[str],
    log,
) -> None:
    if settings.media_format != "mp3":
        return

    output_path = playlist_order_file_path(settings)
    search_root = output_path.parent if output_path.parent.exists() else settings.outdir
    id_to_path: dict[str, Path] = {}
    local_mp3s = sorted(
        search_root.rglob("*.mp3"),
        key=lambda path: path.stat().st_mtime if path.exists() else 0,
        reverse=True,
    )
    for mp3 in local_mp3s:
        video_id = media_key_from_metadata(mp3, settings)
        if video_id and video_id not in id_to_path:
            id_to_path[video_id] = mp3

    ordered_paths: list[Path] = []
    seen_paths: set[Path] = set()
    for video_id in playlist_order:
        path = id_to_path.get(video_id)
        if path is None or path in seen_paths:
            continue
        seen_paths.add(path)
        ordered_paths.append(path)

    if settings.playlist_limit > 0:
        for path in read_existing_playlist_paths(output_path):
            if path.is_file() and path not in seen_paths:
                seen_paths.add(path)
                ordered_paths.append(path)
        for path in local_mp3s:
            path = path.resolve()
            if path not in seen_paths:
                seen_paths.add(path)
                ordered_paths.append(path)

    if not ordered_paths:
        return

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write("#EXTM3U\n")
        for path in ordered_paths:
            try:
                relative = path.relative_to(output_path.parent)
            except ValueError:
                relative = path
            handle.write(f"#EXTINF:-1,{path.stem}\n")
            handle.write(str(relative).replace("\\", "/") + "\n")
    log(f"Playlist order file: {output_path} ({len(ordered_paths)} entries)")


def should_refresh_playlist_order(settings: Settings, downloaded_count: int) -> bool:
    return settings.playlist_write_mode == "always" or downloaded_count > 0


def maybe_write_playlist_order_file(
    settings: Settings,
    playlist_order: list[str],
    downloaded_count: int,
    log,
) -> None:
    if settings.playlist_write_mode == "downloads" and downloaded_count <= 0:
        log("Playlist order file skipped: no new downloads")
        return
    write_playlist_order_file(settings, playlist_order, log)


def parse_tagger_failure_count(lines: list[str]) -> int:
    for raw_line in reversed(lines):
        match = re.search(r"failed\s+(\d+)\s+files?", raw_line, flags=re.IGNORECASE)
        if match:
            return int(match.group(1))
    return 0


def write_unavailable_report(path: Path, unavailable: list[str]) -> None:
    path.write_text(
        "\n".join(unavailable) + ("\n" if unavailable else ""),
        encoding="utf-8",
    )


def log_run_summary(
    downloaded_count: int,
    report: YtDlpRunReport,
    tagging_failures: int,
    unavailable_report: Path,
    log,
) -> None:
    log("Run summary:")
    log(f"  Downloaded: {downloaded_count}")
    log(f"  Already archived: {report.archived}")
    log(f"  Unavailable/private/removed: {len(report.unavailable or [])}")
    log(f"  Skipped by filter: {report.skipped_by_filter}")
    log(f"  Tagging failures: {tagging_failures}")
    if report.unavailable:
        log(f"  Unavailable report: {unavailable_report}")
    else:
        log("  Unavailable report: none")


def browser_cookie_export_error_summary(raw_error: str) -> str:
    text = raw_error.lower()
    if "app-bound" in text or "v20" in text:
        return (
            "The selected Chromium browser stores these cookies with v20 App-Bound "
            "encryption. External tools cannot decrypt them. Use a cookies.txt export, "
            "or use Firefox/another browser profile that has the same YouTube login."
        )
    if "failed to decrypt with dpapi" in text:
        return (
            "Windows DPAPI refused to decrypt the selected browser cookies for this "
            "process. Use a cookies.txt export, or try another logged-in browser/profile."
        )
    return raw_error.strip() or "Browser login cookies could not be exported."


def write_stdout_utf8(text: str) -> None:
    try:
        sys.stdout.buffer.write(text.encode("utf-8", errors="replace"))
        sys.stdout.buffer.flush()
    except AttributeError:
        print(text.encode("ascii", errors="replace").decode("ascii"), end="")


def force_utf8_env(env: dict[str, str]) -> dict[str, str]:
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def command_from_json_env(name: str) -> list[str] | None:
    raw_value = os.environ.get(name)
    if raw_value in (None, ""):
        return None
    try:
        payload = json.loads(raw_value)
    except json.JSONDecodeError as exc:
        raise AppError(f"{name} must be a JSON array of command arguments") from exc
    if not isinstance(payload, list) or not payload:
        raise AppError(f"{name} must be a non-empty JSON array")
    if not all(isinstance(item, str) and item for item in payload):
        raise AppError(f"{name} must only contain non-empty strings")
    return payload


def build_cookie_args(settings: Settings) -> tuple[list[str], str]:
    mode = settings.cookies_mode_resolved
    if mode == "none":
        return [], "disabled"
    if mode == "file":
        return ["--cookies", str(settings.cookies_file)], f"file {settings.cookies_file}"
    if mode == "browser":
        spec = f"{settings.browser_name}:{settings.browser_profile}"
        return ["--cookies-from-browser", spec], f"browser {spec}"
    raise AppError(f"Unexpected resolved cookie mode: {mode}")


def build_format_args(settings: Settings) -> tuple[list[str], str]:
    if settings.media_format == "mp3":
        mp3_quality_desc = {
            "0": "Best ~245 kbps",
            "2": "High ~190 kbps",
            "5": "Balanced ~130 kbps",
            "9": "Small ~65 kbps",
        }.get(settings.audio_quality, f"Quality {settings.audio_quality}")
        return [
            "-f",
            "bestaudio/best",
            "--extract-audio",
            "--audio-format",
            "mp3",
            "--audio-quality",
            settings.audio_quality,
            "--convert-thumbnails",
            "jpg",
            "--embed-thumbnail",
        ], mp3_quality_desc

    height_by_quality = {
        "0": None,
        "1": None,
        "2": 1080,
        "3": 1080,
        "4": 720,
        "5": 720,
        "6": 720,
        "7": 480,
        "8": 480,
        "9": 480,
    }
    max_height = height_by_quality.get(settings.audio_quality)
    if max_height is None:
        selector = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
        desc = "Best available"
    else:
        selector = (
            f"bestvideo[ext=mp4][height<={max_height}]+bestaudio[ext=m4a]/"
            f"best[ext=mp4][height<={max_height}]/best[height<={max_height}]"
        )
        label_by_height = {
            1080: "Best ~1080p",
            720: "Good ~720p",
            480: "Small ~480p",
        }
        desc = label_by_height.get(max_height, f"Up to {max_height}p")
    return [
        "-f",
        selector,
        "--merge-output-format",
        "mp4",
    ], desc


def run_tagger(
    settings: Settings,
    downloaded_list: Path,
    log_handle: TextIO,
    log,
) -> int:
    if settings.media_format != "mp3":
        log("Tagging skipped: MP4 mode")
        return 0

    if settings.tag_mode == "off":
        log("Tagging skipped: TAG_MODE=off")
        return 0

    tagger_launcher = command_from_json_env("TAGGER_COMMAND_JSON")
    if tagger_launcher is None and not settings.tagger.is_file():
        log(f"Warning: tagger not found: {settings.tagger}")
        return 0

    tagger_cmd = tagger_launcher or [sys.executable, str(settings.tagger)]
    tagger_cmd.extend([str(settings.outdir), "--prefix", ""])
    if settings.tag_mode == "incremental":
        if downloaded_list.stat().st_size == 0:
            log("Tagging skipped: no new downloads in this run")
            return 0
        new_count = sum(1 for _ in downloaded_list.open("r", encoding="utf-8"))
        log(
            "Tagging MP3s: Album = folder name; remove playlist numbering "
            f"(new downloads only: {new_count})"
        )
        tagger_cmd.extend(["--from-file", str(downloaded_list)])
    else:
        log("Tagging MP3s: Album = folder name; remove playlist numbering (full library pass)")

    tagger_output: list[str] = []
    rc = run_and_tee(
        tagger_cmd,
        log_handle=log_handle,
        cwd=settings.root,
        captured_lines=tagger_output,
    )
    if rc != 0:
        log("Warning: tagging step failed (download ok)")
    return parse_tagger_failure_count(tagger_output)


def main() -> int:
    args = parse_args()
    runtime = detect_runtime()

    try:
        settings = resolve_settings(args, runtime, allow_prompt=not args.show_plan)
    except AppError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.show_plan:
        print(plan_as_json(settings, runtime))
        return 0

    settings.outdir.mkdir(parents=True, exist_ok=True)
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    settings.archive.parent.mkdir(parents=True, exist_ok=True)
    settings.archive.touch(exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_file = settings.log_dir / f"run-{timestamp}.log"
    downloaded_list = settings.log_dir / f"run-{timestamp}.downloaded.txt"
    unavailable_report = settings.log_dir / f"run-{timestamp}.unavailable.txt"
    downloaded_list.write_text("", encoding="utf-8")
    unavailable_report.write_text("", encoding="utf-8")

    with log_file.open("a", encoding="utf-8") as log_handle:
        def log(message: str) -> None:
            line = f"[{datetime.now():%H:%M:%S}] {message}"
            print(line, flush=True)
            log_handle.write(line + "\n")
            log_handle.flush()

        try:
            if command_from_json_env("YTDLP_COMMAND_JSON") is None:
                require_command("yt-dlp")
            require_command("ffmpeg")
            if settings.playlist_dir_name:
                warn_case_conflict(settings.outdir, settings.playlist_dir_name, log)

            cookie_args, cookie_desc = build_cookie_args(settings)
            cookie_export_error = os.environ.get("BATCHYT_COOKIE_EXPORT_ERROR", "").strip()
            cookie_export_required = os.environ.get("BATCHYT_COOKIE_EXPORT_REQUIRED") == "1"
            if cookie_export_error:
                log("Error: Browser login cookies could not be exported.")
                log(browser_cookie_export_error_summary(cookie_export_error))
                if cookie_export_required or is_liked_videos_url(settings.playlist_url):
                    return 1
                log("Continuing without browser cookies because this may be a public URL.")
            if settings.cookies_mode_resolved == "none" and is_liked_videos_url(settings.playlist_url):
                log(
                    "Error: YouTube Liked videos is private and needs browser login or a cookies.txt file."
                )
                log(
                    "Close your logged-in browser before running, choose another logged-in browser, "
                    "or use a cookies.txt export."
                )
                return 1

            log(f"Runtime: {runtime.name}")
            log(f"Downloading from: {settings.playlist_url}")
            log(f"Output: {settings.outdir}")
            log(f"Archive: {settings.archive}")
            log(f"Target folder: {settings.target_folder_desc}")
            format_args, format_desc = build_format_args(settings)
            log(f"Format: {settings.media_format.upper()}")
            log(f"Quality: {format_desc}")
            if settings.playlist_limit > 0 and not is_single_item_url(settings.playlist_url):
                log(f"Playlist scan: first {settings.playlist_limit} items only")
            else:
                log("Playlist scan: full playlist")
            if settings.playlist_write_mode == "downloads":
                log("Playlist file: rebuild only after new downloads")
            else:
                log("Playlist file: rebuild every run")
            log(f"Tag mode: {settings.tag_mode}")
            log(
                "yt-dlp runner: bundled/private command"
                if command_from_json_env("YTDLP_COMMAND_JSON") is not None
                else "yt-dlp runner: system executable"
            )
            log(f"yt-dlp command: {' '.join(yt_dlp_command())}")
            js_runtimes_supported = yt_dlp_supports_option("--js-runtimes")
            remote_components_supported = yt_dlp_supports_option("--remote-components")
            if settings.js_runtimes_resolved and js_runtimes_supported:
                log(f"JS runtimes: {settings.js_runtimes_resolved}")
            elif settings.js_runtimes_resolved:
                log("JS runtimes: installed yt-dlp does not support --js-runtimes")
            else:
                log("JS runtimes: none detected")
            if settings.js_runtimes_resolved and remote_components_supported:
                log("EJS fallback: github release assets allowed")
            log(f"Cookies: {cookie_desc}")
            log("")

            yt_dlp_cmd = [
                *yt_dlp_command(),
                *cookie_args,
                "--download-archive",
                str(settings.archive),
                "--ignore-errors",
                "--no-abort-on-error",
                "--retries",
                "5",
                "--fragment-retries",
                "5",
                "--concurrent-fragments",
                str(settings.concurrent_fragments),
                *playlist_limit_args(settings),
                "--match-filter",
                f"duration < {settings.max_duration}",
                *format_args,
                "--add-metadata",
                "--print-to-file",
                "after_move:filepath",
                str(downloaded_list),
                "-o",
                settings.output_template,
            ]
            if is_single_item_url(settings.playlist_url):
                log("Playlist handling: single-item URL detected; --no-playlist enabled")
                yt_dlp_cmd.append("--no-playlist")
            if settings.js_runtimes_resolved and remote_components_supported:
                yt_dlp_cmd.extend(["--remote-components", "ejs:github"])
            if settings.js_runtimes_resolved and js_runtimes_supported:
                yt_dlp_cmd.extend(["--js-runtimes", settings.js_runtimes_resolved])
            yt_dlp_cmd.extend(["--progress", "--newline", settings.playlist_url])

            yt_dlp_output: list[str] = []
            rc = run_and_tee(
                yt_dlp_cmd,
                log_handle=log_handle,
                cwd=settings.root,
                captured_lines=yt_dlp_output,
            )
            yt_dlp_report = parse_yt_dlp_run_report(yt_dlp_output)
            write_unavailable_report(unavailable_report, yt_dlp_report.unavailable or [])
            downloaded_count = nonblank_line_count(downloaded_list)
            playlist_order: list[str] = []
            if should_refresh_playlist_order(settings, downloaded_count):
                playlist_order = fetch_current_playlist_order(
                    settings,
                    cookie_args,
                    js_runtimes_supported,
                    remote_components_supported,
                    log,
                )
                if not playlist_order:
                    playlist_order = parse_playlist_order(yt_dlp_output)
            else:
                log("Playlist order refresh skipped: no new downloads")
            if rc != 0 and downloaded_list.stat().st_size == 0:
                if output_mentions_browser_cookie_problem(yt_dlp_output):
                    log_browser_cookie_failure(settings, log)
                maybe_write_playlist_order_file(
                    settings,
                    playlist_order,
                    downloaded_count,
                    log,
                )
                log_run_summary(
                    downloaded_count,
                    yt_dlp_report,
                    0,
                    unavailable_report,
                    log,
                )
                if playlist_order or yt_dlp_report.archived:
                    log("Done with warnings. yt-dlp reported unavailable items; tagging skipped because there were no new downloads.")
                    log(f"Log: {log_file}")
                    return 0
                log("Error: yt-dlp exited non-zero before reaching downloadable items; skipping tagging")
                return rc
            if rc != 0:
                log(
                    f"Warning: yt-dlp exited with code {rc}; continuing to tagging for "
                    "successfully downloaded files"
            )

            tagging_failures = run_tagger(settings, downloaded_list, log_handle, log)
            maybe_write_playlist_order_file(settings, playlist_order, downloaded_count, log)
            log_run_summary(
                downloaded_count,
                yt_dlp_report,
                tagging_failures,
                unavailable_report,
                log,
            )
            if rc != 0:
                log(f"Done with warnings. Log: {log_file}")
                return 0
            log(f"Done. Log: {log_file}")
            return 0
        except AppError as exc:
            log(f"Error: {exc}")
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
