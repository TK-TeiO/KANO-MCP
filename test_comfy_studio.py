"""Offline contract tests. No server, GPU, prompts or reference files are required."""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image

import comfy_studio as app


class Contracts(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"COMFY_ALLOW_EXECUTE": "0"})
        env.start()
        self.addCleanup(env.stop)

    def test_graphs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"COMFY_INPUT": tmp}
        ):
            Image.new("RGB", (12, 9)).save(Path(tmp) / "input.png")
            for name in app.FLOWS:
                ref = "" if name.endswith("Text") else "input.png"
                g = app.prepare(name, "new prompt", ref, 73)
                self.assertTrue(
                    any(73 == n["inputs"].get("noise_seed") for n in g.values())
                )
                self.assertTrue(
                    any("new prompt" in n["inputs"].values() for n in g.values())
                )
                self.assertTrue(any(n["class_type"] == "SaveImage" for n in g.values()))
                if ref:
                    self.assertTrue(
                        any(n["inputs"].get("image") == ref for n in g.values())
                    )
                for n in g.values():
                    for v in n["inputs"].values():
                        if isinstance(v, list):
                            self.assertIn(v[0], g)

    def test_inputs(self):
        with self.assertRaises(ValueError):
            app.graph("arbitrary")
        with self.assertRaises(ValueError):
            app.prepare("Qwen21-Edit", "p", "", 0)
        with self.assertRaises(ValueError):
            app.prepare("Krea2-Text", "p", "x.png", 0)
        for bad in ("../a.png", "/root.png", "C:/bad.png", "a\\b.png", "x.png:stream"):
            with self.assertRaises(ValueError):
                app.reference_path(bad)

    def test_hash(self):
        with patch.dict(app.FLOWS, {"Krea2-Text": "changed"}):
            with self.assertRaises(ValueError):
                app.graph("Krea2-Text")

    @patch.object(app, "api")
    def test_dry_and_default_deny(self, api):
        self.assertIn("not queued", app.comfy_image("Krea2-Text", "hello"))
        with self.assertRaises(ValueError):
            app.comfy_image("Krea2-Text", "hello", execute=True)
        api.assert_not_called()

    @patch.object(app, "stats")
    @patch.object(app, "queue", return_value=([1], []))
    @patch.object(app, "api")
    def test_submission_and_busy_guard(self, api, queue, stats):
        with patch.dict(os.environ, {"COMFY_ALLOW_EXECUTE": "1"}):
            with self.assertRaises(ValueError):
                app.comfy_image("Qwen21-Text", "p", execute=True)
            api.assert_not_called()
            queue.return_value = ([], [])
            uid = str(uuid.uuid4())
            api.return_value = {"prompt_id": uid}
            self.assertEqual(app.comfy_image("Qwen21-Text", "p", execute=True), uid)
            self.assertEqual(api.call_args.args[0], "prompt")
            self.assertIn("prompt", api.call_args.args[1])

    @patch.object(app, "stats")
    @patch.object(app, "api")
    def test_history(self, api, stats):
        uid = str(uuid.uuid4())
        api.return_value = {
            uid: {
                "status": {"completed": True},
                "outputs": {
                    "1": {
                        "images": [
                            {"type": "output", "subfolder": "art", "filename": "a.png"},
                            {"type": "output", "filename": "../bad.png"},
                        ]
                    }
                },
            }
        }
        self.assertEqual(app.job(uid), "completed art/a.png")

    def test_stop(self):
        with patch.object(app, "_child", None):
            self.assertIn("Not owned", app.stop())
        p = Mock()
        p.poll.return_value = None
        with patch.object(app, "_child", p), patch.object(app, "stats"), patch.object(
            app, "listening", return_value=True
        ), patch.object(app, "queue", return_value=([], [1])):
            with self.assertRaises(ValueError):
                app.stop()
            p.terminate.assert_not_called()

    def test_stdio(self):
        async def check():
            params = StdioServerParameters(
                command=sys.executable,
                args=["-I", "-B", str(Path(app.__file__).resolve())],
            )
            async with stdio_client(params) as (read, write), ClientSession(
                read, write
            ) as session:
                await session.initialize()
                result = await session.list_tools()
                self.assertEqual(
                    {t.name for t in result.tools}, {"comfy_image", "comfy_control"}
                )
                res = await session.call_tool("comfy_control", {"action": "flows"})
                self.assertFalse(res.isError)
                self.assertIn("Qwen21-Text", res.content[0].text)
                res = await session.call_tool(
                    "comfy_image", {"flow": "Krea2-Text", "prompt": "a book"}
                )
                self.assertFalse(res.isError)
                self.assertIn("not queued", res.content[0].text)

        asyncio.run(check())


if __name__ == "__main__":
    unittest.main()
