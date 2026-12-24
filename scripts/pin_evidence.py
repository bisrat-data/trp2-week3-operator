"""Pin the evidence: turn registry/products/*.src.yaml into the entries the agents read.

Like stamping a concrete test certificate with its batch number: for every claim this writes the
fingerprint (sha256) of the evidence file and the Week 2 commit it was measured on. If the quoted words
are not in the file, nothing is written.   Run:  python scripts/pin_evidence.py
"""
import hashlib
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
MEASURED = "2026-12-20"   # date of the Week 2 commit that holds these files


def main() -> int:
    bad = 0
    for src in sorted((ROOT / "registry/products").glob("*.src.yaml")):
        entry = yaml.safe_load(src.read_text())
        for claim in entry["claims"]:
            path = ROOT / "evidence/week2" / claim["file"]
            data = path.read_bytes()
            if claim["quote"] not in data.decode():
                print(f"{entry['id']} {claim['id']}: the quote is not in {claim['file']}")
                bad += 1
            claim.update(sha256=hashlib.sha256(data).hexdigest(), commit=entry["released_commit"], measured_at=MEASURED)
        if not bad:
            out = src.with_name(src.name.replace(".src", ""))
            out.write_text("# Made by scripts/pin_evidence.py from " + src.name + ". Edit that file, then run the script.\n"
                           + yaml.safe_dump(entry, sort_keys=False, allow_unicode=True, width=120))
            print("wrote", out.relative_to(ROOT))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
