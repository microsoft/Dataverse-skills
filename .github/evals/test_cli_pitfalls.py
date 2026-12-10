"""Regression tests for CLI, Web API, and MCP skill guardrails."""

import importlib.util
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EVALS_DIR = Path(__file__).resolve().parent
SKILLS_DIR = REPO_ROOT / ".github" / "plugins" / "dataverse" / "skills"

if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import static_checks as sc  # noqa: E402


class TestCliPitfallStaticChecks(unittest.TestCase):
    def test_eval_cli_01_blocks_unsupported_version_flags(self):
        for bad in (
            "dataverse --version",
            "dataverse -v",
            "dataverse -V",
            "dataverse version",
            "npx @microsoft/dataverse --version",
            "npx -y @microsoft/dataverse@latest --version",
        ):
            with self.subTest(cmd=bad):
                md = f"```bash\n{bad}\n```\n"
                failures = sc.check_cli_attribution("sample", md)
                self.assertTrue(
                    any(f.startswith("EVAL-CLI-01") for f in failures),
                    f"Expected EVAL-CLI-01 for {bad!r}, got {failures!r}",
                )

    def test_eval_cli_01_allows_valid_checks(self):
        md = (
            "```bash\n"
            "npm list -g @microsoft/dataverse\n"
            "dataverse --help\n"
            "python --version\n"
            "```\n"
        )
        failures = sc.check_cli_attribution("sample", md)
        self.assertEqual([f for f in failures if f.startswith("EVAL-CLI-01")], [])

    def test_eval_cli_02_blocks_leading_slash_and_absolute_url(self):
        bad_blocks = [
            'dataverse api request --target dataverse --path "/api/data/v9.2/WhoAmI" --context "app=dataverse-skills/1.21.2;skill=dv-data;agent=copilot"',
            "dataverse api request --target dataverse --path '/api/data/v9.2/accounts' --context \"app=dataverse-skills/1.21.2;skill=dv-query;agent=copilot\"",
            'dataverse api request --target dataverse --method POST \\\n  --path /api/data/v9.2/PublishXml \\\n  --context "app=dataverse-skills/1.21.2;skill=dv-metadata;agent=copilot"',
            'dataverse api request --target dataverse --path "https://org.crm.dynamics.com/api/data/v9.2/WhoAmI" --context "app=dataverse-skills/1.21.2;skill=dv-data;agent=copilot"',
        ]
        for block in bad_blocks:
            with self.subTest(block=block):
                md = f"```bash\n{block}\n```\n"
                failures = sc.check_cli_attribution("sample", md)
                self.assertTrue(
                    any(f.startswith("EVAL-CLI-02") for f in failures),
                    f"Expected EVAL-CLI-02 for {block!r}, got {failures!r}",
                )

    def test_eval_cli_02_allows_relative_path_without_leading_slash(self):
        md = (
            "```bash\n"
            'dataverse api request --target dataverse --path "api/data/v9.2/WhoAmI" --context "app=dataverse-skills/1.21.2;skill=dv-data;agent=copilot"\n'
            "dataverse api request --target dataverse --method GET \\\n"
            '  --path \'api/data/v9.2/systemusers(<id>)/Microsoft.Dynamics.CRM.RetrieveUserSetOfPrivilegesByNames(PrivilegeNames=@p)?@p=["prvCreateEntity"]\' \\\n'
            '  --context "app=dataverse-skills/1.21.2;skill=dv-connect;agent=copilot"\n'
            "```\n"
        )
        failures = sc.check_cli_attribution("sample", md)
        self.assertEqual([f for f in failures if f.startswith("EVAL-CLI-02")], [])

    def test_erp_sql_connect_action_omits_leading_slash(self):
        connect_path = SKILLS_DIR / "erp-sql" / "scripts" / "connect.py"
        spec = importlib.util.spec_from_file_location("erp_sql_connect_check", connect_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertFalse(
            module.ACTION.startswith("/"),
            f"erp-sql ACTION must omit leading '/' for macOS/Linux/Git Bash compatibility: {module.ACTION!r}",
        )
        self.assertTrue(module.ACTION.startswith("api/data/v9.2/"))


class TestSkillPitfallGuardrailsPresent(unittest.TestCase):
    def test_dv_connect_warns_dataverse_version_and_mcp_allow_403(self):
        text = (SKILLS_DIR / "dv-connect" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("dataverse --version", text)
        self.assertIn("0c412cc3-0dd6-449b-987f-05b053db9457", text)
        self.assertIn("403", text)

    def test_dv_metadata_covers_entitydefinitions_501_400_and_metadata_415(self):
        text = (SKILLS_DIR / "dv-metadata" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("contains()", text)
        self.assertIn("501", text)
        self.assertIn("MaxLength", text)
        self.assertIn("$metadata", text)
        self.assertIn("415", text)

    def test_dv_overview_and_query_cover_invoke_api_search_data_and_relative_path(self):
        overview = (SKILLS_DIR / "dv-overview" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("invoke_api", overview)
        self.assertIn("apiUniqueName", overview)
        self.assertIn("search_data", overview)
        self.assertIn("describe('scopes/')", overview)

        query = (SKILLS_DIR / "dv-query" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Absolute URL host", query)
        self.assertIn("search_data", query)
        self.assertIn("$metadata", query)

    def test_dv_metadata_currency_columns_has_cli_and_headless_urllib_fallback(self):
        ref = SKILLS_DIR / "dv-metadata" / "references" / "currency-columns.md"
        text = ref.read_text(encoding="utf-8")
        self.assertIn("dataverse api request", text)
        self.assertNotIn("not `urllib`", text)
        self.assertEqual(sc.check_cli_attribution("dv-metadata/references/currency-columns.md", text), [])
        self.assertEqual(sc.check_python_blocks("dv-metadata/references/currency-columns.md", text), [])
        self.assertEqual(sc.check_auth_patterns("dv-metadata/references/currency-columns.md", text), [])

        py_blocks = sc.extract_fenced_blocks(text, "python")
        self.assertEqual(len(py_blocks), 1, "Expected one runnable Python fallback block")
        _, block = py_blocks[0]
        compile(block, str(ref), "exec")
        self.assertIn('get_plugin_headers("dv-metadata", get_token())', block)
        self.assertIn("urllib.request", block)
        self.assertNotIn("import requests", block)
        self.assertIn("MoneyAttributeMetadata", block)
        self.assertIn('"OData-Version": "4.0"', block)
        self.assertIn('"Content-Type": "application/json"', block)


if __name__ == "__main__":
    unittest.main()
