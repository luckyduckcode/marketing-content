import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path


def load_bundle_delivery():
    script_path = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "telegram_bundle_delivery.py"
    )
    spec = importlib.util.spec_from_file_location("telegram_bundle_delivery", script_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


bundle_delivery = load_bundle_delivery()


class TelegramBundleDeliveryTests(unittest.TestCase):
    def test_create_delivery_parts_excludes_source_images_by_default(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            source_zip = temp_path / "media.zip"
            with zipfile.ZipFile(source_zip, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("day-1/final-a.png", b"a" * 8)
                archive.writestr("day-1/final-b.mp4", b"b" * 8)
                archive.writestr("day-1/final-c-source.png", b"c" * 8)

            part_paths = bundle_delivery.create_delivery_parts(
                source_zip=source_zip,
                output_dir=temp_path / "parts",
                part_prefix="media",
                max_part_bytes=2050,
                include_source_media=False,
            )

            self.assertEqual(len(part_paths), 2)
            archived_names: list[str] = []
            for path in part_paths:
                with zipfile.ZipFile(path) as archive:
                    archived_names.extend(archive.namelist())

            self.assertEqual(
                archived_names,
                ["day-1/final-a.png", "day-1/final-b.mp4"],
            )

    def test_create_delivery_parts_can_keep_source_images(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            source_zip = temp_path / "media.zip"
            with zipfile.ZipFile(source_zip, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("day-1/final-a.png", b"a" * 8)
                archive.writestr("day-1/final-c-source.png", b"c" * 8)

            part_paths = bundle_delivery.create_delivery_parts(
                source_zip=source_zip,
                output_dir=temp_path / "parts",
                part_prefix="media",
                max_part_bytes=4096,
                include_source_media=True,
            )

            self.assertEqual(len(part_paths), 1)
            with zipfile.ZipFile(part_paths[0]) as archive:
                self.assertEqual(
                    archive.namelist(),
                    ["day-1/final-a.png", "day-1/final-c-source.png"],
                )
