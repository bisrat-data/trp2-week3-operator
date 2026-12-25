"""Puts what the last Sim Hours run showed us (tools, letters, answers) into ONE text file for the project chat.

python -m scripts.pack_recording
It is not put on GitHub: the repository is public, and the practice market belongs to Sim Hours. Keys are hidden when they are written, and checked again here.
"""
import json
import pathlib
import re
import sys

from simhours.door import HOME, redact

KEYS = re.compile(r"swrelay\.v1\.[\w.-]+|whsec_[\w+/=-]+|sk-[\w-]{16,}|eyJ[\w.-]{20,}|Bearer\s+[\w.-]+")


def pack(folder):
    out = {"run": folder.name}
    if (folder / "tools.json").exists():
        out["tools"] = json.loads((folder / "tools.json").read_text())
    for name in ("session", "events", "calls"):
        f = folder / f"{name}.jsonl"
        out[name] = [redact(json.loads(line)) for line in f.read_text().splitlines()] if f.exists() else []
    return KEYS.sub("<hidden>", json.dumps(out, indent=1, ensure_ascii=False))


def main():
    runs = [f for f in HOME.iterdir() if f.is_dir() and (f / "session.jsonl").exists()] if HOME.exists() else []
    if not runs:
        sys.exit("No Sim Hours run was recorded yet.")
    text = pack(max(runs, key=lambda f: (f / "session.jsonl").stat().st_mtime))
    downloads = [p for p in pathlib.Path("/mnt/c/Users").glob("*/Downloads") if p.parent.name not in ("Public", "Default", "All Users")] if pathlib.Path("/mnt/c/Users").exists() else []
    for folder in [*downloads, pathlib.Path.home()]:
        try:
            (folder / "simhours-recording.txt").write_text(text, encoding="utf-8")
        except OSError:
            continue
        got = json.loads(text)
        print(f"KEYS HIDDEN. {len(got.get('tools', []))} tools, {len(got['events'])} letters, {len(got['calls'])} answers.\nSaved: {folder / 'simhours-recording.txt'}")
        return
    sys.exit("I could not save the file.")


if __name__ == "__main__":
    main()
