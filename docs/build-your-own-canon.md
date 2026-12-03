# Build your own canon

This pack ships one way to run a vault: seven note types, their folders, a routing order, page shapes for the wiki, and the numbers the health check uses. All of that is a shipped example. The mechanism (verbatim capture, immutable `raw/`, cited wiki pages, proposals instead of silent edits, the scripts) is the part to keep. The type map, the templates and the thresholds are yours to replace, and this page shows how to get them from notes you already have.

## What is baked in

| File | What it holds | Slot that overrides it |
|---|---|---|
| `skills/vault-setup/assets/vault-template/SCHEMA.md` | Folder ownership, routing order, frontmatter, stale-day limits, the type map | Your vault's own `SCHEMA.md`. It is copied once by `init_vault.py` and never overwritten. |
| `new_note.py`, `vault_health.py`, `dream_digest.py` (`TYPES`, `HEALTH`) | Built-in note types, folders and health rules | The `json` block at the end of your `SCHEMA.md`, or `--config FILE` with the same keys (`templates/schema.example.json`) |
| `skills/vault-setup/references/folder-layout.md`, `routing-rules.md` | The shipped layout and routing, as prose for the agent | The tables in your `SCHEMA.md` |
| `skills/capture/references/frontmatter.md` | Required and optional fields per type | The frontmatter section and `health.required_frontmatter` in your `SCHEMA.md` |
| `skills/wiki-ingest/references/page-templates.md` | Shape of source, concept, entity and answer pages | A `## Page shapes` section you add to your `SCHEMA.md`; the agent reads `SCHEMA.md` before every write |
| `ideas/TEMPLATE.md`, `decisions/TEMPLATE.md` in the vault | Sections of an idea and a decision note | Edit them in your vault |
| `skills/dreaming/scripts/dream_digest.py` | What counts as a dreaming candidate: title overlap `0.6` for a merge, `len(srcs) >= 2` for a create, `len(hits) >= 2` and the `LESSON` word list for a promote, `> 30` days for a review, `--max 10` per night | No config key. Edit the literals in `scan()` and the `LESSON` regex at the top of the file; `--max` is a flag |
| `skills/vault-health/references/checks.md` | What each check means and its default numbers | `stale_*_days` in the `SCHEMA.md` frontmatter, `health` keys in the `json` block |

Order of precedence for the scripts: `--config FILE`, then the `json` block in the vault's `SCHEMA.md`, then the built-in defaults. A `types` object replaces the whole type list, so write every type you want to keep. Folder names the scripts do not read from the map: `raw/`, `wiki/`, `wiki/sources/`, `proposals/`, `index.md`, `log.md`, `GRAPH.md`, and `decisions/` in the dreaming merge scan (a renamed decision folder still gets new notes, but dreaming stops comparing its titles).

## Recipe 1. Process: your own schema from 100 of your notes

Inputs: about 100 notes you already wrote, from wherever they live now (an old vault, a notes app export, a chat with yourself). Set 20 aside before you start; they are the test.

1. Sort the other 80 into piles by what you do with the note next: act on it, look it up later, compare it with other notes, or never open it again. Name each pile with the word you already use for it.
2. Drop piles with fewer than five notes into the nearest bigger pile. A type is worth having only if a different action follows from it.
3. For each pile pick a folder and a naming rule: `dated` for things that happen once (a meeting, an idea), `topic` for one page per subject that keeps growing (a person, a method), `day` for a daily log.
4. Write the result into the `json` block of your vault's `SCHEMA.md` under `types`. Example of one added type:
   ```json
   "meeting": {"folder": "meetings", "name": "dated", "frontmatter": {"attendees": "[]"}}
   ```
5. Update the "Who owns what" table and the routing list in the same file so the agent and the scripts agree. Put the most common pile first in the routing order.
6. Set `health.cited_types` to the types whose claims must point at a source, and `health.inbox_type` and `health.idea_type` to the types that should not sit untouched.

Test on the 20 held-out notes. For each one, decide the type yourself first, then ask the agent to route it with only `SCHEMA.md` in context, and run:

```bash
python3 skills/capture/scripts/new_note.py --vault ~/vault --type <type> --title "<title>" --dry-run
```

The schema passes when the agent picks your type for at least 17 of 20 and no note needs a type you did not define. If two types keep getting confused, merge them or rewrite the routing question that separates them.

## Recipe 2. Formats: templates from your best notes

Inputs: your 5 to 10 best notes of one type (the ones you reread and act on), and 3 you never opened again.

1. Outline each good note: headings in order, what each section is for, rough length.
2. Mark the sections every good note has and the weak ones lack. For ideas this is often a cost line and a kill criterion; for decisions, the options that were rejected and why.
3. Write those sections into `ideas/TEMPLATE.md` or `decisions/TEMPLATE.md` in your vault. For wiki pages, add a `## Page shapes` section to `SCHEMA.md` with your version of the shapes in `skills/wiki-ingest/references/page-templates.md`.
4. If a section must always carry a field, add it to the type's `frontmatter` in the `json` block so `new_note.py` writes it on every new note.

Test: rebuild one old good note from the template. If a real section has no place to go, the template is too tight. Then rebuild one weak note: the template should show what is missing in it.

## Recipe 3. Thresholds: from your own vault history

Inputs: four weeks of running the vault, or the file dates of your old notes.

1. Measure how long things really wait: days between saving a source and compiling it, days an inbox note sits before triage, days an idea stays `new`.
2. Set `stale_raw_days`, `stale_inbox_days` and `stale_idea_days` in the `SCHEMA.md` frontmatter a little above your usual wait, so the warning fires for the stuck items and stays quiet in an ordinary week.
3. In the `json` block, set `health.graph_stale_days` to how often your graph job runs plus a margin, and tune `error_penalty` and `warn_penalty` so a vault you consider healthy scores above 80.
4. `footer_threshold` in the frontmatter controls which pages get a "Referenced by" footer. Raise it if most pages get one.

Test: run the health check on the vault as it is today and on a copy from a week you remember as messy.

```bash
python3 skills/vault-health/scripts/vault_health.py --vault ~/vault
python3 skills/vault-health/scripts/vault_health.py --vault ~/vault-messy-copy --fail-on error
```

The messy copy should score clearly lower and list the problems you remember. If both score the same, the thresholds are not measuring anything.

To try a map without touching the vault, copy `templates/schema.example.json`, edit it and pass `--config my-schema.json` to `new_note.py`, `vault_health.py` or `dream_digest.py`. When it works, paste it into the `json` block.

## When to recalibrate

- A type has received no new note for two months, or `inbox/` keeps filling with one kind of note that has no type. Rerun recipe 1 on the last 100 notes.
- You skip the same template section three times in a row. Remove it or make it optional.
- The health report shows the same warning every night and you ignore it. Either fix the cause or move the threshold.
- After a change of work (new job, new project type), rerun recipe 1.

Date each change in `log.md` so a later session can see why the schema moved.

## The shared method

The general loop (collect, extract, write the slot, test on held-out samples, recalibrate) and recipes for other domains are in the shared guide: https://github.com/mavrin-xv/agent-skill-packs/blob/main/docs/build-your-own-canon.md

How the pieces of this pack fit together: [how-it-works.md](how-it-works.md).
