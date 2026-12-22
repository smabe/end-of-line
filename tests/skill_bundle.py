"""A fixture bundle: what clu ships, built in a temp dir instead of the package.

`FixtureBundle` writes the three things `skill_sync` reads from the package —
`skills/`, `skills_files.json` and `skills_manifest.json` — and points
`skill_sync.package_root` at them, so a test can ship several versions of a
skill without touching the real ones. Holds no tests.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import unittest
from collections.abc import Mapping
from pathlib import Path
from unittest import mock

from end_of_line import skill_sync

# One skill's files: path inside the skill folder -> content, or
# (content, mode) for a file that is not a plain 644.
SkillFiles = Mapping[str, bytes | tuple[bytes, str]]


class FixtureBundle:
    def __init__(self, case: unittest.TestCase, root: Path) -> None:
        self.root = root
        self.manifest: dict[str, list[str]] = {}
        root.mkdir(parents=True)
        patcher = mock.patch.object(skill_sync, "package_root", return_value=root)
        patcher.start()
        case.addCleanup(patcher.stop)

    def ship(
        self, skills: Mapping[str, SkillFiles], groups: Mapping[str, list[str]] | None = None
    ) -> None:
        """Release a version: replaces the bundle, and adds its fingerprints to
        the ones every earlier version left behind."""
        shutil.rmtree(self.root / "skills", ignore_errors=True)
        listing: dict[str, dict[str, dict[str, str]]] = {}
        for name, entries in skills.items():
            modes: dict[str, str] = {}
            for path, entry in entries.items():
                body, mode = entry if isinstance(entry, tuple) else (entry, "644")
                target = self.root / "skills" / name / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)
                modes[path] = mode
                key = name if path == "SKILL.md" else f"{name}/{path}"
                hashes = self.manifest.setdefault(key, [])
                digest = hashlib.sha256(body).hexdigest()
                if digest not in hashes:
                    hashes.insert(0, digest)
            listing[name] = {"files": modes}
        (self.root / "skills_files.json").write_text(
            json.dumps({"skills": listing, "groups": groups or {}})
        )
        self.write_manifest()

    def write_manifest(self) -> None:
        (self.root / "skills_manifest.json").write_text(json.dumps(self.manifest))
