import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp_config import load_mcp, resolve
from mcp_gate import check, sdk_hook

HERE = Path(__file__).resolve().parent
SERVERS = {"obd": {"read_tools": ["read_*", "get_*"], "config": {}},
           "docs": {"read_tools": ["*"], "config": {}}}
WRITER = {"servers": ["obd"], "write": True}
READER = {"servers": ["obd", "docs"], "write": False}


class CheckTest(unittest.TestCase):
    def test_reads_allowed(self):
        self.assertIsNone(check("mechanic", "mcp__obd__read_dtc", WRITER, SERVERS, False))
        self.assertIsNone(check("fact-checker", "mcp__obd__get_live_data", READER, SERVERS, False))
        self.assertIsNone(check("fact-checker", "mcp__docs__search", READER, SERVERS, False))

    def test_writes_need_allow_write_and_mcp_write(self):
        tool = "mcp__obd__clear_dtc"
        self.assertIn("--allow-write", check("mechanic", tool, WRITER, SERVERS, False))
        self.assertIsNone(check("mechanic", tool, WRITER, SERVERS, True))
        self.assertIn("read-only", check("fact-checker", tool, READER, SERVERS, True))

    def test_unlisted_server_and_session_denied(self):
        self.assertIsNotNone(check("mechanic", "mcp__docs__search", WRITER, SERVERS, True))
        self.assertIsNotNone(check(None, "mcp__obd__read_dtc", None, SERVERS, True))

    def test_other_tools_untouched(self):
        self.assertIsNone(check("mechanic", "Write", WRITER, SERVERS, False))
        self.assertIsNone(check("mechanic", "mcp__other__post_message", WRITER, SERVERS, False))

    def test_sdk_hook(self):
        hook = sdk_hook({"mechanic": WRITER}, SERVERS, allow_write=False)
        def run(tool):
            return asyncio.run(hook({"tool_name": tool, "agent_type": "mechanic"}, "id", None))
        self.assertEqual(run("mcp__obd__read_freeze_frame"), {})
        self.assertEqual(run("mcp__obd__run_actuator_test")["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_command_hook_fails_closed(self):
        payload = json.dumps({"tool_name": "mcp__obd__read_dtc"})
        out = subprocess.run([sys.executable, str(HERE / "mcp_gate.py"), "no-such-agent"], input=payload,
                             text=True, capture_output=True)
        self.assertEqual(out.returncode, 2)


class ConfigTest(unittest.TestCase):
    def test_rejects_bad_files(self):
        bad = ["servers: {Meta__Ads: {read_tools: ['*'], config: {type: http, url: x}}}",
               "servers: {meta: {read_tools: [], config: {type: http, url: x}}}",
               "servers: {meta: {read_tools: ['*'], config: {type: stdio}}}",
               "servers: {meta: {read_tools: ['*'], config: {type: http}}}"]
        for text in bad:
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / "mcp.yaml"
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError, msg=text):
                    load_mcp(path)

    def test_resolve_expands_and_skips_unset(self):
        servers = {"a": {"config": {"type": "http", "url": "u", "headers": {"X": "Bearer ${TOK}"}}},
                   "b": {"config": {"type": "stdio", "command": "c", "env": {"K": "${MISSING}"}}}}
        ready, missing = resolve(["a", "b"], {"TOK": "t"}, servers)
        self.assertEqual(ready["a"]["headers"]["X"], "Bearer t")
        self.assertEqual(missing, {"b": ["MISSING"]})


if __name__ == "__main__":
    unittest.main()
