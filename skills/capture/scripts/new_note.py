#!/usr/bin/env python3
"""Save a note into the right vault folder with frontmatter, never overwriting anything.

The body is written exactly as given (verbatim capture). A date-prefixed slug is made
from the title; if the file exists, -2, -3 ... is appended. Concept and entity pages are
topic pages, not dated notes: if one with the same slug exists, the script prints its path
and exits 3 so the agent updates it instead of creating a twin. One line is appended to log.md.

Usage:
  python new_note.py --type inbox --title "Call the kiln supplier about lead times"
  python new_note.py --type idea --title "Glaze workshop for beginners" --body "Saturday classes..."
  echo "long text" | python new_note.py --type inbox --title "Voice memo 14:02" --stdin
  python new_note.py --type entity --title "Kiln Supply Co" --tags supplier,kilns --dry-run

Types and folders:
  inbox -> inbox/        idea -> ideas/          decision -> decisions/
  daily -> daily/        concept -> wiki/concepts/   entity -> wiki/entities/
  answer -> wiki/answers/
These are the built-in defaults. A vault changes them with the ```json block in its SCHEMA.md
(types: folder, name = dated | topic | day, extra frontmatter, heading) or with --config FILE.

Prints the path of the new file. Env: VAULT_DIR when --vault is not given.
"""
import argparse
import json
import os
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

# Built-in defaults. A vault overrides them with a ```json block in its SCHEMA.md, or with --config FILE
# (same keys, see templates/schema.example.json). Missing keys fall back to these values.
TYPES = {
    "inbox": {"folder": "inbox", "name": "dated", "heading": False},
    "idea": {"folder": "ideas", "name": "dated", "frontmatter": {"status": "new", "effort": "S"}},
    "decision": {"folder": "decisions", "name": "dated"},
    "daily": {"folder": "daily", "name": "day"},
    "concept": {"folder": "wiki/concepts", "name": "topic"},   # topic pages are named by topic only
    "entity": {"folder": "wiki/entities", "name": "topic"},
    "answer": {"folder": "wiki/answers", "name": "dated"},
}
HEALTH = {
    "required_frontmatter": ["type", "title", "reviewed"], "cited_types": ["concept", "entity", "answer"],
    "thin_types": ["concept"], "inbox_type": "inbox", "idea_type": "idea", "idea_open_status": "new",
    "graph_stale_days": 7, "error_penalty": 8, "warn_penalty": 2,
}


def vault_map(vault, config=None):
    """Type and folder map. Built-in defaults < ```json block in the vault's SCHEMA.md < --config file."""
    out = {"types": {k: dict(v) for k, v in TYPES.items()}, "health": dict(HEALTH)}
    found = []
    s = Path(vault) / "SCHEMA.md"
    if s.exists():
        m = re.search(r"^```json[ \t]*\r?\n(.*?)\r?\n```", s.read_text(encoding="utf-8", errors="ignore"), re.S | re.M)
        if m:
            found.append(("the json block in SCHEMA.md", m.group(1)))
    if config:
        try:
            found.append((str(config), Path(config).read_text(encoding="utf-8-sig")))
        except OSError as e:
            sys.exit(f"cannot read config {config}: {e}")
    for name, raw in found:
        try:
            d = json.loads(raw)
        except ValueError as e:
            sys.exit(f"bad JSON in {name}: {e}")
        if not isinstance(d, dict):
            sys.exit(f"bad JSON in {name}: expected an object")
        if isinstance(d.get("types"), dict):
            types = {k: v for k, v in d["types"].items() if isinstance(v, dict) and isinstance(v.get("folder"), str)}
            if not types:
                sys.exit(f"bad config in {name}: types has no entry with a folder")
            out["types"] = types
        if isinstance(d.get("health"), dict):
            out["health"].update({k: v for k, v in d["health"].items() if k in HEALTH})
    return out


def slugify(text, max_words=7):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(words[:max_words]) or "note"


def free_path(folder, stem):
    p = folder / f"{stem}.md"
    n = 2
    while p.exists():
        p = folder / f"{stem}-{n}.md"
        n += 1
    return p


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--vault", default=os.environ.get("VAULT_DIR", "vault"))
    pre.add_argument("--config", default=None)
    known = pre.parse_known_args()[0]
    types = vault_map(Path(known.vault).expanduser().resolve(), known.config)["types"]
    ap.add_argument("--vault", default=os.environ.get("VAULT_DIR", "vault"))
    ap.add_argument("--config", default=None, help="JSON file with the type map; overrides the json block in SCHEMA.md")
    ap.add_argument("--type", required=True, choices=sorted(types))
    ap.add_argument("--title", required=True)
    ap.add_argument("--body", default="")
    ap.add_argument("--stdin", action="store_true", help="read the body from stdin")
    ap.add_argument("--tags", default="", help="comma separated")
    ap.add_argument("--source", default="", help="source page or URL this note came from")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    vault = Path(a.vault).expanduser().resolve()
    if not (vault / "SCHEMA.md").exists():
        sys.exit(f"no SCHEMA.md in {vault}. Run vault-setup/scripts/init_vault.py first.")
    body = sys.stdin.read() if a.stdin else a.body
    today = date.today().isoformat()
    spec = types[a.type]
    naming = spec.get("name", "dated")
    folder = vault / spec["folder"]
    if naming == "day":
        stem = today
    elif naming != "topic":
        stem = f"{today}-{slugify(a.title)}"
    else:
        stem = slugify(a.title)
        if (folder / f"{stem}.md").exists():
            print(f"exists: {(folder / f'{stem}.md').relative_to(vault).as_posix()}  (update this page, do not create a twin)")
            sys.exit(3)
    path = free_path(folder, stem)

    tags = [t.strip() for t in a.tags.split(",") if t.strip()]
    fm = ["---", f"type: {a.type}", f"title: {a.title}", f"created: {today}"]
    extra = spec.get("frontmatter")
    fm += [f"{k}: {v}" for k, v in extra.items()] if isinstance(extra, dict) else []
    if a.source:
        fm.append(f"source: {a.source}")
    fm += ["reviewed: false", f"tags: [{', '.join(tags)}]", "---", ""]
    text = "\n".join(fm) + (f"# {a.title}\n\n" if spec.get("heading", True) else "") + body.rstrip() + "\n"

    if a.dry_run:
        print(f"[dry-run] would write {path.relative_to(vault).as_posix()}\n")
        print(text)
        return
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    log = vault / "log.md"
    with log.open("a", encoding="utf-8") as f:
        f.write(f"\n## [{today}] capture | {a.title}\n{path.relative_to(vault).as_posix()}\n")
    print(path.relative_to(vault).as_posix())


if __name__ == "__main__":
    main()
