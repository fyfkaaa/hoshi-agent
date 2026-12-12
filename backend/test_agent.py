from __future__ import annotations

import threading
import unittest
import sys
import tempfile
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import _fit_history
from code_tools import execute_code_tool
from run_control import RunCancelled, provider_chunks
from config_paths import config_dir, config_file, data_dir
from state_store import load_state, save_state


class AgentControlsTests(unittest.TestCase):
    def test_platform_directories_and_override(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            with patch.dict("os.environ", {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "cfg"),
                                            "XDG_DATA_HOME": str(home / "data")}, clear=True):
                with patch.object(sys, "platform", "linux"):
                    self.assertEqual(config_dir(), home / "cfg" / "hoshi-agent")
                    self.assertEqual(data_dir(), home / "data" / "hoshi-agent")
                with patch.object(sys, "platform", "darwin"):
                    self.assertEqual(config_dir(), home / "Library" / "Application Support" / "hoshi-agent")
                with patch.object(sys, "platform", "win32"), patch.dict(
                    "os.environ", {"APPDATA": str(home / "roaming"), "LOCALAPPDATA": str(home / "local")}
                ):
                    self.assertEqual(config_dir(), home / "roaming" / "hoshi-agent")
                    self.assertEqual(data_dir(), home / "local" / "hoshi-agent")

    def test_legacy_config_migrates_without_deleting_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            legacy = root / "old" / "hoshi" / "providers.json"
            legacy.parent.mkdir(parents=True)
            legacy.write_text('{"providers": []}', encoding="utf-8")
            target = root / "new" / "hoshi-agent" / "providers.json"
            with patch.dict("os.environ", {"HOSHI_CONFIG_DIR": str(root / "new" / "hoshi-agent"),
                                            "XDG_DATA_HOME": str(root / "old")}, clear=True):
                self.assertEqual(config_file("providers.json", "providers.json"), target)
            self.assertEqual(target.read_text(encoding="utf-8"), legacy.read_text(encoding="utf-8"))
            self.assertTrue(legacy.exists())

    def test_state_file_roundtrip(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict("os.environ", {"HOSHI_CONFIG_DIR": temp}):
            save_state({"chats": [{"title": "local"}]})
            self.assertEqual(load_state(), {"chats": [{"title": "local"}]})

    def test_history_budget_keeps_newest_complete_turns(self):
        history = [
            {"role": "user", "text": "old" * 200},
            {"role": "assistant", "text": "answer" * 200},
            {"role": "user", "text": "recent"},
            {"role": "assistant", "text": "reply"},
        ]
        retained, omitted = _fit_history(history, 100)
        self.assertEqual([item["text"] for item in retained], ["recent", "reply"])
        self.assertEqual(omitted, 2)

    def test_history_budget_can_drop_all_messages(self):
        retained, omitted = _fit_history([{"role": "user", "text": "oversized"}], 1)
        self.assertEqual(retained, [])
        self.assertEqual(omitted, 1)

    def test_provider_iteration_stops_promptly_when_cancelled(self):
        entered = threading.Event()
        release = threading.Event()
        cancel = threading.Event()

        def factory():
            def chunks():
                entered.set()
                release.wait()
                yield "late"
            return chunks()

        def consume():
            try:
                list(provider_chunks(factory, cancel))
            except RunCancelled:
                return
            self.fail("Expected cancellation")

        thread = threading.Thread(target=consume)
        thread.start()
        self.assertTrue(entered.wait(1))
        cancel.set()
        thread.join(1)
        release.set()
        self.assertFalse(thread.is_alive())

    def test_cancellation_terminates_child_command(self):
        event = threading.Event()
        thread = threading.Thread(target=lambda: __import__("time").sleep(0.1) or event.set())
        thread.start()
        with self.assertRaises(RunCancelled):
            execute_code_tool("", "run_command", {"command": "sleep 20"}, cancel=event)
        thread.join()


if __name__ == "__main__":
    unittest.main()
