"""Puts what the last Sim Hours run showed us (tools, letters, answers) into ONE text file for the project chat.

python -m scripts.pack_recording
It is not put on GitHub: the repository is public, and the practice market belongs to Sim Hours. Keys are hidden when they are written, and checked again here.
"""
import json
import pathlib
import re
import sqlite3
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
    if (folder / "client" / "know.json").exists():
        out["client"] = json.loads((folder / "client" / "know.json").read_text())
    if (folder / "office.db").exists():                       # our own diary of the run: what was decided, why, and how long it took
        con = sqlite3.connect(folder / "office.db", timeout=20)
        con.row_factory = sqlite3.Row
        out["diary"] = [dict(r) for r in con.execute("SELECT at, wall, event, agent, step, company, person, action, reason, model, usd, seconds, CASE WHEN step IN ('think','policy') THEN detail END detail FROM traces ORDER BY seq")]
        out["open"] = [dict(r) for r in con.execute("SELECT id, type, status, note, due_at FROM events WHERE status<>'done' ORDER BY seq")]
        con.close()
    return KEYS.sub("<hidden>", json.dumps(out, indent=1, ensure_ascii=False))


def save(name, text):
    """Into the Windows Downloads folder, or else into the home folder."""
    windows = pathlib.Path("/mnt/c/Users")
    downloads = [p for p in windows.glob("*/Downloads") if p.parent.name not in ("Public", "Default", "All Users")] if windows.exists() else []
    for folder in [*downloads, pathlib.Path.home()]:
        try:
            (folder / name).write_text(text, encoding="utf-8")
            return folder / name
        except OSError:
            continue
    sys.exit("I could not save the file.")


def main():
    runs = [f for f in HOME.iterdir() if f.is_dir() and (f / "session.jsonl").exists()] if HOME.exists() else []
    if not runs:
        sys.exit("No Sim Hours run was recorded yet.")
    text = pack(max(runs, key=lambda f: (f / "session.jsonl").stat().st_mtime))
    got = json.loads(text)
    print(f"KEYS HIDDEN. {len(got.get('tools', []))} tools, {len(got['events'])} letters, {len(got['calls'])} answers.\nSaved: {save('simhours-recording.txt', text)}")


if __name__ == "__main__":
    main()
