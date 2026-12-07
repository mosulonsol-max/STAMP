import json
import tempfile
import unittest
from pathlib import Path

from scripts.stamp_qwen_autonomous import allowed_paths, recorded_evidence, source_excerpt


class QwenAutonomousPolicyTests(unittest.TestCase):
    def test_qwen_can_improve_its_research_tools_but_cannot_change_its_authority(self):
        regression = "tests/test_qwen_autonomous_tool.py"
        self.assertTrue(allowed_paths({"src/stamp_qwen_research.py", regression}))
        self.assertTrue(allowed_paths({"src/context_prediction.py", regression}))
        for protected in (
            "scripts/stamp_qwen_autonomous.py",
            "src/stamp_development_policy.py",
            "src/coding_agent_worker.py",
            "src/model_governor.py",
            ".github/workflows/stamp-qwen-autonomous.yml",
            "requirements.txt",
        ):
            with self.subTest(path=protected):
                self.assertFalse(allowed_paths({protected, regression}))
        self.assertFalse(allowed_paths({"src/stamp_qwen_research.py"}))

    def test_focus_excerpts_reach_behavior_beyond_the_header(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "src").mkdir()
            (root / "src/stamp_pool.py").write_text("# header\n" * 180 +
                "def recover_closed_candles(record):\n    return record\n")
            excerpt = source_excerpt("src/stamp_pool.py", root)
        self.assertEqual(excerpt["line"], 181)
        self.assertTrue(excerpt["text"].startswith("def recover_closed_candles("))
        self.assertNotIn("# header", excerpt["text"])

    def test_planner_reads_failures_and_uses_only_summary_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "data").mkdir()
            (root / "data/workflow_health.json").write_text(json.dumps({
                "steps": {"monitor": "failure"}, "full_log": "not exposed",
            }))
            (root / "data/learning_controller.json").write_text(json.dumps({
                "horizons": {"1h": {"validation_samples": 20, "validation_trace": ["not exposed"]}},
            }))
            evidence = recorded_evidence(root)
        self.assertEqual(evidence["workflow"]["steps"], {"monitor": "failure"})
        self.assertEqual(evidence["learning"]["1h"]["validation_samples"], 20)
        self.assertNotIn("not exposed", json.dumps(evidence))
