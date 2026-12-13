"""The engine's operating-system hooks: login protection, the non-overwriting move, the converter, the source tool."""

from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from tests import app_data_isolation  # noqa: F401  (never this PC's real app data)
from luvbox import host, login, media, metadata


class HostHooksTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(host.reset)
        self.root = Path(self.folder.name)

    def test_registered_protector_stores_and_reads_the_login(self):
        calls = []

        def protector(data, *, protect, entropy):
            calls.append((protect, bytes(entropy)))
            return bytes(value ^ 0x5A for value in data)

        host.register(protect_secret=protector)
        with patch("luvbox.login.session_path", return_value=self.root / "session.bin"):
            login.save_auth_token("token-value-1234567890")
            cookies = login.load_session_cookies()

        self.assertEqual([cookie["value"] for cookie in cookies if cookie["name"] == "auth_token"],
                         ["token-value-1234567890"])
        self.assertEqual(calls[0], (True, login._ENTROPY))
        self.assertIn((False, login._ENTROPY), calls)
        self.assertNotIn(b"token-value-1234567890", (self.root / "session.bin").read_bytes())

    def test_registered_mover_replaces_the_default_move(self):
        moved = []
        host.register(move_without_overwrite=lambda source, destination: moved.append((source, destination)))
        source, destination = self.root / "a.part", self.root / "a.jpg"
        source.write_bytes(b"x")

        media.move_without_overwrite(source, destination)

        self.assertEqual(moved, [(source, destination)])
        self.assertTrue(source.exists())

    def test_default_move_still_refuses_to_replace_a_file(self):
        source, destination = self.root / "a.part", self.root / "a.jpg"
        source.write_bytes(b"new")
        destination.write_bytes(b"old")

        with self.assertRaises(OSError):
            media.move_without_overwrite(source, destination)

        self.assertEqual(destination.read_bytes(), b"old")
        self.assertEqual(source.read_bytes(), b"new")

    def test_reset_returns_to_the_built_in_behaviour(self):
        host.register(move_without_overwrite=lambda source, destination: None)
        host.reset()
        source, destination = self.root / "a.part", self.root / "a.jpg"
        source.write_bytes(b"x")

        media.move_without_overwrite(source, destination)

        self.assertFalse(source.exists())
        self.assertEqual(destination.read_bytes(), b"x")

    def test_register_rejects_values_that_cannot_be_called(self):
        with self.assertRaises(TypeError):
            host.register(protect_secret="not callable")
        with self.assertRaises(TypeError):
            host.register(move_without_overwrite=3)


class ConverterHookTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(host.reset)

    def test_registered_converter_is_the_engines_converter(self):
        program = Path(tempfile.gettempdir()) / "converter-from-host"
        host.register(converter=lambda: program)

        self.assertEqual(media.ffmpeg_path(), program)

    def test_a_host_without_a_converter_says_none_and_nothing_else_is_tried(self):
        host.register(converter=lambda: None)

        self.assertIsNone(media.ffmpeg_path())

    def test_reset_returns_to_the_built_in_converter_lookup(self):
        host.register(converter=lambda: Path("elsewhere"))
        host.reset()

        self.assertNotEqual(media.ffmpeg_path(), Path("elsewhere"))

    def test_registering_a_converter_keeps_the_other_hooks(self):
        mover = lambda source, destination: None  # noqa: E731
        host.register(move_without_overwrite=mover)
        host.register(converter=lambda: None)

        self.assertIs(host.file_mover(), mover)


class SourceToolHookTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(host.reset)
        self.calls = []

    def tool(self, arguments, deadline):
        self.calls.append(list(arguments))
        return subprocess.CompletedProcess(arguments, 0, '[{"SourceFile": "x", "XMP-dc:Source": "seen"}]', "")

    def test_a_registered_source_tool_makes_recording_available_without_the_bundled_one(self):
        nowhere = Path(tempfile.gettempdir()) / "no-such-folder" / "tool.exe"
        with patch.object(metadata, "exiftool_path", return_value=nowhere):
            self.assertFalse(metadata.available())
            host.register(source_tool=self.tool)

            self.assertTrue(metadata.available())

    def test_commands_go_to_the_registered_source_tool(self):
        host.register(source_tool=self.tool)

        tags = metadata._read_tags(Path("some file.jpg"), time.monotonic() + 5)

        self.assertEqual(tags["XMP-dc:Source"], "seen")
        self.assertEqual(self.calls[0][-1], "some file.jpg")

    def test_no_helper_program_is_started_for_a_registered_source_tool(self):
        host.register(source_tool=self.tool)

        with patch.object(metadata.subprocess, "Popen", side_effect=AssertionError("started a program")):
            with metadata.persistent():
                metadata._read_tags(Path("some file.jpg"), time.monotonic() + 5)

        self.assertIsNone(metadata._session)

    def test_a_command_with_a_line_break_never_reaches_the_tool(self):
        host.register(source_tool=self.tool)

        with self.assertRaises(ValueError):
            metadata._run(["-XMP-dc:Source=a\nb", "file.jpg"], time.monotonic() + 5)

        self.assertEqual(self.calls, [])

    def test_reset_returns_to_the_bundled_tool(self):
        host.register(source_tool=self.tool)
        host.reset()

        self.assertIsNone(host.source_tool())


if __name__ == "__main__":
    unittest.main()
