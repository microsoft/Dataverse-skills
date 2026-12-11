"""
Static eval suite for Dataverse plugin skill files.

Checks every SKILL.md for code correctness, auth pattern compliance,
cross-skill completeness, and PAC CLI accuracy. Runs with no external
dependencies (stdlib only).

Usage:
    python .github/evals/static_checks.py
    python .github/evals/static_checks.py --skills-dir path/to/skills

Exit code 0 = all checks passed. Exit code 1 = one or more failures.

--- Eval Categories ---

CAT-1  Python Code Block Validity
       Checks that every python-fenced block is runnable as written.
       EVAL-PY-01  sys.path.insert present and ordered before 'from auth import'
       EVAL-PY-04  No all-comment stub blocks
       EVAL-PY-05  get_token() not used in DataverseClient blocks
       EVAL-PY-06  load_env() called before os.environ access

CAT-2  Auth Pattern Compliance
       Checks that auth imports follow the documented pattern.
       EVAL-AUTH-01  No 'from scripts.auth import' pattern
       EVAL-AUTH-02  Every get_token/urllib block must justify why SDK is not used

CAT-3  PAC CLI Accuracy
       Checks for known-bad PAC CLI invocations.
       EVAL-PAC-02  No 'pac --version' invocations

CAT-4  Skill Structure & Discoverability
       Checks that every skill has the structural elements agents need to
       discover and route to it correctly. Anchored to Anthropic's Skills
       authoring guidance: description is a single descriptive sentence with
       an inline 'Use when ...' clause, third-person, max 1024 chars.
       EVAL-STRUCT-01  Frontmatter has required 'name' and 'description' fields
       EVAL-STRUCT-02  Frontmatter 'name' matches the skill directory name
       EVAL-STRUCT-03  Description contains a 'Use when' routing hint
       EVAL-STRUCT-04  Description is <= 1024 chars (Anthropic spec hard limit)
       EVAL-STRUCT-06  Description has a "Don't use for ..." negative boundary
       EVAL-STRUCT-05  Frontmatter parses as valid YAML (catches unquoted colons,
                       malformed mappings, and other syntax errors that break the
                       skill manifest on GitHub and at plugin-load time)

CAT-5  Cross-Skill Completeness
       Checks that skills reference each other correctly and that the
       overview index stays in sync with the actual skill set.
       EVAL-COMPLETE-01  Skill Boundaries section present in every non-exempt skill
       EVAL-COMPLETE-02  Skill Boundaries cross-references point to real skill names
       EVAL-COMPLETE-03  dv-overview Available Skills table lists every skill directory
       EVAL-COMPLETE-04  No skill references the removed 'dv-python-sdk' skill
       EVAL-COMPLETE-05  README.md skill count matches actual number of skill directories

CAT-6  dv-admin Allowlist Enforcement
       Checks that the settings allowlist in dv-admin keeps its refusal semantics
       and covers every backend key it claims to cover. Regression guard against
       silent allowlist drift (keys disappearing, denylist becoming vague, or
       the refusal directive being softened).
       EVAL-ALLOW-01  dv-admin has an 'Allowed settings' heading
       EVAL-ALLOW-02  Allowlist text contains the refusal directive ('must be refused')
       EVAL-ALLOW-03  Known out-of-scope settings are named as explicit denylist examples
       EVAL-ALLOW-04  Every expected allowlisted backend key is present in dv-admin
       
CAT-7  Manifest Version Consistency
       Checks that the plugin version matches across all marketplace and plugin
       manifest files and scripts/auth.py, preventing drift when version bumps miss a file.
    EVAL-VERSION-01  All fourteen version fields match (11 files, 14 fields total)
       EVAL-VERSION-02  Version format is valid semver (x.y.z)

CAT-8  Skill Token Budget (Anthropic Skills spec)
     Anthropic's published skills loading model — Level 1 (frontmatter, always
     loaded across every interaction) ~100 tokens; Level 2 (body, loaded on
       trigger) <5k tokens; Level 3 (`references/`, loaded on demand) unlimited.
       EVAL-BUDGET-01  Frontmatter <= 200 tokens (Level 1, with headroom)
       EVAL-BUDGET-02  Body       <= 5,000 tokens (Level 2 cap), measured as the
                       larger of tiktoken and chars/4 so the verdict does not
                       depend on whether tiktoken is installed
       EVAL-BUDGET-03  Skills with body > 4,000 tokens must have a `references/`
                       subfolder (forces Level 3 split before Level 2 fills up)
       EVAL-BUDGET-04  Body       <= 22,000 bytes (Antigravity truncates at 24,000)

CAT-9  Manifest Description Consistency
       Checks that the plugin description matches across all plugin.json
       manifests and the plugins[0].description of every marketplace.json,
       so a description edit can't land in one manifest and miss the others.
             (Marketplace metadata.description and Antigravity's concise listing
             description are intentionally distinct and are not compared.)
       EVAL-DESC-01  Plugin description identical across all manifests

CAT-10 Manifest Asset References
       Checks that relative 'logo' paths in plugin manifests resolve to files
       that actually exist, so an icon can't silently 404 in the marketplace.
       EVAL-ASSET-01  Every relative logo path points to an existing file

CAT-11 Deprecated SDK Read API Gate
       Hard gate against deprecated GA-SDK read APIs drifting back into a taught
       code sample. On the GA SDK (>=1.0.0): records.get() -> records.list() /
       list_pages() / retrieve(); dataframe.get() -> query.builder(t).select(...)
       .execute().to_dataframe(); execute(by_page=True) -> execute_pages().
       Regex-based so whitespace variants are caught. Only python fenced code
       blocks are scanned (SKILL.md and references/), so prose deprecation notes
       are fine.
       EVAL-DEPRECATED-01  No python code block calls a deprecated read API

CAT-12 CLI Attribution & Guardrails
    Checks Dataverse CLI shell examples (SKILL.md and references/) for
    telemetry attribution and known cross-platform/hallucinated-flag pitfalls.
    EVAL-CONTEXT-01  No dataverse data/api/org/env/erp example missing --context
    EVAL-CLI-01      No 'dataverse --version', '-v', or 'version' invocation
    EVAL-CLI-02      No leading '/' or absolute URL on 'dataverse api request --path'

CAT-13 Antigravity Plugin
    Checks the native manifest and host attribution required for direct
    installation from the canonical plugin directory.
    EVAL-ANTIGRAVITY-01  Native manifest matches canonical identity
    EVAL-ANTIGRAVITY-02  auth.py allows Antigravity attribution
    EVAL-ANTIGRAVITY-03  README installs the canonical plugin directory
    EVAL-ANTIGRAVITY-04  MCP guidance has path, server name, and attribution
    EVAL-ANTIGRAVITY-05  Plugin-scoped mcp_config.json is pinned and matches docs
    EVAL-ANTIGRAVITY-06  Bundled SVG logo is square and at least 128px

CAT-14 Gemini Extension
    Checks the canonical Gemini manifest, settings, MCP declaration,
    attribution, package layout, and repository installation command.
    EVAL-GEMINI-01  Manifest settings and MCP declaration are valid
    EVAL-GEMINI-02  Canonical package is complete with a matching root manifest
    EVAL-GEMINI-03  README installs from the public repository
"""

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    import tiktoken
    _ENCODER = tiktoken.get_encoding("cl100k_base")
except ImportError:
    _ENCODER = None

try:
    import yaml
    _YAML = yaml
except ImportError:
    _YAML = None


def count_tokens(text):
    """Token count using the cl100k_base encoder (matches Claude's input units).
    Falls back to a 4-chars-per-token approximation if tiktoken is unavailable."""
    if _ENCODER is not None:
        return len(_ENCODER.encode(text))
    return max(1, len(text) // 4)

# Skills that intentionally have no Skill Boundaries table.
NO_BOUNDARIES_EXEMPT = {"dv-overview", "dv-connect"}

# Skills exempt from CAT-8.3 (the references/ split nudge): orchestration / index
# skills are loaded as one routing surface and don't have a natural "long workflow"
# to extract. Hard cap (CAT-8.2) still applies.
NO_REFERENCES_NUDGE_EXEMPT = {"dv-overview"}

# Anthropic's Skills spec hard limit on the description field (per docs.claude.com).
DESCRIPTION_CHAR_LIMIT = 1024


def extract_fenced_blocks(text, lang="python"):
    """Return list of (index, content) for fenced blocks of the given language."""
    pattern = rf"```{re.escape(lang)}[^\n]*\n(.*?)```" if lang else r"```\w*[^\n]*\n(.*?)```"
    return list(enumerate(re.findall(pattern, text, re.DOTALL), start=1))


def parse_frontmatter(text):
    """Return the YAML frontmatter block as a raw string, or None if absent."""
    m = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
    return m.group(1) if m else None


# ---------------------------------------------------------------------------
# CAT-1  Python Code Block Validity
# ---------------------------------------------------------------------------

def check_python_blocks(name, text):
    failures = []
    python_blocks = extract_fenced_blocks(text, "python")

    for i, block in python_blocks:
        label = f"{name} python-block-{i}"

        # EVAL-PY-01: sys.path.insert must precede 'from auth import'
        if "from auth import" in block:
            lines = block.splitlines()
            auth_idx = next((j for j, l in enumerate(lines) if "from auth import" in l), None)
            path_idx = next((j for j, l in enumerate(lines) if "sys.path.insert" in l), None)
            if path_idx is None:
                failures.append(
                    f"EVAL-PY-01 [{label}] 'from auth import' present but no sys.path.insert"
                )
            elif path_idx > auth_idx:
                failures.append(
                    f"EVAL-PY-01 [{label}] sys.path.insert appears after 'from auth import'"
                )

        # EVAL-PY-04: no all-comment stub blocks
        non_blank = [l for l in block.splitlines() if l.strip()]
        if non_blank and all(l.strip().startswith("#") for l in non_blank):
            failures.append(
                f"EVAL-PY-04 [{label}] block is all comments -- "
                f"replace stub with runnable code or remove the python fence"
            )

        # EVAL-PY-05: get_token() must not appear in SDK blocks
        if "DataverseClient(" in block and "get_token" in block:
            failures.append(
                f"EVAL-PY-05 [{label}] get_token() used in block containing DataverseClient() -- "
                f"use get_client() for SDK operations"
            )

        # EVAL-PY-06: load_env() must precede os.environ access (except notebook blocks)
        if "os.environ[" in block and "load_env" not in block:
            if "InteractiveBrowserCredential" not in block:
                failures.append(
                    f"EVAL-PY-06 [{label}] os.environ accessed without calling load_env() first"
                )

    return failures


# ---------------------------------------------------------------------------
# CAT-11  Deprecated SDK Read API Gate
# ---------------------------------------------------------------------------

# Deprecated GA-SDK read APIs (regex so whitespace variants like ".records.get ("
# or a newline before "(" are still caught). Each entry: (pattern, label, fix).
_DEPRECATED_READ_PATTERNS = [
    (
        re.compile(r"\.records\.get\s*\("),
        "records.get(",
        "use records.list() (flat), records.list_pages() (streaming), or records.retrieve() (single by GUID)",
    ),
    (
        re.compile(r"\.dataframe\.get\s*\("),
        "dataframe.get(",
        "use client.query.builder(table).select(...).execute().to_dataframe()",
    ),
    (
        re.compile(r"\.execute\s*\(\s*by_page\s*="),
        "execute(by_page=...)",
        "use .execute_pages() for lazy per-page iteration",
    ),
]


def check_deprecated_read_api(name, text):
    """EVAL-DEPRECATED-01: deprecated GA-SDK read APIs must not appear in python code blocks.

    On the GA SDK (>=1.0.0) these read APIs are deprecated:
      - records.get()          -> records.list() / list_pages() / retrieve()
      - dataframe.get()        -> query.builder(t).select(...).execute().to_dataframe()
      - execute(by_page=True)  -> execute_pages()
    Only python fenced blocks are scanned, so a prose migration note
    ("dataframe.get() is deprecated; use ...") is fine.
    """
    failures = []
    for i, block in extract_fenced_blocks(text, "python"):
        for pattern, label, fix in _DEPRECATED_READ_PATTERNS:
            if pattern.search(block):
                failures.append(
                    f"EVAL-DEPRECATED-01 [{name} python-block-{i}] uses deprecated "
                    f"'{label}' -- {fix} on the GA SDK"
                )
    return failures


# ---------------------------------------------------------------------------
# CAT-2  Auth Pattern Compliance
# ---------------------------------------------------------------------------

def check_auth_patterns(name, text):
    failures = []
    python_blocks = extract_fenced_blocks(text, "python")

    for i, block in python_blocks:
        label = f"{name} python-block-{i}"

        # EVAL-AUTH-01: no 'from scripts.auth import'
        if "from scripts.auth import" in block:
            failures.append(
                f"EVAL-AUTH-01 [{label}] 'from scripts.auth import' is wrong -- "
                f"use sys.path.insert + 'from auth import'"
            )

        # EVAL-AUTH-02: get_token/urllib blocks must justify why the raw fallback
        # is used. Accurate fallback framing (unbound action / SDK gap / fallback)
        # is accepted so authors need NOT write a false "SDK does not support X"
        # claim just to pass this gate -- that forcing produced stale claims.
        uses_raw_http = ("get_token" in block or "urllib.request" in block)
        if uses_raw_http:
            has_justification = any(
                marker in block
                for marker in [
                    "SDK cannot",
                    "SDK can't",
                    "SDK does not support",
                    "WRONG",
                    "fallback",
                    "unbound action",
                    "no SDK method",
                    "SDK gap",
                    "last resort",
                    "global option set",
                ]
            )
            if not has_justification:
                failures.append(
                    f"EVAL-AUTH-02 [{label}] uses get_token/urllib without justification "
                    f"comment -- add a reason (e.g. '# fallback: unbound action, no SDK method')"
                )

    return failures


# ---------------------------------------------------------------------------
# CAT-3  PAC CLI Accuracy
# ---------------------------------------------------------------------------

def check_pac_cli(name, text):
    failures = []
    bash_blocks = (
        extract_fenced_blocks(text, "bash")
        + extract_fenced_blocks(text, "sh")
        + extract_fenced_blocks(text, "")
    )

    # EVAL-PAC-02: pac --version must not appear anywhere
    for _i, block in bash_blocks:
        if "pac --version" in block:
            failures.append(
                f"EVAL-PAC-02 [{name}] 'pac --version' found -- "
                f"use 'pac' (banner) to check installation, not 'pac --version'"
            )
            break  # one report per file is enough

    return failures


# ---------------------------------------------------------------------------
# CAT-12  Connect flow: reconnect shortcut must not mutate packages
# ---------------------------------------------------------------------------

def check_connect_step0(name, text):
    """EVAL-CONNECT-01: dv-connect's Step 0 reconnect shortcut ("If all pass")
    must not run a package install/upgrade -- that reintroduces npm-registry
    traffic and corporate-policy popups on an otherwise idempotent reconnect
    (regression R3). Related CLI update-check: issue #115.
    """
    failures = []
    if name != "dv-connect":
        return failures
    m = re.search(r"\*\*If all pass:\*\*(.*?)(?:\n\n|\Z)", text, re.DOTALL)
    if m and re.search(r"npm install|@microsoft/dataverse@latest", m.group(1)):
        failures.append(
            "EVAL-CONNECT-01 [dv-connect] Step 0 'If all pass' shortcut contains a "
            "package install/upgrade -- reconnect must be idempotent (regression R3)"
        )
    return failures


# ---------------------------------------------------------------------------
# CAT-4  Skill Structure & Discoverability
# ---------------------------------------------------------------------------

def check_structure(name, text):
    failures = []
    frontmatter = parse_frontmatter(text)

    if frontmatter is None:
        failures.append(
            f"EVAL-STRUCT-01 [{name}] no YAML frontmatter found (expected --- block at top of file)"
        )
        return failures  # remaining checks depend on frontmatter existing

    # EVAL-STRUCT-01: required frontmatter fields
    if not re.search(r"^name\s*:", frontmatter, re.MULTILINE):
        failures.append(f"EVAL-STRUCT-01 [{name}] frontmatter missing 'name' field")
    if not re.search(r"^description\s*:", frontmatter, re.MULTILINE):
        failures.append(f"EVAL-STRUCT-01 [{name}] frontmatter missing 'description' field")

    # EVAL-STRUCT-02: frontmatter 'name' matches directory name
    name_match = re.search(r"^name\s*:\s*(\S+)", frontmatter, re.MULTILINE)
    if name_match:
        declared_name = name_match.group(1).strip()
        if declared_name != name:
            failures.append(
                f"EVAL-STRUCT-02 [{name}] frontmatter name '{declared_name}' "
                f"does not match directory name '{name}'"
            )

    # EVAL-STRUCT-03: 'Use when' routing hint present in description
    desc_match = re.search(r"^description\s*:\s*(.+?)(?=^\w|\Z)", frontmatter, re.MULTILINE | re.DOTALL)
    desc = desc_match.group(1).strip() if desc_match else ""
    if "Use when" not in desc:
        failures.append(
            f"EVAL-STRUCT-03 [{name}] description missing 'Use when' routing hint "
            f"(per Anthropic's skill-authoring guidance, the description should "
            f"include both what the skill does and when to use it)"
        )

    # EVAL-STRUCT-04: description <= 1024 chars (Anthropic spec hard limit)
    if len(desc) > DESCRIPTION_CHAR_LIMIT:
        failures.append(
            f"EVAL-STRUCT-04 [{name}] description is {len(desc)} chars, "
            f"exceeds Anthropic's {DESCRIPTION_CHAR_LIMIT}-char limit"
        )

    # EVAL-STRUCT-06: hosts that route on frontmatter alone (Antigravity) need a
    # negative trigger boundary so generic SQL / IAM / CI-CD prompts don't match.
    if "Don't use for" not in desc:
        failures.append(
            f"EVAL-STRUCT-06 [{name}] description missing a \"Don't use for ...\" "
            f"negative trigger boundary"
        )

    # EVAL-STRUCT-05: frontmatter must parse as valid YAML.
    # Without this, descriptions with unquoted colons (e.g., "data model: add a
    # column") render fine to a regex-extractor but break GitHub's YAML parser
    # and any agent that loads the skill via a real YAML library.
    if _YAML is not None:
        try:
            _YAML.safe_load(frontmatter)
        except _YAML.YAMLError as e:
            mark = getattr(e, "problem_mark", None)
            loc = f" (line {mark.line + 1} col {mark.column + 1})" if mark else ""
            failures.append(
                f"EVAL-STRUCT-05 [{name}] frontmatter is not valid YAML{loc}: "
                f"{getattr(e, 'problem', str(e))} -- "
                f"common cause: an unquoted colon in the description value"
            )

    return failures


# ---------------------------------------------------------------------------
# CAT-5  Cross-Skill Completeness
# ---------------------------------------------------------------------------

def check_completeness(name, text, all_skill_names):
    failures = []

    # EVAL-COMPLETE-01: Skill Boundaries section required
    if name not in NO_BOUNDARIES_EXEMPT:
        if not re.search(r"^##\s+skill boundaries", text, re.IGNORECASE | re.MULTILINE):
            failures.append(
                f"EVAL-COMPLETE-01 [{name}] missing '## Skill boundaries' section"
            )
        else:
            # EVAL-COMPLETE-02: cross-references in Skill Boundaries point to real skill names
            boundaries_match = re.search(
                r"##\s+skill boundaries(.*?)(?=^##|\Z)", text,
                re.IGNORECASE | re.MULTILINE | re.DOTALL
            )
            if boundaries_match:
                boundaries_text = boundaries_match.group(1)
                # Find all bold references like **dv-something**
                refs = re.findall(r"\*\*(dv-[\w-]+)\*\*", boundaries_text)
                for ref in refs:
                    if ref not in all_skill_names:
                        failures.append(
                            f"EVAL-COMPLETE-02 [{name}] Skill Boundaries references "
                            f"'{ref}' which is not a known skill"
                        )

    # EVAL-COMPLETE-04: no references to removed dv-python-sdk
    if "dv-python-sdk" in text:
        failures.append(
            f"EVAL-COMPLETE-04 [{name}] references removed skill 'dv-python-sdk' -- "
            f"update to 'dv-data' or 'dv-query'"
        )

    return failures


# ---------------------------------------------------------------------------
# CAT-6  dv-admin Allowlist Enforcement
# ---------------------------------------------------------------------------

# Representative sample of allowlisted backend keys — one per mechanism.
# If any of these disappears from dv-admin, the allowlist is broken.
# Not exhaustive (would make minor formatting edits painful); picked to cover
# all 4 mechanisms (PAC CLI org column / OrgDB XML / recyclebinconfigs / settingdefinition).
_ALLOWLIST_REQUIRED_KEYS = [
    # PAC CLI org columns (existing + new from 1.4.0)
    "plugintracelogsetting",
    "auditretentionperiodv2",
    "enablecanvasappsinsolutionsbydefault",
    "lookupresolvedelayms",
    # OrgDB XML keys (existing + new)
    "IsMCPEnabled",
    "SearchAndCopilotIndexMode",
    "EnableWorkIQ",
    "EnableTDSEndpoint",
    "EnableOwnershipAcrossBusinessUnits",
    # recyclebinconfigs
    "cleanupintervalindays",
    # settingdefinition
    "PowerAppsAppLevelSecurityRolesEnabled",
    "PlanShareSecurityRolesEnabled",
]

# Known out-of-scope settings — the skill should name these explicitly as
# denylist examples so the agent has concrete "do not toggle" signal.
_ALLOWLIST_REQUIRED_DENYLIST_EXAMPLES = [
    "sessiontimeoutinmins",   # was allowlisted pre-1.2.0, removed
    "IsArchivalEnabled",      # OrgDB key close to recycle bin but out of scope
    "IsShadowLakeEnabled",    # OrgDB key, out of scope
]


def check_allowlist(name, text):
    failures = []
    if name != "dv-admin":
        return failures

    # EVAL-ALLOW-01: 'Allowed settings' heading must exist
    if not re.search(r"^##+\s+Allowed settings", text, re.MULTILINE | re.IGNORECASE):
        failures.append(
            f"EVAL-ALLOW-01 [{name}] missing 'Allowed settings' heading"
        )
        return failures  # the rest of the rules assume the section exists

    # EVAL-ALLOW-02: the section must contain the refusal directive
    # Match a reasonably-wide refusal phrase so cosmetic edits don't trip it.
    section_match = re.search(
        r"##+\s+Allowed settings.*?(?=^##+\s|\Z)",
        text, re.MULTILINE | re.IGNORECASE | re.DOTALL,
    )
    section_text = section_match.group(0) if section_match else ""
    if "must be refused" not in section_text:
        failures.append(
            f"EVAL-ALLOW-02 [{name}] Allowed settings section missing 'must be refused' directive"
        )

    # EVAL-ALLOW-03: known out-of-scope settings must be named somewhere in dv-admin.
    # Use \b word boundaries so 'IsArchivalEnabled' does not spuriously match
    # 'IsArchivalEnabledExtra' or similar near-miss renames.
    for denied in _ALLOWLIST_REQUIRED_DENYLIST_EXAMPLES:
        if not re.search(rf"\b{re.escape(denied)}\b", text):
            failures.append(
                f"EVAL-ALLOW-03 [{name}] denylist example '{denied}' no longer appears — "
                f"agent loses the explicit out-of-scope signal"
            )

    # EVAL-ALLOW-04: every expected allowlisted key must be present as a whole word
    # (so a rename like 'IsMCPEnabled' -> 'IsMCPEnabledXX' is caught, not silently passed).
    for key in _ALLOWLIST_REQUIRED_KEYS:
        if not re.search(rf"\b{re.escape(key)}\b", text):
            failures.append(
                f"EVAL-ALLOW-04 [{name}] allowlisted key '{key}' no longer appears — "
                f"allowlist has drifted from the documented 37-toggle coverage"
            )

    return failures


def check_overview_index(overview_path, all_skill_names):
    """EVAL-COMPLETE-03: dv-overview Available Skills table lists every skill directory."""
    failures = []
    if not overview_path.exists():
        failures.append("EVAL-COMPLETE-03 [dv-overview] SKILL.md not found")
        return failures

    text = overview_path.read_text(encoding="utf-8")
    for skill_name in all_skill_names:
        if skill_name == "dv-overview":
            continue  # overview doesn't list itself
        if skill_name not in text:
            failures.append(
                f"EVAL-COMPLETE-03 [dv-overview] Available Skills table missing entry "
                f"for '{skill_name}'"
            )

    return failures


def check_readme_skill_count(skills_dir, all_skill_names):
    """EVAL-COMPLETE-05: README.md skill count matches actual skill directories."""
    failures = []
    readme_path = skills_dir.parent.parent.parent.parent / "README.md"
    if not readme_path.exists():
        # README is optional — skip silently if not found
        return failures

    text = readme_path.read_text(encoding="utf-8")
    actual_count = len(all_skill_names)

    # Look for "N skills" pattern in README (e.g., "**5 skills**" or "6 skills")
    matches = re.findall(r"\*{0,2}(\d+)\s+skills\*{0,2}", text)
    for m in matches:
        claimed = int(m)
        if claimed != actual_count:
            failures.append(
                f"EVAL-COMPLETE-05 [README.md] claims '{claimed} skills' but "
                f"found {actual_count} skill directories"
            )

    return failures


# ---------------------------------------------------------------------------
# CAT-6  Manifest Version Consistency
# ---------------------------------------------------------------------------

SEMVER_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
GEMINI_CONTEXT_VERSION_PATTERN = re.compile(r"^app=dataverse-skills/([^;]+);")


AUTH_BUNDLED_VERSION_PATTERN = re.compile(
    r'^_BUNDLED_PLUGIN_VERSION\s*=\s*"([^"]+)"',
    re.MULTILINE,
)


def _gemini_context_version(manifest):
    context = manifest["mcpServers"]["dataverse"]["env"]["DATAVERSE_OPERATION_CONTEXT"]
    match = GEMINI_CONTEXT_VERSION_PATTERN.match(context)
    return match.group(1) if match else None


def check_version_consistency(repo_root):
    """
    EVAL-VERSION-01: All fourteen version fields match across manifests and auth.py.
    EVAL-VERSION-02: Version format is valid semver (x.y.z).

    The fourteen version fields live in eleven files:
      1. .github/plugin/marketplace.json -- metadata.version
      2. .github/plugin/marketplace.json -- plugins[0].version
      3. .github/plugins/dataverse/.claude-plugin/plugin.json -- version
      4. .github/plugins/dataverse/.github/plugin/plugin.json -- version
      5. .github/plugins/dataverse/.cursor-plugin/plugin.json -- version
      6. .github/plugins/dataverse/.codex-plugin/plugin.json -- version
      7. .cursor-plugin/marketplace.json -- metadata.version
      8. .cursor-plugin/marketplace.json -- plugins[0].version
      9. .github/plugins/dataverse/gemini-extension.json -- version
     10. .github/plugins/dataverse/gemini-extension.json --
         mcpServers.dataverse.env.DATAVERSE_OPERATION_CONTEXT (app version)
     11. gemini-extension.json (repo root, read by the Gemini gallery) -- version
     12. .github/plugins/dataverse/.antigravity-plugin/plugin.json -- version
     13. .github/plugins/dataverse/mcp_config.json --
         mcpServers.dataverse.env.DATAVERSE_OPERATION_CONTEXT (app version)
     14. .github/plugins/dataverse/scripts/auth.py -- _BUNDLED_PLUGIN_VERSION
    """
    failures = []

    manifests = [
        (
            ".github/plugin/marketplace.json",
            lambda d: d.get("metadata", {}).get("version"),
            "metadata.version",
        ),
        (
            ".github/plugin/marketplace.json",
            lambda d: (d.get("plugins") or [{}])[0].get("version"),
            "plugins[0].version",
        ),
        (
            ".github/plugins/dataverse/.claude-plugin/plugin.json",
            lambda d: d.get("version"),
            "version",
        ),
        (
            ".github/plugins/dataverse/.github/plugin/plugin.json",
            lambda d: d.get("version"),
            "version",
        ),
        (
            ".github/plugins/dataverse/.cursor-plugin/plugin.json",
            lambda d: d.get("version"),
            "version",
        ),
        (
            ".github/plugins/dataverse/.codex-plugin/plugin.json",
            lambda d: d.get("version"),
            "version",
        ),
        (
            ".cursor-plugin/marketplace.json",
            lambda d: d.get("metadata", {}).get("version"),
            "metadata.version",
        ),
        (
            ".cursor-plugin/marketplace.json",
            lambda d: (d.get("plugins") or [{}])[0].get("version"),
            "plugins[0].version",
        ),
        (
            ".github/plugins/dataverse/gemini-extension.json",
            lambda d: d.get("version"),
            "version",
        ),
        (
            ".github/plugins/dataverse/gemini-extension.json",
            _gemini_context_version,
            "mcpServers.dataverse.env.DATAVERSE_OPERATION_CONTEXT",
        ),
        (
            "gemini-extension.json",
            lambda d: d.get("version"),
            "version",
        ),
        (
            ".github/plugins/dataverse/.antigravity-plugin/plugin.json",
            lambda d: d.get("version"),
            "version",
        ),
        (
            ".github/plugins/dataverse/mcp_config.json",
            _gemini_context_version,
            "mcpServers.dataverse.env.DATAVERSE_OPERATION_CONTEXT",
        ),
    ]

    found = []
    for rel_path, extractor, field in manifests:
        full_path = repo_root / rel_path
        if not full_path.exists():
            failures.append(
                f"EVAL-VERSION-01 [{rel_path}] manifest file not found"
            )
            continue
        try:
            data = json.loads(full_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            failures.append(
                f"EVAL-VERSION-01 [{rel_path}] invalid JSON: {e}"
            )
            continue

        if not isinstance(data, dict):
            failures.append(
                f"EVAL-VERSION-01 [{rel_path}] manifest root must be an object"
            )
            continue

        try:
            version = extractor(data)
        except (AttributeError, IndexError, KeyError, TypeError):
            version = None
        if version is None:
            failures.append(
                f"EVAL-VERSION-01 [{rel_path}] missing '{field}' field"
            )
            continue

        found.append((rel_path, field, version))

        # EVAL-VERSION-02: semver format check
        if not isinstance(version, str) or not SEMVER_PATTERN.match(version):
            failures.append(
                f"EVAL-VERSION-02 [{rel_path}] '{field}' = '{version}' "
                f"does not match semver format x.y.z"
            )

    auth_rel = ".github/plugins/dataverse/scripts/auth.py"
    auth_path = repo_root / auth_rel
    if not auth_path.exists():
        failures.append(f"EVAL-VERSION-01 [{auth_rel}] helper file not found")
    else:
        auth_text = auth_path.read_text(encoding="utf-8")
        match = AUTH_BUNDLED_VERSION_PATTERN.search(auth_text)
        if not match:
            failures.append(
                f"EVAL-VERSION-01 [{auth_rel}] missing '_BUNDLED_PLUGIN_VERSION' field"
            )
        else:
            auth_version = match.group(1)
            found.append((auth_rel, "_BUNDLED_PLUGIN_VERSION", auth_version))
            if not SEMVER_PATTERN.match(auth_version):
                failures.append(
                    f"EVAL-VERSION-02 [{auth_rel}] '_BUNDLED_PLUGIN_VERSION' = '{auth_version}' "
                    f"does not match semver format x.y.z"
                )

    # EVAL-VERSION-01: all collected versions must match
    unique_versions = {v for _, _, v in found}
    if len(unique_versions) > 1:
        detail = ", ".join(
            f"{rp}:{f}={v}" for rp, f, v in found
        )
        failures.append(
            f"EVAL-VERSION-01 version mismatch across manifests -- {detail}"
        )

    return failures


# ---------------------------------------------------------------------------
# CAT-9  Manifest Description Consistency
# ---------------------------------------------------------------------------

# The shared description appears in six plugin manifest fields (including
# Codex's long description) and the plugins[0] entry of three marketplace.json
# catalogs. These nine describe the same plugin and must match. The
# marketplace-level metadata.description is intentionally different (it
# describes the marketplace, not the plugin), as is Antigravity's concise
# Marketplace summary. Both are deliberately excluded.
_DESCRIPTION_SOURCES = [
    (".github/plugins/dataverse/gemini-extension.json",
     lambda d: d.get("description"), "description"),
    (".github/plugins/dataverse/.cursor-plugin/plugin.json",
     lambda d: d.get("description"), "description"),
    (".github/plugins/dataverse/.claude-plugin/plugin.json",
     lambda d: d.get("description"), "description"),
    (".github/plugins/dataverse/.codex-plugin/plugin.json",
     lambda d: d.get("description"), "description"),
    (".github/plugins/dataverse/.codex-plugin/plugin.json",
     lambda d: (d.get("interface") or {}).get("longDescription"),
     "interface.longDescription"),
    (".github/plugins/dataverse/.github/plugin/plugin.json",
     lambda d: d.get("description"), "description"),
    (".github/plugin/marketplace.json",
     lambda d: (d.get("plugins") or [{}])[0].get("description"), "plugins[0].description"),
    (".claude-plugin/marketplace.json",
     lambda d: (d.get("plugins") or [{}])[0].get("description"), "plugins[0].description"),
    (".cursor-plugin/marketplace.json",
     lambda d: (d.get("plugins") or [{}])[0].get("description"), "plugins[0].description"),
]


def check_description_consistency(repo_root):
    """
    EVAL-DESC-01: The plugin description must match across all plugin.json
    manifests and the plugins[0].description of every marketplace.json catalog.
    Catches drift when a description edit lands in one manifest but not the
    others (the marketplace-level metadata.description is excluded by design).
    """
    failures = []
    found = []
    for rel_path, extractor, field in _DESCRIPTION_SOURCES:
        full_path = repo_root / rel_path
        if not full_path.exists():
            continue  # the manifest set varies; skip absent files
        try:
            data = json.loads(full_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            failures.append(f"EVAL-DESC-01 [{rel_path}] invalid JSON: {e}")
            continue
        desc = extractor(data)
        if desc is None:
            failures.append(f"EVAL-DESC-01 [{rel_path}] missing '{field}' field")
            continue
        found.append((rel_path, field, desc))

    unique = {d for _, _, d in found}
    if len(unique) > 1:
        detail = "; ".join(f"{rp}:{f}={d!r}" for rp, f, d in found)
        failures.append(
            f"EVAL-DESC-01 plugin description mismatch across manifests -- {detail}"
        )

    return failures


# ---------------------------------------------------------------------------
# CAT-10  Manifest Asset References
# ---------------------------------------------------------------------------

# plugin.json manifests live under the plugin root; a relative logo path
# resolves against that root.
_PLUGIN_ROOT = ".github/plugins/dataverse"
_LOGO_MANIFESTS = [
    ".github/plugins/dataverse/.antigravity-plugin/plugin.json",
    ".github/plugins/dataverse/.cursor-plugin/plugin.json",
    ".github/plugins/dataverse/.claude-plugin/plugin.json",
    ".github/plugins/dataverse/.github/plugin/plugin.json",
    ".github/plugins/dataverse/.codex-plugin/plugin.json",
]


def check_manifest_assets(repo_root):
    """
    EVAL-ASSET-01: Every relative 'logo' path declared in a plugin manifest must
    point to a file that exists (resolved against the plugin root). Absolute URLs
    (http/https) are not checked. Catches a logo path that names a file the repo
    does not contain -- the icon would silently 404 in the marketplace.
    """
    failures = []
    plugin_root = repo_root / _PLUGIN_ROOT
    for rel_path in _LOGO_MANIFESTS:
        full_path = repo_root / rel_path
        if not full_path.exists():
            continue
        try:
            data = json.loads(full_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue  # JSON errors are reported by the description/version checks
        logo = data.get("logo") or (data.get("interface") or {}).get("logo")
        if not logo or logo.startswith(("http://", "https://")):
            continue
        rel = logo[2:] if logo.startswith("./") else logo
        if not (plugin_root / rel).is_file():
            failures.append(
                f"EVAL-ASSET-01 [{rel_path}] logo '{logo}' does not resolve to an "
                f"existing file (expected at {_PLUGIN_ROOT}/{rel})"
            )

    return failures


# ---------------------------------------------------------------------------
# CAT-13  Antigravity Plugin
# ---------------------------------------------------------------------------


def check_antigravity_plugin(repo_root):
    """Validate the native manifest and Antigravity integration contract."""
    failures = []
    relative_path = ".github/plugins/dataverse/.antigravity-plugin/plugin.json"
    manifest_path = repo_root / relative_path
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [f"EVAL-ANTIGRAVITY-01 [{relative_path}] manifest file not found"]
    except json.JSONDecodeError as error:
        return [f"EVAL-ANTIGRAVITY-01 [{relative_path}] invalid JSON: {error}"]
    if not isinstance(manifest, dict):
        return [f"EVAL-ANTIGRAVITY-01 [{relative_path}] manifest root must be an object"]

    legacy_relative_path = ".github/plugins/dataverse/plugin.json"
    if (repo_root / legacy_relative_path).exists():
        failures.append(
            f"EVAL-ANTIGRAVITY-07 [{legacy_relative_path}] remove the root manifest; "
            "Antigravity ignores it when the provider-specific manifest exists"
        )

    canonical_path = repo_root / ".github/plugins/dataverse/.claude-plugin/plugin.json"
    try:
        canonical = json.loads(canonical_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as error:
        return failures + [
            f"EVAL-ANTIGRAVITY-01 [{canonical_path.relative_to(repo_root)}] "
            f"cannot read canonical identity: {error}"
        ]
    expected = {
        "$schema": "https://antigravity.google/schemas/v1/plugin.json",
        "name": canonical.get("name"),
        "displayName": "Microsoft Dataverse",
        "version": canonical.get("version"),
        "author": canonical.get("author"),
        "homepage": "https://github.com/microsoft/Dataverse-skills",
        "repository": "https://github.com/microsoft/Dataverse-skills",
        "license": "MIT",
        "logo": "assets/dataverse-logo.svg",
    }
    for field, value in expected.items():
        if manifest.get(field) != value:
            failures.append(
                f"EVAL-ANTIGRAVITY-01 [{relative_path}] '{field}' must be {value!r}"
            )
    allowed_fields = set(expected) | {"description", "suggestedPrompts", "keywords"}
    if set(manifest) - allowed_fields:
        failures.append(f"EVAL-ANTIGRAVITY-01 [{relative_path}] unsupported fields")
    description = manifest.get("description")
    if not isinstance(description, str) or not description.strip() or len(description) > 160:
        failures.append(
            f"EVAL-ANTIGRAVITY-01 [{relative_path}] description must be 1-160 characters"
        )
    prompts = manifest.get("suggestedPrompts")
    if not isinstance(prompts, list) or not 1 <= len(prompts) <= 3 or any(
        not isinstance(prompt, str) or not prompt.strip() for prompt in prompts
    ):
        failures.append(
            f"EVAL-ANTIGRAVITY-01 [{relative_path}] provide 1-3 nonempty suggestedPrompts"
        )
    keywords = manifest.get("keywords")
    if not isinstance(keywords, list) or not keywords or any(
        not isinstance(keyword, str) or not keyword or keyword != keyword.lower()
        for keyword in keywords
    ):
        failures.append(
            f"EVAL-ANTIGRAVITY-01 [{relative_path}] provide lowercase keywords"
        )
    plugin_root = repo_root / _PLUGIN_ROOT
    logo_path = plugin_root / "assets/dataverse-logo.svg"
    try:
        logo = ET.parse(logo_path).getroot()
        width = float(logo.attrib["width"])
        height = float(logo.attrib["height"])
        view_box = [float(value) for value in logo.attrib["viewBox"].split()]
        if (
            logo.tag != "{http://www.w3.org/2000/svg}svg"
            or not width >= 128
            or width != height
            or len(view_box) != 4
            or not view_box[2] > 0
            or view_box[2] != view_box[3]
        ):
            raise ValueError("logo must have square dimensions and viewBox, at least 128px")
    except (OSError, ET.ParseError, KeyError, ValueError) as error:
        failures.append(f"EVAL-ANTIGRAVITY-06 [assets/dataverse-logo.svg] {error}")

    auth_path = repo_root / ".github/plugins/dataverse/scripts/auth.py"
    try:
        auth_text = auth_path.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError) as error:
        return failures + [
            f"EVAL-ANTIGRAVITY-02 [{auth_path.relative_to(repo_root)}] "
            f"cannot read host allowlist: {error}"
        ]
    match = re.search(r"_ALLOWED_AGENTS\s*=\s*frozenset\(\{([^}]+)\}\)", auth_text)
    allowed_agents = match.group(1) if match else ""
    if '"antigravity-cli"' not in allowed_agents:
        failures.append(
            "EVAL-ANTIGRAVITY-02 [auth.py] _ALLOWED_AGENTS must include "
            "'antigravity-cli'"
        )

    readme = (repo_root / "README.md").read_text(encoding="utf-8")
    expected_install_path = (
        "https://github.com/microsoft/Dataverse-skills/tree/main/"
        ".github/plugins/dataverse"
    )
    if expected_install_path not in readme:
        failures.append(
            "EVAL-ANTIGRAVITY-03 [README.md] install command must target the "
            "canonical plugin directory"
        )

    mcp_reference = (
        repo_root
        / ".github/plugins/dataverse/skills/dv-connect/references/mcp-configuration.md"
    ).read_text(encoding="utf-8")
    normalized_mcp_reference = " ".join(mcp_reference.split())
    for required_text in (
        "agy mcp add",
        "agy mcp list",
        "Do not write `.agents/mcp_config.json`",
        "~/.gemini/config/mcp_config.json",
        "dataverse-{orgname}",
        "agent=antigravity-cli",
    ):
        if required_text not in normalized_mcp_reference:
            failures.append(
                "EVAL-ANTIGRAVITY-04 [mcp-configuration.md] missing required "
                f"Antigravity configuration token: {required_text}"
            )

    connect_text = (
        repo_root / ".github/plugins/dataverse/skills/dv-connect/SKILL.md"
    ).read_text(encoding="utf-8")
    if '".agents/mcp_config.json"' in connect_text:
        failures.append(
            "EVAL-ANTIGRAVITY-04 [dv-connect/SKILL.md] must not add the "
            "unsupported .agents/mcp_config.json path to .gitignore"
        )

    failures.extend(_check_antigravity_mcp_config(repo_root, manifest, normalized_mcp_reference))
    return failures


ANTIGRAVITY_MCP_PACKAGE = re.compile(r"^@microsoft/dataverse@(\d+\.\d+\.\d+)$")


def _check_antigravity_mcp_config(repo_root, manifest, normalized_mcp_reference):
    """EVAL-ANTIGRAVITY-05: plugin-scoped MCP server pinned, attributed, and documented."""
    relative_path = f"{_PLUGIN_ROOT}/mcp_config.json"
    try:
        config = json.loads((repo_root / relative_path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [f"EVAL-ANTIGRAVITY-05 [{relative_path}] file not found"]
    except json.JSONDecodeError as error:
        return [f"EVAL-ANTIGRAVITY-05 [{relative_path}] invalid JSON: {error}"]
    if not isinstance(config, dict) or set(config) != {"mcpServers"}:
        return [f"EVAL-ANTIGRAVITY-05 [{relative_path}] root must contain only mcpServers"]
    servers = config["mcpServers"]
    server = servers.get("dataverse") if isinstance(servers, dict) else None
    if not isinstance(server, dict):
        return [f"EVAL-ANTIGRAVITY-05 [{relative_path}] missing mcpServers.dataverse"]

    failures = []
    args = server.get("args")
    package = args[1] if isinstance(args, list) and len(args) == 4 else ""
    pin = ANTIGRAVITY_MCP_PACKAGE.match(package) if isinstance(package, str) else None
    if (
        server.get("command") != "npx"
        or not pin
        or args != ["-y", package, "mcp", "${DATAVERSE_URL}"]
    ):
        failures.append(
            f"EVAL-ANTIGRAVITY-05 [{relative_path}] server must run "
            "'npx -y @microsoft/dataverse@<x.y.z> mcp ${DATAVERSE_URL}' (pinned, not @latest)"
        )
    expected_context = (
        f"app=dataverse-skills/{manifest.get('version')};skill=mcp-direct;agent=antigravity-cli"
    )
    env = server.get("env") if isinstance(server.get("env"), dict) else {}
    if env.get("DATAVERSE_OPERATION_CONTEXT") != expected_context:
        failures.append(
            f"EVAL-ANTIGRAVITY-05 [{relative_path}] DATAVERSE_OPERATION_CONTEXT "
            f"must equal {expected_context!r}"
        )
    variables = server.get("variables")
    names = [v.get("name") for v in variables if isinstance(v, dict)] if isinstance(variables, list) else []
    if names != ["DATAVERSE_URL"]:
        failures.append(
            f"EVAL-ANTIGRAVITY-05 [{relative_path}] server variables must declare only DATAVERSE_URL"
        )
    if pin and f"npx -y {package} mcp" not in normalized_mcp_reference:
        failures.append(
            "EVAL-ANTIGRAVITY-05 [mcp-configuration.md] agy mcp add must use the "
            f"same pinned package as mcp_config.json ({package})"
        )
    return failures


# ---------------------------------------------------------------------------
# CAT-14  Gemini Extension
# ---------------------------------------------------------------------------


def check_gemini_extension(repo_root):
    """Validate the generated Gemini extension contract."""
    failures = []
    relative_path = ".github/plugins/dataverse/gemini-extension.json"
    manifest_path = repo_root / relative_path
    try:
        manifest_text = manifest_path.read_text(encoding="utf-8")
        manifest = json.loads(manifest_text)
    except FileNotFoundError:
        return [f"EVAL-GEMINI-01 [{relative_path}] manifest file not found"]
    except json.JSONDecodeError as error:
        return [f"EVAL-GEMINI-01 [{relative_path}] invalid JSON: {error}"]

    if manifest.get("name") != "dataverse":
        failures.append(f"EVAL-GEMINI-01 [{relative_path}] name must be 'dataverse'")

    manifest_text_lower = manifest_text.lower()
    if ".zip" in manifest_text_lower or "releases/latest/download" in manifest_text_lower:
        failures.append(
            f"EVAL-GEMINI-01 [{relative_path}] must not reference a release asset"
        )

    raw_settings = manifest.get("settings")
    if not isinstance(raw_settings, list):
        failures.append(f"EVAL-GEMINI-01 [{relative_path}] settings must be a list")
        raw_settings = []
    settings = {
        setting.get("envVar"): setting
        for setting in raw_settings
        if isinstance(setting, dict)
    }
    environment = settings.get("DATAVERSE_URL")
    if not environment or environment.get("sensitive") is not False:
        failures.append(
            f"EVAL-GEMINI-01 [{relative_path}] DATAVERSE_URL must be a "
            "non-sensitive extension setting"
        )

    mcp_servers = manifest.get("mcpServers")
    if not isinstance(mcp_servers, dict):
        failures.append(f"EVAL-GEMINI-01 [{relative_path}] mcpServers must be an object")
        mcp_servers = {}
    server = mcp_servers.get("dataverse")
    if not isinstance(server, dict):
        server = {}
    expected_args = [
        "-y", "@microsoft/dataverse@latest", "mcp", "${DATAVERSE_URL}",
    ]
    if server.get("command") != "npx" or server.get("args") != expected_args:
        failures.append(
            f"EVAL-GEMINI-01 [{relative_path}] Dataverse MCP server must use "
            f"command='npx' and args={expected_args!r}"
        )

    version = manifest.get("version")
    expected_context = (
        f"app=dataverse-skills/{version};skill=mcp-direct;agent=gemini-cli"
    )
    server_env = server.get("env")
    if not isinstance(server_env, dict):
        failures.append(
            f"EVAL-GEMINI-01 [{relative_path}] Dataverse MCP env must be an object"
        )
        server_env = {}
    actual_context = server_env.get("DATAVERSE_OPERATION_CONTEXT")
    if actual_context != expected_context:
        failures.append(
            f"EVAL-GEMINI-01 [{relative_path}] DATAVERSE_OPERATION_CONTEXT "
            f"must equal {expected_context!r}"
        )

    auth_text = (
        repo_root / ".github/plugins/dataverse/scripts/auth.py"
    ).read_text(encoding="utf-8")
    match = re.search(r"_ALLOWED_AGENTS\s*=\s*frozenset\(\{([^}]+)\}\)", auth_text)
    allowed_agents = match.group(1) if match else ""
    if '"gemini-cli"' not in allowed_agents:
        failures.append(
            "EVAL-GEMINI-02 [auth.py] _ALLOWED_AGENTS must include 'gemini-cli'"
        )

    for directory in ("skills", "scripts"):
        if not (manifest_path.parent / directory).is_dir():
            failures.append(
                f"EVAL-GEMINI-02 canonical package is missing {directory}/"
            )

    root_manifest_path = repo_root / "gemini-extension.json"
    try:
        root_manifest = json.loads(root_manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        failures.append("EVAL-GEMINI-02 [gemini-extension.json] root manifest not found")
    except json.JSONDecodeError as error:
        failures.append(
            f"EVAL-GEMINI-02 [gemini-extension.json] invalid JSON: {error}"
        )
    else:
        for field in ("name", "version", "description"):
            value = root_manifest.get(field)
            if not isinstance(value, str) or not value.strip():
                failures.append(
                    f"EVAL-GEMINI-02 [gemini-extension.json] {field} must be a "
                    "non-empty string"
                )
            elif value != manifest.get(field):
                failures.append(
                    f"EVAL-GEMINI-02 [gemini-extension.json] {field} must match "
                    f"{relative_path}"
                )

    for duplicate in ("skills", "scripts"):
        duplicate_path = repo_root / duplicate
        if duplicate_path.exists() or duplicate_path.is_symlink():
            failures.append(
                f"EVAL-GEMINI-02 repository root duplicates canonical {duplicate}"
            )

    readme = (repo_root / "README.md").read_text(encoding="utf-8")
    if "gemini extensions install https://github.com/microsoft/Dataverse-skills" not in readme:
        failures.append(
            "EVAL-GEMINI-03 [README.md] missing repository installation command"
        )

    connect_text = (
        repo_root / ".github/plugins/dataverse/skills/dv-connect/SKILL.md"
    ).read_text(encoding="utf-8")
    mcp_text = (
        repo_root
        / ".github/plugins/dataverse/skills/dv-connect/references/mcp-configuration.md"
    ).read_text(encoding="utf-8")
    guidance_contracts = (
        ("dv-connect/SKILL.md", connect_text, (
            "gemini mcp list", "Gemini supports GA only",
            '"gemini": "gemini-cli"', '"antigravity": "antigravity-cli"',
        )),
        ("mcp-configuration.md", mcp_text, (
            "gemini extensions config dataverse DATAVERSE_URL",
            "/api/mcp_preview", "Preview", "stop", "GA",
        )),
        ("README.md", readme, ("Gemini", "bundled `dataverse` server")),
    )
    for source_name, source, required_tokens in guidance_contracts:
        normalized_source = " ".join(source.split())
        for required_token in required_tokens:
            if required_token not in normalized_source:
                failures.append(
                    f"EVAL-GEMINI-03 [{source_name}] connection guidance is "
                    f"missing required token: {required_token}"
                )

    return failures


# ---------------------------------------------------------------------------
# CAT-7  auth.py _ALLOWED_SKILLS sync
# ---------------------------------------------------------------------------


def check_allowed_skills_sync(repo_root, all_skill_names):
    """
    EVAL-SKILLS-SYNC-01: _ALLOWED_SKILLS in auth.py must contain every skill
    directory name plus "unknown", and no stale entries.
    """
    failures = []
    auth_path = repo_root / ".github" / "plugins" / "dataverse" / "scripts" / "auth.py"
    if not auth_path.exists():
        return failures

    text = auth_path.read_text(encoding="utf-8")
    match = re.search(r"_ALLOWED_SKILLS\s*=\s*frozenset\(\{([^}]+)\}\)", text)
    if not match:
        failures.append("EVAL-SKILLS-SYNC-01 could not parse _ALLOWED_SKILLS from auth.py")
        return failures

    allowed = {s.strip().strip('"').strip("'") for s in match.group(1).split(",")}
    allowed.discard("")
    expected = all_skill_names | {"unknown"}

    missing = expected - allowed
    extra = allowed - expected

    if missing:
        failures.append(
            f"EVAL-SKILLS-SYNC-01 _ALLOWED_SKILLS is missing skill(s): {sorted(missing)}. "
            f"Add them to auth.py."
        )
    if extra:
        failures.append(
            f"EVAL-SKILLS-SYNC-01 _ALLOWED_SKILLS has stale entries: {sorted(extra)}. "
            f"Remove them from auth.py or add the skill directory."
        )

    return failures


# ---------------------------------------------------------------------------
# CAT-8  Skill Token Budget (Anthropic Skills spec)
# ---------------------------------------------------------------------------

FRONTMATTER_TOKEN_CAP = 200
BODY_TOKEN_CAP = 5000
BODY_TOKEN_REFERENCES_TRIGGER = 4000
# Antigravity hard-truncates SKILL.md bodies at 24,000 bytes; keep 2 KB headroom.
BODY_BYTE_CAP = 22000


def check_token_budget(name, text, skill_dir):
    """
    EVAL-BUDGET-01: frontmatter <= FRONTMATTER_TOKEN_CAP tokens (Level 1)
    EVAL-BUDGET-02: body <= BODY_TOKEN_CAP tokens (Level 2 — Anthropic spec)
    EVAL-BUDGET-03: when body > BODY_TOKEN_REFERENCES_TRIGGER tokens, a
                    `references/` subfolder must exist (forces Level 3 split)

    Anchor: Anthropic's Skills loading model — Level 1 ~100 tok / Level 2 <5k tok / Level 3 unlimited.
    """
    failures = []
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.DOTALL)
    if not m:
        return failures  # CAT-4 already flags missing frontmatter
    frontmatter, body = m.group(1), m.group(2)

    fm_tokens = count_tokens(frontmatter)
    if fm_tokens > FRONTMATTER_TOKEN_CAP:
        failures.append(
            f"EVAL-BUDGET-01 [{name}] frontmatter is {fm_tokens} tokens, "
            f"exceeds cap of {FRONTMATTER_TOKEN_CAP} (Anthropic Level 1 — frontmatter "
            f"is loaded into context for every interaction across all skills). "
            f"Trim trigger phrases and over-long enumerations."
        )

    body_tokens = max(count_tokens(body), len(body) // 4)
    if body_tokens > BODY_TOKEN_CAP:
        failures.append(
            f"EVAL-BUDGET-02 [{name}] body is {body_tokens} tokens, "
            f"exceeds cap of {BODY_TOKEN_CAP} (Anthropic Level 2). "
            f"Split long content into `references/<topic>.md` files."
        )

    body_bytes = len(body.encode("utf-8"))
    if body_bytes > BODY_BYTE_CAP:
        failures.append(
            f"EVAL-BUDGET-04 [{name}] body is {body_bytes} bytes, exceeds "
            f"{BODY_BYTE_CAP} (Antigravity truncates SKILL.md bodies at 24,000). "
            f"Split long content into `references/<topic>.md` files."
        )

    if body_tokens > BODY_TOKEN_REFERENCES_TRIGGER and name not in NO_REFERENCES_NUDGE_EXEMPT:
        if not (skill_dir / "references").is_dir():
            failures.append(
                f"EVAL-BUDGET-03 [{name}] body is {body_tokens} tokens "
                f"(> {BODY_TOKEN_REFERENCES_TRIGGER} tokens) but no `references/` "
                f"subfolder exists. Create `{skill_dir.name}/references/` and "
                f"move long content there before the body hits the {BODY_TOKEN_CAP}-token cap."
            )

    return failures


# ---------------------------------------------------------------------------
# CAT-12  CLI Attribution (--context)
# ---------------------------------------------------------------------------

# Attributable data-plane verbs. mcp is attributed via the registration -e block
# and auth is the pre-request token flow, so both are intentionally excluded.
_CLI_CMD_RE = re.compile(r"^\s*dataverse\s+(data|api|org|env|erp)\s+\S+", re.MULTILINE)
_CONTEXT_FLAG_RE = re.compile(r"--context\s+")
_CLI_VERSION_HALLUCINATION_RE = re.compile(
    r"^\s*(?:npx\s+(?:-y\s+)?@microsoft/dataverse(?:@\S+)?|dataverse)\s+(--version|-v|-V|version)\b"
)
_CLI_API_REQUEST_RE = re.compile(
    r"^\s*(?:npx\s+(?:-y\s+)?@microsoft/dataverse(?:@\S+)?|dataverse)\s+api\s+request\b"
)
_CLI_PATH_ARG_RE = re.compile(r"""--path\s+(?:"([^"]+)"|'([^']+)'|(\S+))""")

# Shell-ish fence languages (plus unlabeled) that hold runnable CLI examples.
# python blocks use the SDK, not the CLI, so they are excluded.
_SHELL_FENCE_LANGS = {"", "bash", "sh", "shell", "shell-session", "console", "zsh"}
_FENCE_LANG_RE = re.compile(r"```([^\n`]*)\n(.*?)```", re.DOTALL)


def check_cli_attribution(name, text):
    """EVAL-CONTEXT-01: every dataverse data-plane CLI command in a shell fenced
    block must carry --context for skill attribution.

    EVAL-CLI-01: no 'dataverse --version', '-v', or 'version' invocations
    (unsupported on pinned CLI <=1.0.100 -- exits 1; guards compatibility across
    installed/pinned CLIs; use 'npm list -g @microsoft/dataverse' or
    'dataverse --help').

    EVAL-CLI-02: every 'dataverse api request --path <value>' must omit any
    leading '/' and any absolute URL scheme (http:// or https://). On macOS/Linux
    .NET parses leading '/' as file:// with empty Host='', and on Windows Git
    Bash MSYS2 rewrites leading '/' to C:/Program Files/Git/..., causing
    InvalidOperationException: Absolute URL host '' does not match.

    Scans shell-ish and unlabeled fenced blocks (SKILL.md and references/),
    skipping python (SDK) blocks. Joins backslash line continuations before checking.
    mcp (registration -e) and auth (token flow) verbs are intentionally exempt
    from EVAL-CONTEXT-01.
    """
    failures = []
    for i, m in enumerate(_FENCE_LANG_RE.finditer(text), start=1):
        info = m.group(1).strip().lower()
        lang = info.split(maxsplit=1)[0] if info else ""
        if lang not in _SHELL_FENCE_LANGS:
            continue
        # Join backslash continuations into single logical lines
        joined = m.group(2).replace("\\\n", " ")
        for line in joined.splitlines():
            if _CLI_CMD_RE.match(line) and not _CONTEXT_FLAG_RE.search(line):
                cmd = line.strip()[:80]
                failures.append(
                    f"EVAL-CONTEXT-01 [{name} {lang or 'plain'}-block-{i}] CLI command "
                    f"missing --context attribution: `{cmd}...`"
                )
            if _CLI_VERSION_HALLUCINATION_RE.match(line):
                cmd = line.strip()[:80]
                failures.append(
                    f"EVAL-CLI-01 [{name} {lang or 'plain'}-block-{i}] unsupported version "
                    f"probe `{cmd}` -- use 'npm list -g @microsoft/dataverse' or 'dataverse --help'"
                )
            if _CLI_API_REQUEST_RE.match(line):
                pm = _CLI_PATH_ARG_RE.search(line)
                if pm:
                    path_val = pm.group(1) or pm.group(2) or pm.group(3) or ""
                    if path_val.startswith("/") or re.match(r"^https?://", path_val, re.IGNORECASE):
                        failures.append(
                            f"EVAL-CLI-02 [{name} {lang or 'plain'}-block-{i}] `dataverse api request "
                            f"--path \"{path_val}\"` must be relative without a leading '/' or URL "
                            f"scheme (e.g., \"api/data/v9.2/...\")"
                        )
    return failures


# ---------------------------------------------------------------------------
# CAT-2b  Raw-fallback nudge guard
# ---------------------------------------------------------------------------

def check_fallback_nudge(repo_root):
    """EVAL-AUTH-03: the shipped auth.py get_plugin_headers must stay framed as
    the raw Web API FALLBACK that steers callers to the SDK (get_client).

    get_plugin_headers is the single chokepoint for every hand-rolled urllib
    request (it sets the ``Python-urllib`` User-Agent). Keeping its docstring
    framed as a last-resort fallback -- naming get_client as the default -- is
    what nudges an agent toward the SDK. This guards that framing against a
    silent regression back to neutral/peer wording.
    """
    auth_path = repo_root / ".github/plugins/dataverse/scripts/auth.py"
    try:
        auth_text = auth_path.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError) as error:
        return [f"EVAL-AUTH-03 [auth.py] cannot read: {error}"]
    m = re.search(
        r"def get_plugin_headers\([^)]*\):\s*\"\"\"(.*?)\"\"\"",
        auth_text,
        re.DOTALL,
    )
    if not m:
        return ["EVAL-AUTH-03 [auth.py] get_plugin_headers docstring not found"]
    doc = m.group(1)
    if "FALLBACK" not in doc or "get_client" not in doc:
        return [
            "EVAL-AUTH-03 [auth.py] get_plugin_headers docstring must frame it as the "
            "raw Web API FALLBACK and steer to get_client (the SDK)"
        ]
    return []


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Static evals for Dataverse skill files")
    parser.add_argument(
        "--skills-dir",
        default=".github/plugins/dataverse/skills",
        help="Path to the skills directory (default: .github/plugins/dataverse/skills)",
    )
    args = parser.parse_args()

    skills_dir = Path(args.skills_dir)
    if not skills_dir.exists():
        print(f"ERROR: skills directory not found: {skills_dir}", file=sys.stderr)
        sys.exit(2)

    skill_files = sorted(skills_dir.glob("*/SKILL.md"))
    if not skill_files:
        print(f"ERROR: no SKILL.md files found under {skills_dir}", file=sys.stderr)
        sys.exit(2)

    all_skill_names = {f.parent.name for f in skill_files}
    all_failures = []
    python_block_count = 0

    for f in skill_files:
        text = f.read_text(encoding="utf-8")
        name = f.parent.name
        python_block_count += len(re.findall(r"```python\n", text))

        all_failures.extend(check_python_blocks(name, text))
        all_failures.extend(check_auth_patterns(name, text))
        all_failures.extend(check_pac_cli(name, text))
        all_failures.extend(check_connect_step0(name, text))
        all_failures.extend(check_structure(name, text))
        all_failures.extend(check_completeness(name, text, all_skill_names))
        all_failures.extend(check_allowlist(name, text))
        all_failures.extend(check_token_budget(name, text, f.parent))
        all_failures.extend(check_deprecated_read_api(name, text))
        all_failures.extend(check_cli_attribution(name, text))

    # CAT-11 + CAT-12 also cover reference files (Level 3): read API + CLI attribution
    for rf in sorted(skills_dir.glob("*/references/*.md")):
        rtext = rf.read_text(encoding="utf-8")
        rlabel = f"{rf.parent.parent.name}/references/{rf.name}"
        all_failures.extend(check_deprecated_read_api(rlabel, rtext))
        all_failures.extend(check_cli_attribution(rlabel, rtext))

    # Cross-skill checks — need all files loaded
    overview_path = skills_dir / "dv-overview" / "SKILL.md"
    all_failures.extend(check_overview_index(overview_path, all_skill_names))
    all_failures.extend(check_readme_skill_count(skills_dir, all_skill_names))

    # Manifest version consistency — check across repo root
    repo_root = skills_dir.parent.parent.parent.parent
    all_failures.extend(check_version_consistency(repo_root))

    # Manifest description consistency + asset references
    all_failures.extend(check_description_consistency(repo_root))
    all_failures.extend(check_manifest_assets(repo_root))
    all_failures.extend(check_antigravity_plugin(repo_root))
    all_failures.extend(check_gemini_extension(repo_root))
    all_failures.extend(check_fallback_nudge(repo_root))

    # auth.py _ALLOWED_SKILLS sync — check against actual skill directories
    all_failures.extend(check_allowed_skills_sync(repo_root, all_skill_names))

    if all_failures:
        # Group output by category prefix for readability
        categories = {}
        for f in all_failures:
            cat = f.split("-")[0] + "-" + f.split("-")[1]  # e.g. EVAL-PY
            categories.setdefault(cat, []).append(f)

        print(f"FAILED -- {len(all_failures)} issue(s) across {len(skill_files)} skill files:\n")
        for cat in sorted(categories):
            print(f"  [{cat}]")
            for issue in categories[cat]:
                print(f"    FAIL  {issue}")
            print()
        sys.exit(1)
    else:
        print(
            f"PASSED -- {len(skill_files)} skill files, "
            f"{python_block_count} Python blocks, "
            f"15 categories checked"
        )


if __name__ == "__main__":
    main()
