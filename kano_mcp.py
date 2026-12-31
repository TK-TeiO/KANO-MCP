"""Windows stdio MCP and compact CLI for the local Kano desktop plugin."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Literal
from uuid import uuid4

Read = Literal["status", "apps", "hardware", "downloads", "models"]
Write = Literal[
    "open_kano",
    "open_tab",
    "hardware_panel",
    "model_market",
    "start",
    "stop",
    "restart",
]
READ = {"status", "apps", "hardware", "downloads", "models"}
WRITE = {
    "open_kano",
    "open_tab",
    "hardware_panel",
    "model_market",
    "start",
    "stop",
    "restart",
}
BASE = Path(__file__).resolve().parent
CONTROL = False
EXE = None
BOX = None


def mailbox():
    path = BOX or Path(os.environ["LOCALAPPDATA"]) / "KanoMCP" / "mailbox"
    if not path.is_dir() or path.resolve() != path:
        raise RuntimeError("Run install.py first. Expected a per-user mailbox.")
    return path


def plugin_ids(extra=""):
    # The public SDK lists apps per plugin. Only plugin IDs leave this function.
    ids = {"comfyui", "llamacpp", "sd-webui", "minecraft"}
    config = Path.home() / ".kano" / "client" / "settings.json"
    try:
        records = json.loads(config.read_text("utf-8-sig")).get("apps", [])
        ids.update(
            a["pluginId"]
            for a in records
            if isinstance(a, dict) and isinstance(a.get("pluginId"), str)
        )
    except (OSError, ValueError, AttributeError):
        pass
    ids.update(x.strip() for x in extra.split(","))
    return sorted(x for x in ids if re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", x))[:128]


@contextmanager
def locked(box):
    import msvcrt

    with (box / "client.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("Kano MCP is busy in another session.") from exc
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def read_json(path):
    try:
        if path.is_symlink() or path.stat().st_size > 262144:
            return {}
        data = json.loads(path.read_text("utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def exchange(message):
    box = mailbox()
    req, reply = box / "request.json", box / "reply.json"
    with locked(box):
        mid = uuid4().hex
        message.update(id=mid, expires=int(time.time() * 1000) + 12000)
        stage = box / (mid + ".tmp")
        with stage.open("x", encoding="utf8") as f:
            json.dump(message, f, ensure_ascii=False)
        os.replace(stage, req)
        try:
            timeout = 95 if message["action"] in ("start", "restart", "stop") else 16
            until = time.monotonic() + timeout
            while time.monotonic() < until:
                time.sleep(0.15)
                result = read_json(reply)
                if result.get("id") == mid:
                    if not result.get("ok"):
                        raise RuntimeError(
                            str(result.get("error", "Kano refused request"))[:180]
                        )
                    return result["value"]
            raise TimeoutError(
                "No reply. Check Kano, local workspace and bridge. Check state before retrying any change."
            )
        finally:
            for p in (req, reply):
                if read_json(p).get("id") == mid:
                    try:
                        p.unlink()
                    except OSError:
                        pass


def kano_query(
    action: Read = "status",
    app_id: str = "",
    query: str = "",
    plugins: str = "",
    limit: int = 12,
    offset: int = 0,
) -> str:
    """Read live local Kano status, registered apps, hardware, downloads or a model cache. Models need app_id. Optional plugin IDs are comma separated."""
    if action not in READ or (action == "models" and not app_id):
        raise ValueError("Use apps first, then models with an app_id.")
    if not 1 <= limit <= 50 or offset < 0 or len(query) > 96 or len(app_id) > 160:
        raise ValueError("Invalid filter or pagination")
    value = exchange(
        dict(
            action=action,
            app_id=app_id,
            query=query,
            plugins=plugin_ids(plugins),
            limit=limit,
            offset=offset,
        )
    )
    if action == "status":
        value["clientControl"] = CONTROL
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def kano_manage(
    action: Write,
    app_id: str = "",
    target: str = "",
    plugin: str = "",
    confirm: bool = False,
) -> str:
    """Act through Kano. Use a listed app_id. Stop/restart can interrupt tasks and require explicit user approval and confirm=true. target is a tab ID or market search."""
    if action not in WRITE or not CONTROL:
        raise PermissionError("Client control disabled or action not allowed")
    if action in ("stop", "restart") and confirm is not True:
        raise PermissionError("Stop/restart requires confirmation")
    if action == "open_kano":
        if (
            not EXE
            or EXE.name.lower() != "kano.exe"
            or not EXE.is_file()
            or not EXE.is_absolute()
        ):
            raise RuntimeError("Set --kano-exe to the trusted Kano desktop executable.")
        subprocess.Popen(
            [str(EXE)],
            cwd=EXE.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return "Launch requested. Query status after Kano has initialized."
    if action not in ("hardware_panel", "model_market") and not app_id:
        raise ValueError("Use a listed app_id")
    if (
        len(target) > 96
        or len(app_id) > 160
        or (action == "open_tab" and not re.fullmatch(r"[A-Za-z0-9_:-]{1,96}", target))
    ):
        raise ValueError("Invalid app or tab ID")
    value = exchange(
        dict(
            action=action,
            app_id=app_id,
            target=target,
            plugins=plugin_ids(plugin),
            confirm=confirm,
        )
    )
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def main():
    global EXE, CONTROL, BOX
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--enable-control", action="store_true")
    cli.add_argument("--mailbox", type=Path)
    cli.add_argument("--kano-exe", type=Path)
    cli.add_argument(
        "--call",
        choices=sorted(READ | WRITE),
        help="One-shot operation. Omit for stdio MCP.",
    )
    cli.add_argument("--app-id", default="")
    cli.add_argument("--plugin", default="")
    cli.add_argument("--target", default="")
    cli.add_argument("--query", default="")
    cli.add_argument("--confirm", action="store_true")
    opt = cli.parse_args()
    BOX = opt.mailbox
    EXE, CONTROL = opt.kano_exe, opt.enable_control
    if opt.call:
        if opt.call in READ:
            print(kano_query(opt.call, opt.app_id, opt.query, opt.plugin))
        else:
            print(
                kano_manage(opt.call, opt.app_id, opt.target, opt.plugin, opt.confirm)
            )
        return
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("kano", log_level="ERROR")
    mcp.tool()(kano_query)
    if CONTROL:
        mcp.tool()(kano_manage)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
