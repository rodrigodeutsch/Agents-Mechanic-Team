import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from loader import load_all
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
    def test_repo_config(self):
        servers = load_mcp()
        self.assertEqual(set(servers), {"obd"})
        agents = load_all(with_root=False)
        self.assertEqual({n for n, a in agents.items() if a["mcp_write"]}, {"mechanic"})
        policy = {"servers": ["obd"], "write": True}
        for tool in ("read_dtc", "get_live_data", "get_freeze_frame", "list_modules", "explain_dtc"):
            self.assertIsNone(check("mechanic", f"mcp__obd__{tool}", policy, servers, False), tool)
        self.assertIn("--allow-write", check("mechanic", "mcp__obd__clear_dtc", policy, servers, False))
        self.assertIsNone(check("mechanic", "mcp__obd__clear_dtc", policy, servers, True))

    def test_command_hook_with_repo_agents(self):
        def run(agent, tool, env=None):
            payload = json.dumps({"tool_name": tool})
            return subprocess.run([sys.executable, str(HERE / "mcp_gate.py"), agent], input=payload,
                                  text=True, capture_output=True, env={**(env or {}), "PATH": ""}).returncode
        self.assertEqual(run("mechanic", "mcp__obd__read_dtc"), 0)
        self.assertEqual(run("mechanic", "mcp__obd__clear_dtc"), 2)
        self.assertEqual(run("mechanic", "mcp__obd__clear_dtc", {"TEAM_ALLOW_WRITE": "1"}), 0)
        self.assertEqual(run("fact-checker", "mcp__obd__read_dtc"), 2)  # not its server

    def test_obd_left_out_without_its_variables(self):
        ready, missing = resolve(["obd"], {})
        self.assertEqual(ready, {})
        self.assertEqual(missing, {"obd": ["OBD2_MCP_BIN", "OBD2_MCP_MODE"]})

    def test_native_export_has_server_and_gate(self):
        from export_native import frontmatter
        fm = frontmatter(load_all(with_root=False)["mechanic"])
        self.assertIn("mcp__obd__*", fm["tools"])
        self.assertIn("${OBD2_MCP_BIN}", json.dumps(fm["mcpServers"]))
        self.assertIn("mcp_gate.py", json.dumps(fm["hooks"]))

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
