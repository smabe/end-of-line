"""Tests for the clu-plan --task-list auto-arm and clu-monitor's parse rules."""

import pathlib
import unittest

_SKILLS_DIR = pathlib.Path(__file__).parent.parent / "end_of_line" / "skills"
_SKILL_PATH = _SKILLS_DIR / "clu-plan" / "SKILL.md"
_MONITOR_SKILL_PATH = _SKILLS_DIR / "clu-monitor" / "SKILL.md"


class TestTaskListSkillWire(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.content = _SKILL_PATH.read_text()
        cls.monitor_content = _MONITOR_SKILL_PATH.read_text()

    def test_clu_plan_skill_arm_uses_task_list_flag(self):
        self.assertIn(
            "clu watch --project . --plan <slug> --task-list",
            self.content,
        )

    def test_clu_monitor_skill_has_task_protocol_reaction_section(self):
        self.assertIn("Reacting to task-list protocol", self.monitor_content)

    def test_clu_monitor_skill_mentions_task_create_handler(self):
        self.assertIn("TASK_CREATE", self.monitor_content)
        self.assertIn("TaskCreate", self.monitor_content)

    def test_clu_monitor_skill_mentions_task_update_handler(self):
        self.assertIn("TASK_UPDATE", self.monitor_content)
        self.assertIn("TaskUpdate", self.monitor_content)
