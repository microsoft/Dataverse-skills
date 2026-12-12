# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.
"""Verify ADO PR evaluation pipelines supply LocalEvalRunner usage-tracking metadata (LER #753)."""

from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]
PR_PIPELINE = ROOT / ".azdo" / "DataversePluginEvals_PR.yml"
PR_MIGRATED = ROOT / ".azdo" / "DataversePluginEvals_PR_Migrated.yml"
BES_MAX_STRING_LEN = 256


class PrEvalUsageTrackingTests(unittest.TestCase):
    def test_pr_pipeline_passes_required_ler_usage_tracking_metadata(self):
        text = PR_PIPELINE.read_text(encoding="utf-8")
        self.assertNotIn("publishEvaluationGateEvents", text)

        doc = yaml.safe_load(text)
        execute_steps = [
            step
            for step in doc.get("steps", [])
            if isinstance(step, dict)
            and isinstance(step.get("template"), str)
            and "BicEval-ExecuteTemplate.yml@LocalEvalRunner" in step["template"]
        ]
        self.assertEqual(len(execute_steps), 1)
        params = execute_steps[0]["parameters"]

        self.assertEqual(params.get("serviceName"), "DataverseSkillsPlugin")
        self.assertEqual(params.get("team"), "Dataverse Skills")
        self.assertEqual(params.get("agentName"), "DataverseSkillsPlugin")
        self.assertEqual(params.get("pipelineType"), "PR")

        for field in ("serviceName", "team", "agentName"):
            value = params[field]
            self.assertIsInstance(value, str)
            self.assertEqual(value, value.strip())
            self.assertGreater(len(value), 0)
            self.assertLessEqual(len(value), BES_MAX_STRING_LEN)

    def test_migrated_pr_pipeline_extends_shared_gate_without_deprecated_flag(self):
        text = PR_MIGRATED.read_text(encoding="utf-8")
        self.assertNotIn("publishEvaluationGateEvents", text)
        doc = yaml.safe_load(text)
        self.assertEqual(
            doc.get("extends", {}).get("template"),
            "evals/.pipelines/templates/dataverse-skills-pr-gate.yml@dataversePlugin",
        )


if __name__ == "__main__":
    unittest.main()
