#!/usr/bin/env python3
"""Vault health check: finds the drift that turns a second brain into a warehouse.

Checks (severity in brackets). Thresholds come from SCHEMA.md frontmatter.
  [error] broken-link        [[wikilink]] or relative .md link that resolves to nothing
  [error] bad-frontmatter    wiki page without frontmatter or without type/title/reviewed
  [error] missing-raw        source page whose `raw:` file does not exist
  [warn]  uncited            concept/entity/answer page with no `sources:` and no [[sources/...]] link
  [warn]  orphan             wiki page nothing links to
  [warn]  stale-raw          raw source not compiled after stale_raw_days (default 3)
  [warn]  stale-inbox        inbox note untriaged after stale_inbox_days (default 7)
  [warn]  stuck-idea         idea at status new after stale_idea_days (default 30)
  [warn]  stale-graph        GRAPH.md missing or 7+ days older than the newest wiki page
  [warn]  not-in-index       wiki page missing from index.md
  [warn]  duplicate-title    two pages with the same normalised title
  [info]  thin               concept page backed by a single source
  [info]  unreviewed         share of wiki pages still reviewed: false
  [info]  quiet-log          days since the last log.md entry

Score = 100 - 8 per error - 2 per warning (floor 0). It is a trend line, not a grade:
compare it week to week.

Which types need citations, the required frontmatter, the inbox and idea folders, the graph age
and the score penalties are built-in defaults. A vault changes them with the ```json block in its
SCHEMA.md ("types" and "health") or with --config FILE. Stale-day thresholds stay in the frontmatter.

Usage:
  python vault_health.py                     # human report
  python vault_health.py --json              # for dashboards or the dreaming step
  python vault_health.py --fail-on error     # exit 1 when any error exists (cron / CI)

Env: VAULT_DIR when --vault is not given.
"""
import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

ALWAYS_SKIP = {".git", ".obsidian", ".trash", "node_modules", "archive"}
WIKI = re.compile(r"\[\[([^\[\]|#]+)(?:[#|][^\[\]]*)?\]\]")
MDLINK = re.compile(r"\]\(([^)\s]+?\.md)(?:#[^)]*)?\)")
FOOTER = re.compile(r"\n*---\n## Referenced by\n.*\Z", re.S)
CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)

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


def fm_of(text):
    m = re.match(r"---\r?\n(.*?)\r?\n---", text, re.S)
    if not m:
        return None
    out = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t", "-")):
            k, v = line.split(":", 1)
            out[k.strip()] = v.split("#")[0].strip()
    return out


def schema(vault):
    s = vault / "SCHEMA.md"
    text = s.read_text(encoding="utf-8", errors="ignore") if s.exists() else ""
    fm = fm_of(text) or {}
    prot = re.search(r"^protected:\s*\[(.*?)\]", text, re.M)
    return {
        "protected": {p.strip().strip("'\"") for p in prot.group(1).split(",") if p.strip()} if prot else {"private"},
        "raw": int(fm.get("stale_raw_days", 3)), "inbox": int(fm.get("stale_inbox_days", 7)),
        "idea": int(fm.get("stale_idea_days", 30)),
    }


def day_of(fm, path):
    for k in ("created", "fetched", "date"):
        v = (fm or {}).get(k, "")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            return date.fromisoformat(v)
    m = re.match(r"(\d{4}-\d{2}-\d{2})", path.name)
    return date.fromisoformat(m.group(1)) if m else datetime.fromtimestamp(path.stat().st_mtime).date()


def norm_title(t):
    """Lowercase words with a crude plural fold, so 'Kiln drop email' == 'Kiln drop emails'."""
    ws = re.findall(r"[^\W_]+", t.lower())
    return " ".join(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in ws)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vault", default=os.environ.get("VAULT_DIR", "vault"))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fail-on", choices=["error", "warn"], default=None)
    ap.add_argument("--config", default=None, help="JSON file with types and health keys; overrides the json block in SCHEMA.md")
    a = ap.parse_args()

    vault = Path(a.vault).expanduser().resolve()
    if not (vault / "SCHEMA.md").exists():
        sys.exit(f"no SCHEMA.md in {vault}. Point --vault or VAULT_DIR at your vault, or run vault-setup/scripts/init_vault.py first.")
    cfg = schema(vault)
    vmap = vault_map(vault, a.config)
    H = vmap["health"]
    inbox_dir = vmap["types"].get(H["inbox_type"], {}).get("folder")
    idea_dir = vmap["types"].get(H["idea_type"], {}).get("folder")
    today = date.today()
    pages = {}
    for f in sorted(vault.rglob("*.md")):
        rel = f.relative_to(vault)
        if rel.parts[0] in cfg["protected"] or any(p in ALWAYS_SKIP for p in rel.parts):
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        pages[rel.as_posix()] = {"path": f, "text": text, "fm": fm_of(text)}
    by_stem = defaultdict(list)
    for p in pages:
        by_stem[Path(p).stem.lower()].append(p)

    def resolve(t, src):
        t = t.strip().replace("\\", "/")
        t = t[:-3] if t.endswith(".md") else t
        for c in (t + ".md", os.path.normpath((Path(src).parent / (t + ".md")).as_posix()).replace("\\", "/")):
            if c in pages:
                return c
        if (vault / (t + ".md")).exists() or (vault / t).exists():
            return "(exists-outside-scan)"
        hits = by_stem.get(Path(t).name.lower(), [])
        return hits[0] if hits else None

    issues = []
    def add(sev, code, path, msg):
        issues.append({"severity": sev, "check": code, "path": path, "detail": msg})

    inbound = defaultdict(set)
    for src, pg in pages.items():
        if Path(src).name in ("TEMPLATE.md", "SCHEMA.md"):
            continue
        body = CODE.sub("", FOOTER.sub("", pg["text"]))
        for rx in (WIKI, MDLINK):
            for m in rx.finditer(body):
                tgt = m.group(1)
                if tgt.startswith("http"):
                    continue
                dst = resolve(tgt, src)
                if dst is None:
                    add("error", "broken-link", src, f"link to '{tgt}' resolves to nothing")
                elif dst != src:
                    inbound[dst].add(src)

    wiki = {p: pg for p, pg in pages.items() if p.startswith("wiki/")}
    index_text = pages.get("index.md", {}).get("text", "")
    titles = defaultdict(list)
    for p, pg in wiki.items():
        fm = pg["fm"]
        if fm is None or not all(k in fm for k in H["required_frontmatter"]):
            add("error", "bad-frontmatter", p, "needs frontmatter with " + ", ".join(H["required_frontmatter"]))
            fm = fm or {}
        kind = fm.get("type", "")
        if kind == "source" and fm.get("raw") and not (vault / fm["raw"]).exists():
            add("error", "missing-raw", p, f"raw file {fm['raw']} not found")
        if kind in H["cited_types"]:
            cited = fm.get("sources", "").strip("[] ") or "[[sources/" in pg["text"]
            if not cited:
                add("warn", "uncited", p, "no sources: and no [[sources/...]] citation")
            n_src = len({m for m in re.findall(r"\[\[(sources/[^\]|#]+)", pg["text"])} |
                        {s.strip() for s in fm.get("sources", "").strip("[]").split(",") if s.strip()})
            if kind in H["thin_types"] and n_src == 1:
                add("info", "thin", p, "backed by one source")
        if not inbound.get(p):
            add("warn", "orphan", p, "no page links here")
        stem = Path(p).stem
        if stem not in index_text and p not in index_text:
            add("warn", "not-in-index", p, "missing from index.md")
        titles[norm_title(fm.get("title") or stem)].append(p)
    for t, ps in titles.items():
        if len(ps) > 1:
            add("warn", "duplicate-title", ps[0], "same title as " + ", ".join(ps[1:]))

    wiki_blob = "\n".join(pg["text"] for pg in wiki.values())
    for p, pg in pages.items():
        age = (today - day_of(pg["fm"], pg["path"])).days
        if p.startswith("raw/") and pg["path"].stem not in wiki_blob and age > cfg["raw"]:
            add("warn", "stale-raw", p, f"{age} days without a wiki page")
        if inbox_dir and p.startswith(inbox_dir + "/") and age > cfg["inbox"]:
            add("warn", "stale-inbox", p, f"{age} days in inbox")
        if idea_dir and p.startswith(idea_dir + "/") and Path(p).name != "TEMPLATE.md" and (pg["fm"] or {}).get("status", "") == H["idea_open_status"] and age > cfg["idea"]:
            add("warn", "stuck-idea", p, f"status {H['idea_open_status']} for {age} days, decide: test or kill")

    newest = max((pg["path"].stat().st_mtime for pg in wiki.values()), default=0)
    g = vault / "GRAPH.md"
    if wiki and not g.exists():
        add("warn", "stale-graph", "GRAPH.md", "missing, run knowledge-graph")
    elif wiki and newest - g.stat().st_mtime > H["graph_stale_days"] * 86400:
        add("warn", "stale-graph", "GRAPH.md", f"{int((newest - g.stat().st_mtime) / 86400)} days older than newest wiki page")

    unrev = sum(1 for pg in wiki.values() if (pg["fm"] or {}).get("reviewed", "false") != "true")
    if wiki:
        add("info", "unreviewed", "wiki/", f"{unrev}/{len(wiki)} pages reviewed: false ({unrev / len(wiki):.0%})")
    logs = re.findall(r"^## \[(\d{4}-\d{2}-\d{2})\]", pages.get("log.md", {}).get("text", ""), re.M)
    if logs:
        add("info", "quiet-log", "log.md", f"last entry {(today - date.fromisoformat(max(logs))).days} days ago")

    E = sum(i["severity"] == "error" for i in issues)
    W = sum(i["severity"] == "warn" for i in issues)
    score = max(0, 100 - H["error_penalty"] * E - H["warn_penalty"] * W)
    result = {"vault": str(vault), "date": today.isoformat(), "pages": len(pages), "wiki_pages": len(wiki),
              "score": score, "errors": E, "warnings": W, "issues": issues}
    if a.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"vault health {score}/100  ({len(pages)} pages, {len(wiki)} wiki, {E} errors, {W} warnings)")
        for sev in ("error", "warn", "info"):
            group = [i for i in issues if i["severity"] == sev]
            if group:
                print(f"\n{sev.upper()} ({len(group)})")
                for i in group:
                    print(f"  {i['check']:<16} {i['path']}: {i['detail']}")
    if a.fail_on == "error" and E or a.fail_on == "warn" and (E or W):
        sys.exit(1)


if __name__ == "__main__":
    main()
