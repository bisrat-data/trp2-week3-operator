"""The registries: the owner, the products, the agents and the templates are DATA in YAML files.

- Every entry is checked against its schema. An entry that fails is never read by an agent.
- Files are read again when they change, so there is no old copy of a price in memory.
- An agent entry inherits from its base and changes only what differs.
- `change()` makes a new version of an entry; the older version is kept in registry/history/.
"""
import datetime as dt
import functools
import hashlib
import json
import pathlib

import jsonschema
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class RegistryError(Exception):
    pass


@functools.lru_cache(maxsize=None)
def _schema(folder: str, name: str):
    return json.loads(pathlib.Path(folder, "schemas", f"{name}.schema.json").read_text())


class Registry:
    def __init__(self, folder=ROOT / "registry", evidence=ROOT / "evidence/week2", system="v2"):
        self.folder, self.evidence = pathlib.Path(folder), pathlib.Path(evidence)
        self._cache = {}
        self.system_name = system
        self.fixes = self._read(self.folder / "system.yaml")[system]
        self.check_all()

    # ---------- reading ----------
    def _read(self, path):
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        hit = self._cache.get(path)
        if not hit or hit[0] != stamp:
            hit = self._cache[path] = (stamp, yaml.load(path.read_text(), Loader))
        return hit[1]

    def _validate(self, kind, entry, where):
        try:
            jsonschema.validate(entry, _schema(str(self.folder), kind))
        except jsonschema.ValidationError as e:
            raise RegistryError(f"{where}: {'/'.join(map(str, e.absolute_path))}: {e.message[:200]}") from None

    def owner(self):
        return self._read(self.folder / "owner.yaml")

    def product(self, id):
        return self._read(self.folder / "products" / f"{id}.yaml")

    def products(self, status="live"):
        files = [p for p in sorted((self.folder / "products").glob("*.yaml"), key=lambda p: p.stem) if not p.name.endswith(".src.yaml")]
        return [e for e in map(self._read, files) if status is None or e["status"] == status]

    def agent(self, id):
        entry = dict(self._read(self.folder / "agents" / f"{id}.yaml"))
        if entry.get("base"):
            base = self.agent(entry["base"])
            text = base["instructions"].rstrip() + "\n\n" + entry.get("instructions", "")
            entry = {**base, "abstract": False, **entry, "instructions": text}
            if self.fixes.get("one_agent"):
                entry = self._one_big_agent(id, entry)
        return entry

    def _one_big_agent(self, id, entry):
        """For the comparison in ARCHITECTURE.md: one agent that carries every job, every source and the large model."""
        raw = [self._read(p) for p in sorted((self.folder / "agents").glob("*.yaml"))]
        base, jobs = next(a for a in raw if a.get("abstract")), [a for a in raw if not a.get("abstract")]
        text = base["instructions"] + "".join(f"\n\n# JOB {a['id']}\n{a['instructions']}" for a in jobs) + f"\n\nThe job to do NOW is: {id}. Answer in the shape of that job."
        sizes = {}
        for a in jobs:
            for c in a["context"]:
                sizes[c["source"]] = max(sizes.get(c["source"], 0), c["max_chars"])
        big = max((a.get("model", base["model"]) for a in jobs), key=lambda m: m["max_usd_per_call"])
        return {**entry, "instructions": text, "context": [{"source": k, "max_chars": v} for k, v in sizes.items()], "model": big}

    def agents(self):
        ids = [p.stem for p in sorted((self.folder / "agents").glob("*.yaml"))]
        return [a for a in map(self.agent, ids) if not a.get("abstract")]

    def agent_for(self, event_type):
        for a in self.agents():
            if event_type in a["triggers"]:
                return a
        return None

    def template(self, id):
        path = self.folder / "templates" / f"{id}.yaml"
        return self._read(path) if path.exists() else None

    def templates(self, use=None):
        found = [self._read(p) for p in sorted((self.folder / "templates").glob("*.yaml"))]
        return [t for t in found if t["status"] == "approved" and use in (None, t["use"])]

    # ---------- checking ----------
    def check_all(self):
        """Fail at the start, loudly, not in the middle of a sales week."""
        from operator_agent import policy
        self._validate("owner", self.owner(), "owner")
        for rule in self.owner()["rules"]:
            if rule["check"] not in policy.CHECKS:
                raise RegistryError(f"rule {rule['id']}: no check named {rule['check']!r}; the rule would do nothing")
        for p in self.products(status=None):
            self._validate("product", p, f"product {p.get('id')}")
        for t in (self.folder / "templates").glob("*.yaml"):
            self._validate("template", self._read(t), f"template {t.stem}")
        for a in self.agents():
            self._validate("agent", a, f"agent {a.get('id')}")

    def claim_problem(self, product, claim_id):
        """None when the claim may be used; else the reason why not."""
        claim = next((c for c in product["claims"] if c["id"] == claim_id), None)
        if not claim:
            return f"{claim_id} is not a claim of {product['id']}"
        if claim["commit"] != product["released_commit"]:
            return f"{claim_id} was measured on {claim['commit'][:7]}, but {product['released_commit'][:7]} is released"
        path = self.evidence / claim["file"]
        if not path.exists():
            return f"{claim_id}: evidence file {claim['file']} is missing"
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != claim["sha256"]:
            return f"{claim_id}: evidence file {claim['file']} changed after it was measured"
        return None if claim["quote"] in data.decode() else f"{claim_id}: the quoted words are not in the file"

    # ---------- changing ----------
    def change(self, kind, id, updates, who, why, at):
        """A new version of an entry. `updates` maps a dotted path to a value, or 'rules+' to a list of new rules."""
        path = self.folder / ("owner.yaml" if kind == "owner" else f"{kind}s/{id}.yaml")
        old_text = path.read_text()
        entry = yaml.load(old_text, Loader)
        for dotted, value in updates.items():
            if dotted.endswith("+"):
                entry[dotted[:-1]].extend(value)
                continue
            spot, *rest = [entry], *dotted.split(".")
            target = entry
            for part in rest[:-1]:
                target = target[int(part)] if isinstance(target, list) else target[part]
            target[rest[-1]] = value
        old_version = entry["version"]
        entry["version"] = old_version + 1
        entry.setdefault("lineage", []).append({"at": at, "who": who, "why": why})
        self._validate(kind, entry, f"{kind} {id}")      # a bad change is refused; the old entry stays
        history = self.folder / "history"
        history.mkdir(exist_ok=True)
        (history / f"{kind}-{id}-v{old_version}.yaml").write_text(old_text)
        tmp = path.with_suffix(".new")
        tmp.write_text(yaml.safe_dump(entry, sort_keys=False, allow_unicode=True, width=120))
        tmp.replace(path)                                 # one step: readers see the old file or the new one
        self._cache.pop(path, None)
        self.check_all()
        return entry


def today(iso):
    return dt.datetime.fromisoformat(iso).date().isoformat()
