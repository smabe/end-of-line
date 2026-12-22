#!/usr/bin/env python3
"""Build the wheel somebody would install and check the skills in it.

An editable install finds every file in the working tree, so neither it nor the
test suite notices a file that is missing from the wheel. This builds one,
compares its skill files with `end_of_line/skills_files.json`, installs it into
an empty environment, and compares what its `clu install-skill` writes into an
empty home with the same list.

The wheel is built from what Git has staged, which is what a commit would hold;
run `git add` first. pip downloads setuptools, so this needs the network, which
is why it is not part of the test suite.

`.github/workflows/refresh-plan-skill.yml` runs this, and shows the printed
list in the pull request it opens when a check fails.

Usage: python3 scripts/check_wheel.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA = {
    "skills_files.json",
    "skills_manifest.json",
    "skills_licenses/plan-skill/LICENSE",
    "skills_licenses/plan-skill/NOTICE.md",
}


def differences(where: str, found: set[str], wanted: set[str]) -> list[str]:
    return [
        *(f"missing from {where}: {path}" for path in sorted(wanted - found)),
        *(f"not listed, but in {where}: {path}" for path in sorted(found - wanted)),
    ]


def check(tmp: Path) -> list[str]:
    """What is wrong with the wheel; its skill files are printed either way."""
    source = tmp / "source"
    export = ["git", "checkout-index", "-a", f"--prefix={source}/"]
    subprocess.run(export, cwd=REPO_ROOT, check=True)
    package = source / "end_of_line"
    listing = json.loads((package / "skills_files.json").read_text())["skills"]
    modes = {f"{n}/{p}": mode for n, e in listing.items() for p, mode in e["files"].items()}

    pip = [sys.executable, "-m", "pip", "--quiet", "--disable-pip-version-check"]
    subprocess.run([*pip, "wheel", "--no-deps", "-w", str(tmp), str(source)], check=True)
    (wheel,) = tmp.glob("*.whl")
    with zipfile.ZipFile(wheel) as archive:
        packed = {n.removeprefix("end_of_line/") for n in archive.namelist()}
    print("\n".join(sorted(p for p in packed if p.startswith("skills/"))))
    problems = differences(
        "the wheel",
        {p for p in packed if p.startswith(("skills/", "skills_"))},
        {f"skills/{path}" for path in modes} | DATA,
    )
    if problems:
        return problems

    subprocess.run([sys.executable, "-m", "venv", str(tmp / "venv")], check=True)
    bin_ = tmp / "venv" / "bin"
    subprocess.run([str(bin_ / "python"), *pip[1:], "install", "--no-deps", str(wheel)], check=True)
    home = tmp / "home"
    home.mkdir()
    subprocess.run(
        [str(bin_ / "clu"), "install-skill", "--no-claude-md-note"],
        cwd=home,
        # Nothing else: with a PYTHONPATH, clu could come from somewhere else.
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(tmp / "config"),
        },
        stdout=subprocess.DEVNULL,
        check=True,
    )
    skills = home / ".claude" / "skills"
    installed = {str(p.relative_to(skills)): p for p in skills.rglob("*") if p.is_file()}
    problems = differences("the installed skills", set(installed), set(modes))
    for path in sorted(installed.keys() & modes.keys()):
        if installed[path].read_bytes() != (package / "skills" / path).read_bytes():
            problems.append(f"installed with other content: {path}")
        if bool(installed[path].stat().st_mode & 0o100) != (modes[path] == "755"):
            problems.append(f"installed with the wrong executable bit: {path}")
    return problems


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        problems = check(Path(tmp).resolve())
    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    if not problems:
        print("The wheel holds exactly the listed skill files, and clu installs them all.")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
