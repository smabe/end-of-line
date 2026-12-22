#!/usr/bin/env python3
"""Bring what is derived from `end_of_line/skills_files.json` up to date.

`skills_files.json` lists every file of every skill clu ships. From it this
script writes the marked block of `pyproject.toml` that packages those files,
and adds the current content of each one to `end_of_line/skills_manifest.json`.

The manifest answers one question at scan time: *did clu ever ship these
bytes?* An installed file whose hash appears here was written by some version
of clu, however old — so a repair may overwrite it. One whose hash appears
nowhere was edited by a person, and clu leaves it alone. A single "current"
hash could only say "differs", which cannot tell those two apart.

Fingerprints are only ever ADDED to the manifest already on disk. It is the
history; rebuilding it from git instead would, in a shallow clone, reduce it to
one version per file, and every older install would then look hand-edited. For
the same reason the entry of a file that is no longer shipped stays: clu
deletes an installed leftover only when it recognizes it.

Run this BY HAND whenever a bundled skill file changes or the list does, and
commit the result alongside — `tests/test_skill_sync.py` fails when it was
forgotten. Nothing runs it at install time.

Hashes are SHA-256 of the FILE CONTENT. Not `git hash-object`: a blob id is
taken over a NUL-terminated `blob <len>` header plus the content, so it never
equals a hash of the same bytes sitting on disk. Getting that wrong yields a
well-formed manifest in which nothing ever matches — every installed copy
reads as foreign, silently, forever.

Usage: python3 scripts/gen_skill_manifest.py [--check]
       --check exits non-zero if a file on disk is not what this would write.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE = REPO_ROOT / "end_of_line"
FILE_LIST = PACKAGE / "skills_files.json"
MANIFEST = PACKAGE / "skills_manifest.json"
PYPROJECT = REPO_ROOT / "pyproject.toml"
BLOCK = re.compile(r"(    # BEGIN skill files.*\n)(?:.*\n)*?(    # END skill files\n)")


def listed_files() -> list[tuple[str, str]]:
    """(skill, path inside its folder) for every file clu ships."""
    skills = json.loads(FILE_LIST.read_text())["skills"]
    return [(name, path) for name, entry in skills.items() for path in entry["files"]]


def merged_manifest() -> str:
    manifest: dict[str, list[str]] = json.loads(MANIFEST.read_text())
    for name, path in listed_files():
        # The spelling `skill_sync.file_key` looks a file up by.
        key = name if path == "SKILL.md" else f"{name}/{path}"
        current = hashlib.sha256((PACKAGE / "skills" / name / path).read_bytes()).hexdigest()
        hashes = manifest.setdefault(key, [])
        if current not in hashes:
            hashes.insert(0, current)  # newest first
    return json.dumps(manifest, indent=2, sort_keys=True) + "\n"


def packaging_block() -> str:
    lines = "".join(f'    "skills/{name}/{path}",\n' for name, path in listed_files())
    text, found = BLOCK.subn(lambda m: m[1] + lines + m[2], PYPROJECT.read_text())
    if found != 1:
        raise SystemExit(f"{PYPROJECT}: expected one `skill files` block, found {found}")
    return text


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--check",
        action="store_true",
        help="exit non-zero if a generated file is stale; write nothing",
    )
    args = ap.parse_args()

    wanted = {MANIFEST: merged_manifest(), PYPROJECT: packaging_block()}
    stale = [(path, text) for path, text in wanted.items() if path.read_text() != text]
    for path, text in stale:
        if args.check:
            print(f"{path} is stale — re-run {Path(__file__).name}", file=sys.stderr)
        else:
            path.write_text(text)
            print(f"wrote {path}")
    if not stale:
        print("everything is current")
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
