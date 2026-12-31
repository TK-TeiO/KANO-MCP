"""Run with python -m unittest -v. No real application is started or stopped."""
import asyncio
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import install
import kano_mcp as server


class Contracts(unittest.TestCase):
    def test_install(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t).resolve()
            plug, box = root / "plugin", root / "box"
            source = root / "source"
            shutil.copytree(install.ROOT / "plugin", source / "plugin")
            with patch.object(install, "ROOT", source):
                self.check_install(plug, box)
                with self.assertRaises(ValueError):
                    install.install(source / "build", True, box)

    def check_install(self, plug, box):
        install.install(plug, False, box)
        script = plug / "dist/entry.js"
        self.assertIn("const control = false", script.read_text("utf8"))
        self.assertNotIn("__KANO_MAILBOX__", script.read_text("utf8"))
        install.install(plug, True, box)
        self.assertIn("const control = true", script.read_text("utf8"))

    @patch.object(server, "exchange")
    def test_guards(self, send):
        with patch.object(server, "CONTROL", False):
            with self.assertRaises(PermissionError):
                server.kano_manage("start", "example")
        with patch.object(server, "CONTROL", True):
            for a in ("stop", "restart"):
                with self.assertRaises(PermissionError):
                    server.kano_manage(a, "example")
            with self.assertRaises(ValueError):
                server.kano_manage("open_tab", "example", "../bad")
            with self.assertRaises(ValueError):
                server.kano_manage("start")
            with self.assertRaises(PermissionError):
                server.kano_manage("execute")
        with self.assertRaises(ValueError):
            server.kano_query("models")
        with self.assertRaises(ValueError):
            server.kano_query("apps", limit=500)
        send.assert_not_called()

    @patch.object(server, "exchange", return_value={"accepted": "open_tab"})
    def test_payload(self, send):
        with patch.object(server, "CONTROL", True):
            server.kano_manage("open_tab", "a", "sample:editor", "sample")
        sent = send.call_args.args[0]
        self.assertEqual(sent["app_id"], "a")
        self.assertIn("sample", sent["plugins"])
        self.assertNotIn("path", sent)

    def test_protocol(self):
        async def verify():
            for enabled in (False, True):
                params = StdioServerParameters(
                    command=sys.executable,
                    args=["-I", "-B", str(Path(server.__file__).resolve())]
                    + (["--enable-control"] if enabled else []),
                )
                async with stdio_client(params) as (read, write), ClientSession(
                    read, write
                ) as c:
                    await c.initialize()
                    tools = {t.name for t in (await c.list_tools()).tools}
                    self.assertEqual(
                        tools,
                        {"kano_query", "kano_manage"} if enabled else {"kano_query"},
                    )
                    if enabled:
                        refused = await c.call_tool(
                            "kano_manage", {"action": "restart", "app_id": "example"}
                        )
                        self.assertTrue(refused.isError)

        asyncio.run(verify())


if __name__ == "__main__":
    unittest.main()
