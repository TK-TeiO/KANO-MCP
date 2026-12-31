"""Create the local Kano plugin outside the public repository."""
import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def mailbox():
    # Per-user data, never under the public repository.
    return Path(os.environ["LOCALAPPDATA"]) / "KanoMCP" / "mailbox"


def install(destination, enable_control, custom_box=None):
    folder = destination.expanduser().resolve()
    if folder.is_relative_to(ROOT) or folder == ROOT or ROOT.is_relative_to(folder):
        raise ValueError("Choose a separate folder outside the repository.")
    box = custom_box or mailbox()
    if not box.is_absolute() or (
        box.exists()
        and any(
            p.name not in {"client.lock", "reply.json", "claimed.txt", "request.json"}
            for p in box.iterdir()
        )
    ):
        raise ValueError("Use a dedicated absolute mailbox directory")
    box.mkdir(parents=True, exist_ok=True)
    if box.resolve() != box or box.is_relative_to(ROOT):
        raise ValueError("Expected an ordinary per-user mailbox.")
    source = ROOT / "plugin"
    manifest = source / "plugin.json"
    if folder.exists() and any(folder.iterdir()):
        existing = json.loads((folder / "plugin.json").read_text("utf8"))
        if existing.get("id") != "kano-mcp-bridge":
            raise ValueError("Target is a different plugin")
    dist = folder / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    if dist.resolve() != dist:
        raise ValueError("Unexpected plugin directory link")
    js = (source / "entry.mjs").read_text("utf8")
    js = js.replace('"__KANO_MAILBOX__"', json.dumps(box.as_posix()))
    if enable_control:
        js = js.replace(
            "const control = false; // INSTALL_POLICY", "const control = true;"
        )
    for dest, content in [
        (dist / "entry.js", js),
        (folder / "plugin.json", manifest.read_text("utf8")),
    ]:
        tmp = dest.with_suffix(".tmp")
        with tmp.open("x", encoding="utf8", newline="\n") as f:
            f.write(content)
        os.replace(tmp, dest)
    print("Link this directory in Kano:", folder)
    print("App control:", enable_control)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--target", type=Path, required=True)
    cli.add_argument("--mailbox", type=Path)
    cli.add_argument("--enable-control", action="store_true")
    opt = cli.parse_args()
    install(opt.target, opt.enable_control, opt.mailbox)
