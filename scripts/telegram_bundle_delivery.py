#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path


def include_entry(filename: str, include_source_media: bool) -> bool:
    normalized = filename.strip("/")
    if not normalized or filename.endswith("/"):
        return False
    if include_source_media:
        return True
    return not normalized.lower().endswith("-source.png")


def entry_size(info: zipfile.ZipInfo) -> int:
    return max(info.file_size, info.compress_size, 1) + 1024


def build_part_groups(
    entries: list[zipfile.ZipInfo], max_part_bytes: int
) -> list[list[zipfile.ZipInfo]]:
    if max_part_bytes <= 0:
        raise ValueError("max_part_bytes must be greater than zero")

    groups: list[list[zipfile.ZipInfo]] = []
    current_group: list[zipfile.ZipInfo] = []
    current_size = 0
    for info in entries:
        size = entry_size(info)
        if size > max_part_bytes:
            raise ValueError(f"{info.filename} is too large for a single Telegram part")
        if current_group and current_size + size > max_part_bytes:
            groups.append(current_group)
            current_group = []
            current_size = 0
        current_group.append(info)
        current_size += size

    if current_group:
        groups.append(current_group)

    return groups


def create_delivery_parts(
    source_zip: Path,
    output_dir: Path,
    part_prefix: str,
    max_part_bytes: int,
    include_source_media: bool,
) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(source_zip) as source_archive:
        entries = [
            info
            for info in source_archive.infolist()
            if include_entry(info.filename, include_source_media)
        ]
        if not entries:
            raise ValueError(f"{source_zip} does not contain any deliverable files")

        groups = build_part_groups(entries, max_part_bytes)
        part_paths: list[Path] = []
        total_parts = len(groups)
        width = max(2, len(str(total_parts)))

        for index, group in enumerate(groups, start=1):
            part_path = output_dir / (
                f"{part_prefix}-telegram-part-{index:0{width}d}-of-{total_parts:0{width}d}.zip"
            )
            with zipfile.ZipFile(part_path, "w", compression=zipfile.ZIP_STORED) as output_archive:
                for info in group:
                    output_archive.writestr(info.filename, source_archive.read(info.filename))
            part_paths.append(part_path)

    return part_paths


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-zip", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--part-prefix", required=True)
    parser.add_argument("--max-bytes", type=int, required=True)
    parser.add_argument("--include-source-media", action="store_true")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    part_paths = create_delivery_parts(
        source_zip=Path(args.source_zip),
        output_dir=Path(args.output_dir),
        part_prefix=args.part_prefix,
        max_part_bytes=args.max_bytes,
        include_source_media=args.include_source_media,
    )
    print(
        json.dumps(
            {
                "part_files": [str(path) for path in part_paths],
                "part_count": len(part_paths),
            }
        )
    )


if __name__ == "__main__":
    main()
