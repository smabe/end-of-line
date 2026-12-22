#!/usr/bin/env python3
"""Bring clu's copy of the plan-skill set up to a commit of plan-skill.

Takes every file that commit holds in the folders of the `plan-skill` group,
except evals and test fixtures, together with plan-skill's license and credits.
From them it rebuilds those skills' part of `end_of_line/skills_files.json`,
deletes the files that are gone, and runs `scripts/gen_skill_manifest.py`. So a
file that is new in plan-skill ships without anybody listing it.

The files are read from Git's objects and never from the working tree: an
uncommitted or untracked file cannot get into a release, and the recorded commit
is where the files really come from. Nothing of plan-skill is executed.

When clu already has every file, nothing changes, the recorded commit included:
it is the last commit clu took something from, not the newest one.

`.github/workflows/refresh-plan-skill.yml` runs this, checks the result and commits it.
By hand, on a clean tree, it does the same:

    python3 scripts/refresh_plan_skill.py ~/projects/plan-skill
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE = REPO_ROOT / "end_of_line"
FILE_LIST = PACKAGE / "skills_files.json"
GROUP = "plan-skill"
# Folders of plan-skill's own evals and test data, at any depth.
NOT_SHIPPED = {"evals", "fixtures"}
# The packaging block takes each path as a pattern between double quotes.
PLAIN_PATH = re.compile(r"[A-Za-z0-9._/-]+")
NOTICES = ("LICENSE", "NOTICE.md")


class Checkout:
    """One commit of a plan-skill checkout, read from Git's objects."""

    def __init__(self, root: Path, revision: str) -> None:
        self.root = root
        self.commit = self._git("rev-parse", "--verify", f"{revision}^{{commit}}").decode().strip()

    def _git(self, *argv: str) -> bytes:
        run = subprocess.run(["git", "-C", str(self.root), *argv], capture_output=True)
        if run.returncode:
            raise SystemExit(f"error: {self.root}: {run.stderr.decode(errors='replace').strip()}")
        return run.stdout

    def files(self, folder: str) -> dict[str, str]:
        """The files under `folder`, path inside it -> octal mode."""
        found = {}
        listing = self._git("ls-tree", "-r", "-z", "--full-tree", self.commit, f"{folder}/")
        for entry in listing.decode().split("\0")[:-1]:
            # `<mode> blob <id>\t<path>`, the mode of a plain file being 100644 or 100755.
            meta, _, path = entry.partition("\t")
            if NOT_SHIPPED & set(path.split("/")[:-1]):
                continue
            mode = meta.split()[0]
            if mode not in ("100644", "100755"):
                raise SystemExit(f"error: {path} is a link or a submodule, which clu cannot ship")
            if not PLAIN_PATH.fullmatch(path):
                raise SystemExit(f"error: {path} has a character clu's packaging cannot name")
            found[path.removeprefix(f"{folder}/")] = mode[-3:]
        if "SKILL.md" not in found:
            raise SystemExit(f"error: {folder}/SKILL.md is not in {self.commit}")
        return dict(sorted(found.items(), key=lambda item: (item[0] != "SKILL.md", item[0])))

    def read(self, path: str) -> bytes:
        return self._git("cat-file", "blob", f"{self.commit}:{path}")


def is_current(target: Path, body: bytes, mode: str) -> bool:
    if not target.is_file() or target.read_bytes() != body:
        return False
    return bool(target.stat().st_mode & 0o100) == (mode == "755")


def write(target: Path, body: bytes, mode: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    target.chmod(int(mode, 8))


def delete(folder: Path, path: str) -> None:
    """Delete one file, and each folder inside `folder` that it leaves empty."""
    target = folder / path
    target.unlink(missing_ok=True)
    for parent in target.relative_to(folder).parents[:-1]:
        try:
            (folder / parent).rmdir()
        except OSError:  # not empty
            break


def refresh(upstream: Checkout) -> bool:
    """Take over the commit's files. False when clu has them all already."""
    listing = json.loads(FILE_LIST.read_text())
    wanted = {
        PACKAGE / "skills_licenses" / GROUP / notice: (upstream.read(notice), "644")
        for notice in NOTICES
    }
    dropped: list[tuple[Path, str]] = []
    for name in listing["groups"][GROUP]:
        folder = PACKAGE / "skills" / name
        entry = listing["skills"][name]
        shipped, entry["files"] = entry["files"], upstream.files(f"skills/{name}")
        dropped += [(folder, path) for path in shipped.keys() - entry["files"].keys()]
        for path, mode in entry["files"].items():
            wanted[folder / path] = (upstream.read(f"skills/{name}/{path}"), mode)
    changed = bool(dropped) or not all(is_current(path, *file) for path, file in wanted.items())
    if changed:
        for name in listing["groups"][GROUP]:
            listing["skills"][name]["source"]["commit"] = upstream.commit
        # Deleted first: a dropped file may stand where a folder has to go. On a
        # case-insensitive disk it may also be a new file's old spelling, so what
        # needs writing is only known afterwards. The list is written between the
        # two, so that the next run completes one that was interrupted.
        for folder, path in dropped:
            delete(folder, path)
        FILE_LIST.write_text(json.dumps(listing, indent=2) + "\n")
        for path, file in wanted.items():
            if not is_current(path, *file):
                write(path, *file)
    generator = Path(__file__).with_name("gen_skill_manifest.py")
    subprocess.run([sys.executable, str(generator)], check=True)
    return changed


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("checkout", type=Path, help="a clone of plan-skill, bare or not")
    ap.add_argument("--commit", default="HEAD", help="what to take instead of the clone's HEAD")
    args = ap.parse_args()

    upstream = Checkout(args.checkout, args.commit)
    if refresh(upstream):
        print(f"clu's copy is now that of plan-skill {upstream.commit}")
    else:
        print(f"clu already has every file of plan-skill {upstream.commit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
