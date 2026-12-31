"""Two compact MCP tools for a local ComfyUI, including instances launched by Kano."""
from __future__ import annotations

import atexit
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import socket
import subprocess
import tempfile
import threading
import time
from typing import Literal
import urllib.error
import urllib.request
import uuid

from mcp.server.fastmcp import FastMCP
from PIL import Image

BASE = Path(__file__).resolve().parent
FLOWS = {
    "Qwen21-Text": "fc0bf83b6182d7fb09bcef150f2c0cc36516ff00c03ed11615a35ce1a727de92",
    "Qwen21-Edit": "264c1cc7118e6f839914e53a32f3a562864e77abae7615b66d62ce3f839725f0",
    "Krea2-Text": "51486fb6139e93f466c9d99a47ee1669e9b398f9120f4a7bac2e43de5e60f8b7",
    "Krea2-Style": "fbce0c3824a54d754776de5c51a0a0b45014e3f9578af11aebf34fdb7813f4da",
}
Flow = Literal["Qwen21-Text", "Qwen21-Edit", "Krea2-Text", "Krea2-Style"]
PORT = int(os.getenv("COMFY_PORT", "8188"))
if not 1 <= PORT <= 65535:
    raise ValueError("Invalid COMFY_PORT")
URL = f"http://127.0.0.1:{PORT}/api/"
mcp = FastMCP("comfy_studio", log_level="ERROR")
_child = None
_lock = threading.Lock()


def require(ok, message):
    if not ok:
        raise ValueError(message)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


http = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def api(route, body=None):
    req = urllib.request.Request(
        URL + route,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with http.open(req, timeout=25) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"ComfyUI HTTP {exc.code}. Check the server and workflow."
        ) from None
    except (OSError, ValueError):
        raise RuntimeError(f"Cannot read ComfyUI at 127.0.0.1:{PORT}") from None


def listening():
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


@contextmanager
def exclusive():
    """Serialize local launches and submissions across cooperating MCP clients."""
    with _lock, (Path(tempfile.gettempdir()) / f"kano-comfy-{PORT}.lock").open(
        "a+b"
    ) as f:
        f.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("Another local client is busy") from None
        yield


def directory(key):
    value = os.getenv(key, "")
    require(value and Path(value).is_absolute(), f"Set {key} to an absolute directory")
    p = Path(value).resolve(strict=True)
    require(p.is_dir(), f"Invalid {key}")
    return p


def stats():
    data = api("system_stats")
    s = data.get("system", {})
    require(s.get("comfyui_version"), "Not a ComfyUI endpoint")
    args = s.get("argv", [])
    for key, flag in [
        ("COMFY_BASE", "--base-directory"),
        ("COMFY_INPUT", "--input-directory"),
        ("COMFY_OUTPUT", "--output-directory"),
    ]:
        if os.getenv(key) and flag in args:
            actual = Path(args[args.index(flag) + 1])
            if actual.is_absolute():
                require(
                    actual.resolve() == directory(key),
                    f"Server path mismatch for {flag}",
                )
    return data


def queue():
    q = api("queue")
    return q["queue_running"], q["queue_pending"]


def owns():
    return _child is not None and _child.poll() is None


def status():
    if not listening():
        return f"{PORT} offline"
    d = stats()
    run, wait = queue()
    gpu = next(
        (
            v.get("vram_free", 0) // 1048576
            for v in d.get("devices", [])
            if "cpu" not in v.get("name", "").lower()
        ),
        0,
    )
    owner = "self" if owns() else "external"
    return f"{d['system']['comfyui_version']} {owner} run={len(run)} wait={len(wait)} free MiB VRAM={gpu} RAM={d['system'].get('ram_free',0)//1048576}"


def launch():
    """Only local, operator-configured paths are executable. No shell or tool-supplied args."""
    root = directory("COMFY_ROOT")
    python = Path(os.getenv("COMFY_PYTHON", ""))
    require(
        python.is_absolute() and python.is_file() and (root / "main.py").is_file(),
        "Set COMFY_PYTHON and COMFY_ROOT to an existing installation",
    )
    args = [
        str(python),
        "-s",
        "-B",
        "-X",
        "utf8",
        "main.py",
        "--disable-auto-launch",
        "--listen",
        "127.0.0.1",
        "--port",
        str(PORT),
        "--offline",
        "--cache-none",
    ]
    for key, flag in [
        ("COMFY_BASE", "--base-directory"),
        ("COMFY_INPUT", "--input-directory"),
        ("COMFY_OUTPUT", "--output-directory"),
    ]:
        if os.getenv(key):
            args.extend([flag, str(directory(key))])
    if os.getenv("COMFY_MODEL_PATHS"):
        path = Path(os.environ["COMFY_MODEL_PATHS"])
        require(path.is_absolute() and path.is_file(), "Invalid COMFY_MODEL_PATHS")
        args.extend(["--extra-model-paths-config", str(path)])
    log = Path(os.getenv("COMFY_STATE", str(Path.home() / ".kano-comfyui-mcp")))
    require(log.is_absolute(), "COMFY_STATE must be absolute")
    tmp = log / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp))
    with (log / "service.log").open("ab") as out:
        return subprocess.Popen(
            args,
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


def start():
    global _child
    with exclusive():
        if listening():
            return status()
        if not owns():
            _child = launch()
        for _ in range(180):
            require(owns(), "Startup failed. Check service.log in the state directory.")
            if listening():
                return status()
            time.sleep(1)
        return "Starting. Check status before retrying."


def stop():
    with exclusive():
        if not owns():
            return "Not owned. Left untouched."
        require(listening(), "Not ready. Left untouched.")
        stats()
        require(not any(queue()), "Busy. Left untouched.")
        _child.terminate()
        _child.wait(timeout=20)
        return "Stopped"


@atexit.register
def cleanup():
    if owns():
        try:
            stop()
        except Exception:
            pass


def graph(name):
    require(name in FLOWS, "Unknown workflow")
    raw = (BASE / "workflows" / (name + ".api.json")).read_bytes()
    require(
        hashlib.sha256(raw).hexdigest() == FLOWS[name],
        "Template changed. Review it before updating the pinned digest.",
    )
    return json.loads(raw)


def inventory():
    return " | ".join(f"{name} ({len(graph(name))})" for name in FLOWS)


def reference_path(name):
    require(
        name
        and "\\" not in name
        and ":" not in name
        and not PureWindowsPath(name).drive,
        "Use input-relative names with /",
    )
    parts = name.split("/")
    require(
        all(
            part not in ("", ".", "..") and not part.endswith((" ", "."))
            for part in parts
        ),
        "Invalid reference name",
    )
    root = directory("COMFY_INPUT")
    p = root.joinpath(*parts)
    require(
        p.resolve() == p
        and p.is_file()
        and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"),
        "Expected a local input image",
    )
    with Image.open(p) as im:
        require(im.width * im.height <= 24_000_000, "Image too large")
        im.verify()
    return "/".join(parts)


def prepare(flow, prompt, reference, seed):
    g = graph(flow)
    require(0 < len(prompt.strip()) <= 4000, "Prompt must contain 1 to 4000 characters")
    require(0 <= seed < 2**53, "Seed out of range")
    needs_ref = flow in ("Qwen21-Edit", "Krea2-Style")
    require(needs_ref == bool(reference), "Only Edit and Style require a reference")
    if needs_ref:
        reference = reference_path(reference)
    for n in g.values():
        x = n["inputs"]
        c = n["class_type"]
        if c == "CLIPTextEncode":
            x["text"] = prompt
        elif c in ("TextEncodeQwenImage21", "TextEncodeQwenImageEditPlus"):
            x["prompt"] = prompt
        elif c == "RandomNoise":
            x["noise_seed"] = seed
        elif c == "LoadImage":
            x["image"] = reference
        elif c == "SaveImage":
            x["filename_prefix"] = flow + "/" + uuid.uuid4().hex[:16]
    return g


def job(jid):
    require(str(uuid.UUID(jid)) == jid, "Use a canonical prompt UUID")
    stats()
    r = api("history/" + jid).get(jid)
    if not r:
        for stage, items in zip(("running", "pending"), queue()):
            if any(row[1] == jid for row in items):
                return stage
        return "not found"
    if not r["status"]["completed"]:
        for t, m in r["status"]["messages"]:
            if t == "execution_error":
                return (
                    "failed "
                    + str(m.get("node_type", ""))
                    + " "
                    + str(m.get("exception_type", ""))
                )[:150]
        return "incomplete"
    paths = []
    for node in r.get("outputs", {}).values():
        for item in node.get("images", []):
            if item.get("type") != "output":
                continue
            p = PureWindowsPath(item.get("subfolder", ""), item["filename"])
            if not p.anchor and ".." not in p.parts:
                paths.append(p.as_posix())
    return "completed " + " ".join(paths[:3])


@mcp.tool()
def comfy_control(
    action: Literal["status", "flows", "start", "stop", "job"] = "status",
    job_id: str = "",
) -> str:
    """Inspect local ComfyUI, list templates or check one job. Stop only this session's idle child."""
    if action == "job":
        return job(job_id)
    return {"status": status, "flows": inventory, "start": start, "stop": stop}[
        action
    ]()


@mcp.tool()
def comfy_image(
    flow: Flow, prompt: str, reference: str = "", seed: int = 42, execute: bool = False
) -> str:
    """Dry-run a pinned image template. Submit only on explicit request with execute=true. Reference is input-relative."""
    g = prepare(flow, prompt, reference, seed)
    if not execute:
        return f"{flow} OK, {len(g)} nodes, seed={seed}, not queued"
    require(
        os.getenv("COMFY_ALLOW_EXECUTE") == "1",
        "Submission disabled. Set COMFY_ALLOW_EXECUTE=1 to opt in.",
    )
    with exclusive():
        stats()
        require(not any(queue()), "Busy. Nothing submitted.")
        try:
            return api("prompt", {"prompt": g})["prompt_id"]
        except Exception as e:
            raise RuntimeError(
                "Submission unconfirmed. Check queue before retrying."
            ) from e


if __name__ == "__main__":
    mcp.run(transport="stdio")
