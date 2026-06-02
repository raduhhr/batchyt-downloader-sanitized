#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path
from typing import Iterator

from mutagen import MutagenError
from mutagen.easyid3 import EasyID3
from mutagen.id3 import ID3, ID3NoHeaderError

ERROR_DETAIL_LIMIT = 20
ALBUM_NAME_OVERRIDES = {
    "liked videos": "untz untz",
}
SEQUENCE_TAGS = ("tracknumber", "discnumber")

def set_album(mp3_path: Path, album: str, prefix: str = "") -> bool:
    # Add an ID3 header if missing
    try:
        tags = EasyID3(str(mp3_path))
    except ID3NoHeaderError:
        tags = EasyID3()
        tags.save(str(mp3_path), v2_version=3)
        tags = EasyID3(str(mp3_path))

    desired = f"{prefix}{album}" if prefix else album
    current = (tags.get("album") or [""])[0]
    changed = False
    needs_v23 = False
    try:
        needs_v23 = ID3(str(mp3_path)).version[:2] != (2, 3)
    except ID3NoHeaderError:
        needs_v23 = True

    if current != desired:
        tags["album"] = desired
        changed = True

    for key in SEQUENCE_TAGS:
        if tags.get(key):
            del tags[key]
            changed = True

    if changed or needs_v23:
        tags.save(v2_version=3)
        return True
    return False


def resolve_album_name(folder_name: str) -> str:
    return ALBUM_NAME_OVERRIDES.get(folder_name.casefold(), folder_name)

def iter_targets(root: Path, from_file: Path | None) -> Iterator[Path]:
    if from_file is None:
        yield from root.rglob("*.mp3")
        return

    seen = set()
    with from_file.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            candidate_raw = raw_line.strip()
            if not candidate_raw:
                continue

            candidate = Path(candidate_raw).expanduser()
            if not candidate.is_absolute():
                candidate = (root / candidate).resolve()
            else:
                candidate = candidate.resolve()

            if candidate.suffix.lower() != ".mp3" or not candidate.is_file():
                continue

            try:
                candidate.relative_to(root)
            except ValueError:
                continue

            if candidate in seen:
                continue

            seen.add(candidate)
            yield candidate

def main():
    parser = argparse.ArgumentParser(
        description="Set MP3 album tags to match their parent folder and remove playlist numbering."
    )
    parser.add_argument("root_dir", help="Root folder containing MP3 files")
    parser.add_argument(
        "legacy_prefix",
        nargs="?",
        help="Backward-compatible positional prefix override",
    )
    parser.add_argument(
        "--prefix",
        dest="prefix",
        help="Album tag prefix. Defaults to the legacy [PL] prefix when omitted.",
    )
    parser.add_argument(
        "--from-file",
        dest="from_file",
        help="Only process MP3 paths listed in this file",
    )
    args = parser.parse_args()

    root = Path(args.root_dir).expanduser().resolve()
    prefix = (
        args.prefix
        if args.prefix is not None
        else (args.legacy_prefix if args.legacy_prefix is not None else "[PL] ")
    )

    if not root.exists():
        print(f"Root not found: {root}")
        sys.exit(1)
    if not root.is_dir():
        print(f"Root is not a directory: {root}")
        sys.exit(1)

    from_file = Path(args.from_file).expanduser().resolve() if args.from_file else None
    if from_file is not None and not from_file.exists():
        print(f"Path list not found: {from_file}")
        sys.exit(1)
    if from_file is not None and not from_file.is_file():
        print(f"Path list is not a file: {from_file}")
        sys.exit(1)

    changed = 0
    total = 0
    failed = 0
    error_details: list[str] = []

    # folder name -> album tag
    for mp3 in iter_targets(root, from_file):
        total += 1
        album = resolve_album_name(mp3.parent.name)
        try:
            if set_album(mp3, album=album, prefix=prefix):
                changed += 1
        except (MutagenError, OSError, ValueError) as exc:
            failed += 1
            if len(error_details) < ERROR_DETAIL_LIMIT:
                error_details.append(f"{mp3}: {exc}")

    for detail in error_details:
        print(f"Failed tagging {detail}", file=sys.stderr)
    if failed > len(error_details):
        print(
            f"Failed tagging {failed - len(error_details)} additional files.",
            file=sys.stderr,
        )

    print(f"Processed {total} files, updated {changed} tags, failed {failed} files.")
    sys.exit(1 if failed else 0)

if __name__ == "__main__":
    main()
