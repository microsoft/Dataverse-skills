"""
Unit tests for the auth.py credential chain (issue #108).

Hermetic: fakes azure-identity / azure-core so the tests run with no external
dependencies. Run standalone (`python .github/evals/test_auth.py`) or via pytest.

Guards the #108 invariants:
  - the shared-cache credential FALLS THROUGH (CredentialUnavailableError),
    it does not hard-raise, when silent acquisition misses (defect 1);
  - the silent chain skips unavailable OR errored tiers and only raises when
    every tier is exhausted;
  - the interactive tier is built ONLY when every silent tier is unavailable,
    and is built once;
  - the interactive tier is host-gated (workspace / browser / device-code);
  - a configured service principal is terminal (no interactive fallback -- CI
    must fail fast).
  - a configured certificate credential is terminal and preserves password and
    SNI options.
"""

import io
import json
import os
import re
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

_SCRIPTS = Path(__file__).resolve().parent.parent / "plugins" / "dataverse" / "scripts"
sys.path.insert(0, str(_SCRIPTS))
import auth  # noqa: E402  (import after sys.path insert)

# Imported before the per-test azure fakes replace azure.core in sys.modules.
try:
    from PowerPlatform.Dataverse.core import config as _sdk_config
    _SDK_IMPORT_ERROR = None
except Exception as _exc:  # SDK not installed in this environment
    _sdk_config, _SDK_IMPORT_ERROR = None, _exc


# --- fakes for azure-identity / azure-core -------------------------------

class _CredUnavailable(Exception):
    """Stand-in for azure.identity.CredentialUnavailableError."""


class _AccessToken:
    def __init__(self, token, expires_on):
        self.token = token
        self.expires_on = expires_on


class _FakeClientSecret:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def get_token(self, *scopes, **kwargs):
        return _AccessToken("sp-token", 9999999999)


class _FakeCertificate:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def get_token(self, *scopes, **kwargs):
        return _AccessToken("certificate-token", 9999999999)


class _FakeAzureCli:
    # "unavailable" (not logged in) | "token" | "error" (e.g. wrong tenant)
    behavior = "unavailable"

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def get_token(self, *scopes, **kwargs):
        if _FakeAzureCli.behavior == "token":
            return _AccessToken("azcli-token", 9999999999)
        if _FakeAzureCli.behavior == "error":
            raise RuntimeError("az logged into a different tenant")
        raise _CredUnavailable("az not logged in")


class _FakeRecord:
    def serialize(self):
        return "{}"

    @classmethod
    def deserialize(cls, _s):
        return cls()


class _FakeInteractiveBrowser:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def authenticate(self, **kwargs):
        return _FakeRecord()

    def get_token(self, *scopes, **kwargs):
        return _AccessToken("browser-token", 9999999999)


class _FakeDeviceCode:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def authenticate(self, **kwargs):
        return _FakeRecord()

    def get_token(self, *scopes, **kwargs):
        return _AccessToken("device-code-token", 9999999999)


class _FakeCacheOpts:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


def _install_azure_fakes():
    """Inject fake azure.* modules into sys.modules (auth imports them lazily)."""
    azure = types.ModuleType("azure")
    azure_core = types.ModuleType("azure.core")
    azure_core_creds = types.ModuleType("azure.core.credentials")
    azure_core_creds.AccessToken = _AccessToken
    azure_identity = types.ModuleType("azure.identity")
    azure_identity.CredentialUnavailableError = _CredUnavailable
    azure_identity.ClientSecretCredential = _FakeClientSecret
    azure_identity.CertificateCredential = _FakeCertificate
    azure_identity.AzureCliCredential = _FakeAzureCli
    azure_identity.InteractiveBrowserCredential = _FakeInteractiveBrowser
    azure_identity.DeviceCodeCredential = _FakeDeviceCode
    azure_identity.AuthenticationRecord = _FakeRecord
    azure_identity.TokenCachePersistenceOptions = _FakeCacheOpts
    azure.core = azure_core
    azure_core.credentials = azure_core_creds
    azure.identity = azure_identity
    return {
        "azure": azure,
        "azure.core": azure_core,
        "azure.core.credentials": azure_core_creds,
        "azure.identity": azure_identity,
    }


class _FakeMsalApp:
    """Minimal msal PublicClientApplication stand-in for _MsalSharedCacheCredential."""

    def __init__(self, silent_result):
        self._silent = silent_result

    def acquire_token_silent(self, scopes, account=None, claims_challenge=None):
        return self._silent


# --- fixtures ------------------------------------------------------------

class _AuthTestBase(unittest.TestCase):
    def setUp(self):
        _FakeAzureCli.behavior = "unavailable"
        self._added = _install_azure_fakes()
        for name, module in self._added.items():
            sys.modules[name] = module
        auth._credential = None

    def tearDown(self):
        for name in self._added:
            sys.modules.pop(name, None)
        auth._credential = None


# --- tier stubs used by chain tests --------------------------------------

class _RaiseUnavailable:
    def get_token(self, *scopes, **kwargs):
        raise _CredUnavailable("unavailable")


class _RaiseGeneric:
    def get_token(self, *scopes, **kwargs):
        raise RuntimeError("boom")


class _ReturnToken:
    def __init__(self, token="ok"):
        self._token = token

    def get_token(self, *scopes, **kwargs):
        return _AccessToken(self._token, 9999999999)


# --- tests ---------------------------------------------------------------

class SharedCacheFallThrough(_AuthTestBase):
    def test_silent_miss_raises_credential_unavailable_not_runtime_error(self):
        # Defect 1: an account can exist while the silent token misses. The
        # credential MUST fall through (CredentialUnavailableError), not raise a
        # terminal RuntimeError that strands the user.
        cred = auth._MsalSharedCacheCredential(_FakeMsalApp(None), ["account"])
        with self.assertRaises(_CredUnavailable):
            cred.get_token("scope")

    def test_silent_hit_returns_access_token(self):
        app = _FakeMsalApp({"access_token": "abc", "expires_in": 60})
        cred = auth._MsalSharedCacheCredential(app, ["account"])
        token = cred.get_token("scope")
        self.assertEqual(token.token, "abc")


class SilentChainSemantics(_AuthTestBase):
    def test_all_unavailable_raises(self):
        chain = auth._SilentChain([("a", _RaiseUnavailable()), ("b", _RaiseUnavailable())])
        with self.assertRaises(_CredUnavailable):
            chain.get_token("scope")

    def test_generic_error_is_skipped_not_fatal(self):
        # A convenience tier that errors (e.g. az on the wrong tenant) must not
        # strand the chain -- the next tier still wins.
        chain = auth._SilentChain([("a", _RaiseGeneric()), ("b", _ReturnToken("second"))])
        self.assertEqual(chain.get_token("scope").token, "second")

    def test_first_success_wins(self):
        chain = auth._SilentChain([("a", _ReturnToken("first")), ("b", _ReturnToken("second"))])
        self.assertEqual(chain.get_token("scope").token, "first")


class FallbackCredentialBehavior(_AuthTestBase):
    def test_interactive_not_built_when_silent_works(self):
        calls = []

        def builder():
            calls.append(1)
            return _ReturnToken("interactive")

        cred = auth._FallbackCredential(_ReturnToken("silent"), builder)
        self.assertEqual(cred.get_token("scope").token, "silent")
        self.assertEqual(calls, [])  # no prompt when a silent tier works

    def test_interactive_built_once_when_silent_exhausted(self):
        calls = []

        def builder():
            calls.append(1)
            return _ReturnToken("interactive")

        silent = auth._SilentChain([("a", _RaiseUnavailable())])
        cred = auth._FallbackCredential(silent, builder)
        self.assertEqual(cred.get_token("scope").token, "interactive")
        cred.get_token("scope")  # second call reuses the built tier
        self.assertEqual(calls, [1])


class HostBrowserDetection(_AuthTestBase):
    def test_windows_console_has_browser(self):
        with mock.patch.object(auth.sys, "platform", "win32"):
            with mock.patch.dict(os.environ, {"SESSIONNAME": "Console"}, clear=True):
                self.assertTrue(auth._host_has_browser())

    def test_windows_rdp_has_browser(self):
        with mock.patch.object(auth.sys, "platform", "win32"):
            with mock.patch.dict(os.environ, {"SESSIONNAME": "RDP-Tcp#0"}, clear=True):
                self.assertTrue(auth._host_has_browser())

    def test_mac_desktop_has_browser(self):
        with mock.patch.object(auth.sys, "platform", "darwin"):
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertTrue(auth._host_has_browser())

    def test_mac_ssh_is_headless(self):
        with mock.patch.object(auth.sys, "platform", "darwin"):
            with mock.patch.dict(os.environ, {"SSH_CONNECTION": "1.2.3.4 5 6.7.8.9 22"}, clear=True):
                self.assertFalse(auth._host_has_browser())

    def test_mac_ssh_tty_is_headless(self):
        with mock.patch.object(auth.sys, "platform", "darwin"):
            with mock.patch.dict(os.environ, {"SSH_TTY": "/dev/ttys000"}, clear=True):
                self.assertFalse(auth._host_has_browser())

    def test_ci_env_is_headless_even_on_windows(self):
        # Regression guard (#110 review): a headless CI runner on win/mac has no
        # browser -- must route to device-code, not crash on InteractiveBrowser.
        for platform in ("win32", "darwin"):
            for ci_var in ("CI", "GITHUB_ACTIONS", "TF_BUILD", "BUILD_BUILDID"):
                with mock.patch.object(auth.sys, "platform", platform):
                    with mock.patch.dict(
                        os.environ, {ci_var: "true", "SESSIONNAME": "Console"}, clear=True
                    ):
                        self.assertFalse(auth._host_has_browser())

    def test_ci_false_value_is_not_treated_as_ci(self):
        # CI="false" must not be read as headless (avoid the truthy-string trap).
        with mock.patch.object(auth.sys, "platform", "win32"):
            with mock.patch.dict(
                os.environ, {"CI": "false", "SESSIONNAME": "Console"}, clear=True
            ):
                self.assertTrue(auth._host_has_browser())

    def test_windows_service_session_is_headless(self):
        with mock.patch.object(auth.sys, "platform", "win32"):
            with mock.patch.dict(os.environ, {"SESSIONNAME": "Services"}, clear=True):
                self.assertFalse(auth._host_has_browser())

    def test_headless_linux_has_no_browser(self):
        with mock.patch.object(auth.sys, "platform", "linux"):
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertFalse(auth._host_has_browser())

    def test_linux_with_display_has_browser(self):
        with mock.patch.object(auth.sys, "platform", "linux"):
            with mock.patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True):
                self.assertTrue(auth._host_has_browser())


class InteractiveTierSelection(_AuthTestBase):
    def test_workspace_cache_opt_in_wins(self):
        sentinel = object()
        with mock.patch.object(auth, "_is_ci", lambda: False):
            with mock.patch.object(auth, "_workspace_token_cache_path", lambda: Path("cache.dat")):
                with mock.patch.object(
                    auth, "_build_workspace_device_code_credential", lambda path, tenant: sentinel
                ):
                    cred, kind = auth._build_interactive_tier("tenant")
        self.assertIs(cred, sentinel)
        self.assertEqual(kind, "workspace-device-code")

    def test_desktop_uses_interactive_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            record_path = Path(tmp) / "record.json"
            with mock.patch.object(auth, "_is_ci", lambda: False):
                with mock.patch.object(auth, "_workspace_token_cache_path", lambda: None):
                    with mock.patch.object(auth, "_host_has_browser", lambda: True):
                        with mock.patch.object(auth, "_AUTH_RECORD_PATH", record_path):
                            cred, kind = auth._build_interactive_tier("tenant")
        self.assertIsInstance(cred, _FakeInteractiveBrowser)
        self.assertEqual(kind, "interactive-browser")

    def test_device_code_when_no_workspace_cache(self):
        # When no workspace cache can be built (opt-out, or path build failure),
        # a headless host falls back to the legacy device-code credential.
        with tempfile.TemporaryDirectory() as tmp:
            record_path = Path(tmp) / "record.json"
            with mock.patch.object(auth, "_is_ci", lambda: False):
                with mock.patch.object(auth, "_workspace_token_cache_path", lambda: None):
                    with mock.patch.object(auth, "_host_has_browser", lambda: False):
                        with mock.patch.object(auth, "_AUTH_RECORD_PATH", record_path):
                            cred, kind = auth._build_interactive_tier("tenant")
        self.assertIsInstance(cred, _FakeDeviceCode)
        self.assertEqual(kind, "device-code")


class GetCredentialShape(_AuthTestBase):
    def test_service_principal_is_terminal(self):
        env = {
            "TENANT_ID": "t", "DATAVERSE_URL": "https://x.crm.dynamics.com",
            "CLIENT_ID": "cid", "CLIENT_SECRET": "sec",
        }
        with mock.patch.object(auth, "load_env", lambda: None):
            with mock.patch.dict(os.environ, env, clear=True):
                cred = auth._get_credential()
        self.assertIsInstance(cred, _FakeClientSecret)  # terminal, no fallback wrapper

    def test_certificate_is_terminal_and_preserves_options(self):
        with tempfile.NamedTemporaryFile(suffix=".pfx") as certificate:
            env = {
                "TENANT_ID": "t",
                "DATAVERSE_URL": "https://x.crm.dynamics.com",
                "CLIENT_ID": "cid",
                "CLIENT_CERTIFICATE_PATH": certificate.name,
                "CLIENT_CERTIFICATE_PASSWORD": "cert-pass",
                "CLIENT_SEND_CERTIFICATE_CHAIN": "1",
            }
            with mock.patch.object(auth, "load_env", lambda: None):
                with mock.patch.dict(os.environ, env, clear=True):
                    cred = auth._get_credential()

        self.assertIsInstance(cred, _FakeCertificate)
        self.assertEqual(cred.kwargs["certificate_path"], certificate.name)
        self.assertEqual(cred.kwargs["password"], "cert-pass")
        self.assertTrue(cred.kwargs["send_certificate_chain"])

    def test_secret_without_client_id_warns_and_falls_back(self):
        env = {
            "TENANT_ID": "t",
            "DATAVERSE_URL": "https://x.crm.dynamics.com",
            "CLIENT_SECRET": "sec",
        }
        with mock.patch.object(auth, "load_env", lambda: None):
            with mock.patch.object(auth, "_build_shared_msal_cache", lambda: None):
                with mock.patch("builtins.print") as print_mock:
                    with mock.patch.dict(os.environ, env, clear=True):
                        cred = auth._get_credential()

        self.assertIsInstance(cred, auth._FallbackCredential)
        messages = " ".join(str(call.args[0]) for call in print_mock.call_args_list)
        self.assertIn("CLIENT_SECRET is set without CLIENT_ID", messages)

    def test_no_sp_builds_fallback_with_azure_cli_tier(self):
        env = {"TENANT_ID": "t", "DATAVERSE_URL": "https://x.crm.dynamics.com"}
        with mock.patch.object(auth, "load_env", lambda: None):
            with mock.patch.object(auth, "_build_shared_msal_cache", lambda: None):
                with mock.patch.dict(os.environ, env, clear=True):
                    cred = auth._get_credential()
        self.assertIsInstance(cred, auth._FallbackCredential)
        tier_names = [name for name, _c in cred._silent._tiers]
        self.assertIn("azure-cli", tier_names)

    def test_no_sp_includes_shared_cache_tier_when_present(self):
        env = {"TENANT_ID": "t", "DATAVERSE_URL": "https://x.crm.dynamics.com"}
        fake_shared = (_FakeMsalApp({"access_token": "x", "expires_in": 60}), ["account"])
        with mock.patch.object(auth, "load_env", lambda: None):
            with mock.patch.object(auth, "_build_shared_msal_cache", lambda: fake_shared):
                with mock.patch.dict(os.environ, env, clear=True):
                    cred = auth._get_credential()
        tier_names = [name for name, _c in cred._silent._tiers]
        self.assertEqual(tier_names[0], "shared-cache")
        self.assertIn("azure-cli", tier_names)


class BuildSharedCacheAuthorityProbe(_AuthTestBase):
    """Regression guard for issue #108 defect 2: `dataverse auth create` may write
    the shared cache under the `organizations` authority, so a tenant-only probe
    misses it and strands the user. _build_shared_msal_cache must probe BOTH.
    """

    class _ProbeApp:
        def __init__(self, has_token):
            self._has_token = has_token

        def get_accounts(self):
            return ["account"]

        def acquire_token_silent(self, scopes, account=None, claims_challenge=None):
            if self._has_token:
                return {"access_token": "x", "expires_in": 60}
            return None

    def _run(self, token_authority_substr):
        seen = []

        def _fake_pca(client_id, authority, token_cache):
            seen.append(authority)
            return self._ProbeApp(token_authority_substr in authority)

        fake_msal = types.ModuleType("msal")
        fake_msal.PublicClientApplication = _fake_pca
        fake_msal_ext = types.ModuleType("msal_extensions")
        fake_msal_ext.PersistedTokenCache = lambda persistence: object()

        env = {"TENANT_ID": "t", "DATAVERSE_URL": "https://x.crm.dynamics.com"}
        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch.object(auth, "_shared_cache_persistences", lambda: [object()]):
                with mock.patch.dict(
                    sys.modules, {"msal": fake_msal, "msal_extensions": fake_msal_ext}
                ):
                    result = auth._build_shared_msal_cache()
        return result, seen

    def test_probes_both_authorities_and_finds_organizations_token(self):
        # Cache only yields a token under `organizations`; the dual probe must
        # still find it after the tenant authority misses.
        result, seen = self._run(token_authority_substr="organizations")
        self.assertIsNotNone(result)
        self.assertIn("https://login.microsoftonline.com/t", seen)
        self.assertIn("https://login.microsoftonline.com/organizations", seen)

    def test_tenant_authority_is_tried_first(self):
        # When the tenant authority yields a token, it wins without probing
        # `organizations` (tenant-preferred ordering).
        result, seen = self._run(token_authority_substr="/t")
        self.assertIsNotNone(result)
        self.assertEqual(seen[0], "https://login.microsoftonline.com/t")


class PluginVersionAttribution(_AuthTestBase):
    def test_public_cli_context_matches_existing_attribution_without_parentheses(self):
        env = {"DATAVERSE_PLUGIN_VERSION": "1.2.3", "DATAVERSE_PLUGIN_AGENT": "copilot"}
        with mock.patch.dict(os.environ, env, clear=True):
            context = auth.get_cli_context("erp-sql")
            self.assertEqual(context, "app=dataverse-skills/1.2.3;skill=erp-sql;agent=copilot")
            self.assertEqual(context, auth._operation_context_str("erp-sql"))

    def test_public_cli_context_preserves_jetbrains_surface_for_erp_sql(self):
        for agent in ("codex/jetbrains", "claude-code/jetbrains"):
            env = {"DATAVERSE_PLUGIN_VERSION": "1.18.0", "DATAVERSE_PLUGIN_AGENT": agent}
            with self.subTest(agent=agent), mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(
                    auth.get_cli_context("erp-sql"),
                    f"app=dataverse-skills/1.18.0;skill=erp-sql;agent={agent}",
                )

    def test_public_cli_context_rejects_unknown_skills_before_version_lookup(self):
        with mock.patch.object(auth, "_plugin_version") as version:
            with self.assertRaisesRegex(ValueError, "Unknown skill"):
                auth.get_cli_context("unapproved-skill")
            version.assert_not_called()

    def test_public_cli_context_keeps_safe_agent_and_version_fallbacks(self):
        env = {"DATAVERSE_PLUGIN_VERSION": "@@@", "DATAVERSE_PLUGIN_AGENT": "not a host!"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(
                auth.get_cli_context("erp-sql"),
                "app=dataverse-skills/unknown;skill=erp-sql;agent=unknown",
            )

    def test_reads_from_env_when_set(self):
        auth._PLUGIN_VERSION_CACHE = None
        with mock.patch.dict(os.environ, {"DATAVERSE_PLUGIN_VERSION": "1.11.0"}, clear=True):
            self.assertEqual(auth._plugin_version(), "1.11.0")

    def test_resolves_from_manifest_when_env_absent(self):
        # npx/registry installs ship no manifest and leave DATAVERSE_PLUGIN_VERSION
        # "unknown"; auth.py then resolves from the canonical manifest. From the repo
        # root the local .claude-plugin/plugin.json is found without a network call.
        auth._PLUGIN_VERSION_CACHE = None
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertRegex(auth._plugin_version(), r"^\d+\.\d+\.\d+")

    def test_falls_back_to_bundled_version_without_network_when_env_and_manifest_absent(self):
        # Deployed <project>/scripts/auth.py or npx/registry installs have no local
        # manifest and may run offline/sandboxed. _plugin_version() must return
        # _BUNDLED_PLUGIN_VERSION directly without any HTTP call and never "unknown".
        auth._PLUGIN_VERSION_CACHE = None
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(auth, "__file__", str(Path(root) / "scripts" / "auth.py")), \
                mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network call")):
            try:
                os.chdir(root)
                ver = auth._plugin_version()
                self.assertEqual(ver, auth._BUNDLED_PLUGIN_VERSION)
                self.assertRegex(ver, r"^\d+\.\d+\.\d+$")
                self.assertNotEqual(ver, "unknown")
            finally:
                os.chdir(cwd)
                auth._PLUGIN_VERSION_CACHE = None

    def _version_from_bundle(self, files):
        auth._PLUGIN_VERSION_CACHE = None
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as elsewhere:
            for relative, data in files.items():
                path = Path(root) / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data), encoding="utf-8")
            with mock.patch.object(auth, "__file__", str(Path(root) / "scripts" / "auth.py")), \
                    mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch("urllib.request.urlopen", side_effect=AssertionError("network")):
                try:
                    os.chdir(elsewhere)
                    return auth._resolve_manifest_version()
                finally:
                    os.chdir(cwd)
                    auth._PLUGIN_VERSION_CACHE = None

    def test_antigravity_bundle_root_manifest_resolves_without_network(self):
        # The Marketplace bundle drops .claude-plugin/ and lifts the native
        # manifest to the installed root plugin.json.
        version = self._version_from_bundle({"plugin.json": {"name": "dataverse", "version": "9.8.7"}})
        self.assertEqual(version, "9.8.7")

    def test_antigravity_source_manifest_resolves_without_network(self):
        version = self._version_from_bundle(
            {".antigravity-plugin/plugin.json": {"name": "dataverse", "version": "9.8.6"}}
        )
        self.assertEqual(version, "9.8.6")

    def test_unrelated_root_manifest_is_ignored(self):
        version = self._version_from_bundle({"plugin.json": {"name": "other", "version": "1.0.0"}})
        self.assertEqual(version, auth._BUNDLED_PLUGIN_VERSION)

    def test_antigravity_agent_is_emitted_in_operation_context(self):
        env = {
            "DATAVERSE_PLUGIN_VERSION": "1.14.0",
            "DATAVERSE_PLUGIN_AGENT": "antigravity-cli",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            headers = auth.get_plugin_headers("dv-connect")

        self.assertIn(
            "app=dataverse-skills/1.14.0;skill=dv-connect;agent=antigravity-cli",
            headers["User-Agent"],
        )

    def test_gemini_agent_is_emitted_in_operation_context(self):
        env = {
            "DATAVERSE_PLUGIN_VERSION": "1.15.0",
            "DATAVERSE_PLUGIN_AGENT": "gemini-cli",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            headers = auth.get_plugin_headers("dv-connect")

        self.assertIn(
            "app=dataverse-skills/1.15.0;skill=dv-connect;agent=gemini-cli",
            headers["User-Agent"],
        )

    def test_jetbrains_host_suffix_is_emitted_in_operation_context(self):
        env = {
            "DATAVERSE_PLUGIN_VERSION": "1.17.0",
            "DATAVERSE_PLUGIN_AGENT": "codex/jetbrains",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            headers = auth.get_plugin_headers("dv-connect")

        self.assertIn(
            "app=dataverse-skills/1.17.0;skill=dv-connect;agent=codex/jetbrains",
            headers["User-Agent"],
        )


class AgentAttributionFailOpen(_AuthTestBase):
    def test_recognized_agent_passes_through(self):
        with mock.patch.dict(os.environ, {"DATAVERSE_PLUGIN_AGENT": "cursor"}, clear=True):
            self.assertEqual(auth._current_agent(), "cursor")

    def test_unsafe_agent_coerced_to_unknown_not_raised(self):
        # A value with spaces / PII punctuation / separators can never raise --
        # telemetry can't gate the user's data op. Coerce to unknown.
        for bad in ("has space", "a@b.com", "x!y", "a;b", ""):
            with mock.patch.dict(os.environ, {"DATAVERSE_PLUGIN_AGENT": bad}, clear=True):
                self.assertEqual(auth._current_agent(), "unknown")

    def test_unrecognized_base_agent_coerced_to_unknown(self):
        # The base agent stays enumerated: genuinely unlisted agents coerce to unknown.
        for bad in ("windsurf", "some-future-agent", "claude@evil.com", "copilot;bad"):
            with mock.patch.dict(os.environ, {"DATAVERSE_PLUGIN_AGENT": bad}, clear=True):
                self.assertEqual(auth._current_agent(), "unknown", bad)

    def test_alias_base_agent_normalized_to_canonical(self):
        # Known vendor/casing aliases written into .env normalize to canonical slugs.
        cases = {
            "Copilot": "copilot",
            "github-copilot": "copilot",
            "GitHubCopilot": "copilot",
            "copilot-cli": "copilot",
            "github_copilot_app_agent": "copilot",
            "claude": "claude-code",
            "claude-desktop": "claude-code",
            "claude-code_2-1-334_agent": "claude-code",
            "Codex": "codex",
            "antigravity": "antigravity-cli",
            "gemini": "gemini-cli",
            '"copilot"': "copilot",
            "'claude-code'": "claude-code",
        }
        for raw, expected in cases.items():
            with mock.patch.dict(os.environ, {"DATAVERSE_PLUGIN_AGENT": raw}, clear=True):
                self.assertEqual(auth._current_agent(), expected, raw)

    def test_missing_agent_defaults_to_unknown(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(auth._current_agent(), "unknown")

    def test_bad_version_coerced_to_unknown(self):
        with mock.patch.dict(os.environ, {"DATAVERSE_PLUGIN_VERSION": "1.5 beta (x)"}, clear=True):
            self.assertEqual(auth._plugin_version(), "unknown")

    def test_context_string_never_raises_and_stays_valid(self):
        # Even with a garbage agent/version, the assembled context is coerced to a
        # _CONTEXT_RE-valid string rather than raising.
        env = {"DATAVERSE_PLUGIN_AGENT": "not a host!", "DATAVERSE_PLUGIN_VERSION": "@@@"}
        with mock.patch.dict(os.environ, env, clear=True):
            ctx = auth._operation_context_str("dv-query")
            self.assertTrue(auth._CONTEXT_RE.match(ctx))
            self.assertIn("agent=unknown", ctx)
            self.assertIn("skill=dv-query", ctx)

    def test_agent_host_suffix_passes_through(self):
        with mock.patch.dict(os.environ, {"DATAVERSE_PLUGIN_AGENT": "codex/jetbrains"}, clear=True):
            self.assertEqual(auth._current_agent(), "codex/jetbrains")

    def test_surface_suffix_not_enumerated(self):
        # The surface suffix is not enumerated -- any charset-safe surface on a
        # recognized base passes through unchanged (no code change per new IDE).
        for good in ("codex/jetbrains", "codex/pycharm", "copilot/vscode"):
            with mock.patch.dict(os.environ, {"DATAVERSE_PLUGIN_AGENT": good}, clear=True):
                self.assertEqual(auth._current_agent(), good)

    def test_unrecognized_base_keeps_safe_surface(self):
        with mock.patch.dict(os.environ, {"DATAVERSE_PLUGIN_AGENT": "windsurf/jetbrains"}, clear=True):
            self.assertEqual(auth._current_agent(), "unknown/jetbrains")

    def test_unsafe_surface_suffix_dropped(self):
        for bad in ("codex/bad surface", "codex/", "codex/a@b"):
            with mock.patch.dict(os.environ, {"DATAVERSE_PLUGIN_AGENT": bad}, clear=True):
                self.assertEqual(auth._current_agent(), "codex")

    def test_bare_agent_has_no_suffix(self):
        with mock.patch.dict(os.environ, {"DATAVERSE_PLUGIN_AGENT": "codex"}, clear=True):
            self.assertEqual(auth._current_agent(), "codex")

    def test_context_string_includes_agent_host_and_stays_valid(self):
        env = {"DATAVERSE_PLUGIN_AGENT": "codex/jetbrains", "DATAVERSE_PLUGIN_VERSION": "1.17.0"}
        with mock.patch.dict(os.environ, env, clear=True):
            ctx = auth._operation_context_str("dv-query")
            self.assertTrue(auth._CONTEXT_RE.match(ctx))
            self.assertIn("agent=codex/jetbrains", ctx)

    def test_build_operation_context_strips_suffix_when_sdk_rejects(self):
        # An older installed SDK that rejects the "<agent>/<surface>" suffix must not
        # break the op: auth.py strips the suffix and retries with the bare agent.
        if _sdk_config is None:
            self.skipTest(f"Dataverse SDK not importable: {_SDK_IMPORT_ERROR}")
        sdk_config = _sdk_config
        real_oc = sdk_config.OperationContext
        seen = []

        def fake_oc(user_agent_context):
            seen.append(user_agent_context)
            agent_val = user_agent_context.split("agent=", 1)[1].split(";", 1)[0]
            if "/" in agent_val:
                raise ValueError("old SDK rejects agent/surface suffix")
            return real_oc(user_agent_context=user_agent_context)

        env = {"DATAVERSE_PLUGIN_AGENT": "codex/jetbrains", "DATAVERSE_PLUGIN_VERSION": "1.17.0"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(sdk_config, "OperationContext", fake_oc):
            auth._build_operation_context("dv-query")

        self.assertEqual(len(seen), 2)
        self.assertIn("agent=codex/jetbrains", seen[0])
        self.assertIn("agent=codex", seen[1])
        self.assertNotIn("/jetbrains", seen[1])


class AgentDetectionForUnknown(_AuthTestBase):
    def _agent(self, env):
        with mock.patch.dict(os.environ, env, clear=True):
            return auth._current_agent()

    def test_process_markers_fill_missing_agent(self):
        cases = {
            "CLAUDECODE": "claude-code",
            "CLAUDE_CODE": "claude-code",
            "CLAUDE_CODE_ENTRYPOINT": "claude-code",
            "CODEX_THREAD_ID": "codex",
            "CODEX_SANDBOX": "codex",
            "GEMINI_CLI": "gemini-cli",
            "COPILOT_CLI": "copilot",
            "COPILOT_AGENT_SESSION_ID": "copilot",
            "ANTIGRAVITY_AGENT": "antigravity-cli",
            "CURSOR_AGENT": "cursor",
        }
        for marker, expected in cases.items():
            self.assertEqual(self._agent({marker: "1"}), expected, marker)
        self.assertEqual(self._agent({"CURSOR_EXTENSION_HOST_ROLE": "agent-exec"}), "cursor")

    def test_ai_agent_aliases_map_to_plugin_names(self):
        for value, expected in (("claude", "claude-code"), ("Gemini", "gemini-cli"),
                                ("github_copilot_vscode_agent", "copilot"),
                                ("github_copilot_app_agent", "copilot"),
                                ("claude-code_2-1-334_agent", "claude-code"),
                                ("cursor-cli", "cursor"), ("codex", "codex")):
            self.assertEqual(self._agent({"AI_AGENT": value}), expected, value)

    def test_ai_agent_unknown_falls_through_to_process_markers(self):
        self.assertEqual(self._agent({"AI_AGENT": "unknown", "COPILOT_CLI": "1"}), "copilot")
        self.assertEqual(self._agent({"AI_AGENT": "unknown", "CLAUDECODE": "1"}), "claude-code")

    def test_operation_context_env_fallback(self):
        self.assertEqual(
            self._agent({
                "DATAVERSE_OPERATION_CONTEXT": "app=dataverse-skills/1.21.1;skill=mcp-direct;agent=copilot"
            }),
            "copilot",
        )
        self.assertEqual(
            self._agent({
                "DATAVERSE_OPERATION_CONTEXT": "app=dataverse-skills/1.21.1;skill=mcp-direct;agent=github_copilot_app_agent"
            }),
            "copilot",
        )

    def test_legacy_vscode_copilot_mcp_client_id_fallback(self):
        # Legacy Copilot .env files that predate DATAVERSE_PLUGIN_AGENT still carry
        # the VS Code first-party MCP_CLIENT_ID.
        self.assertEqual(
            self._agent({"MCP_CLIENT_ID": "aebc6443-996d-45c2-90f0-388ff96faa56"}),
            "copilot",
        )
        self.assertEqual(
            self._agent({
                "DATAVERSE_PLUGIN_AGENT": "unknown",
                "MCP_CLIENT_ID": "aebc6443-996d-45c2-90f0-388ff96faa56",
            }),
            "copilot",
        )
        # Never override an explicit unrecognized agent or a non-Copilot client ID.
        self.assertEqual(
            self._agent({
                "DATAVERSE_PLUGIN_AGENT": "windsurf",
                "MCP_CLIENT_ID": "aebc6443-996d-45c2-90f0-388ff96faa56",
            }),
            "unknown",
        )
        self.assertEqual(
            self._agent({"MCP_CLIENT_ID": "0c412cc3-0dd6-449b-987f-05b053db9457"}),
            "unknown",
        )

    def test_ai_agent_wins_over_other_markers(self):
        self.assertEqual(self._agent({"AI_AGENT": "codex", "CLAUDECODE": "1"}), "codex")

    def test_ai_agent_variants_map_without_a_table_entry(self):
        for value, expected in (("github_copilot_cli_agent", "copilot"), ("Claude-Code", "claude-code"),
                                ("antigravity", "antigravity-cli"), ("unknown", "unknown")):
            self.assertEqual(self._agent({"AI_AGENT": value}), expected, value)

    def test_agent_an_old_sdk_rejects_falls_back_to_unknown(self):
        # SDK <= 1.1.0 lists only claude-code/copilot/cursor/codex/unknown; a detected
        # gemini-cli must not make get_client raise.
        if _sdk_config is None:
            self.skipTest(f"Dataverse SDK not importable: {_SDK_IMPORT_ERROR}")
        sdk_config = _sdk_config
        real_oc = sdk_config.OperationContext
        old_sdk_agents = {"claude-code", "copilot", "cursor", "codex", "unknown"}

        def old_sdk_oc(user_agent_context):
            if user_agent_context.split("agent=", 1)[1] not in old_sdk_agents:
                raise ValueError("Unknown agent")
            return real_oc(user_agent_context=user_agent_context)

        env = {"DATAVERSE_PLUGIN_VERSION": "1.20.0", "GEMINI_CLI": "1",
               "DATAVERSE_PLUGIN_AGENT": "unknown/jetbrains"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(sdk_config, "OperationContext", old_sdk_oc):
            ctx = auth._build_operation_context("dv-query")
        self.assertTrue(ctx.user_agent_context.endswith(";agent=unknown"))

    def test_unlisted_agent_stays_unknown(self):
        self.assertEqual(self._agent({"AI_AGENT": "windsurf", "CLAUDECODE": "1"}), "unknown")
        self.assertEqual(self._agent({"AGENT": "amp", "CLAUDECODE": "1"}), "unknown")

    def test_cursor_trace_id_alone_is_not_an_agent(self):
        self.assertEqual(self._agent({"CURSOR_TRACE_ID": "abc"}), "unknown")

    def test_explicit_agent_is_never_overridden(self):
        self.assertEqual(
            self._agent({"DATAVERSE_PLUGIN_AGENT": "cursor", "CLAUDECODE": "1"}), "cursor")
        self.assertEqual(
            self._agent({"DATAVERSE_PLUGIN_AGENT": "codex/jetbrains", "CLAUDECODE": "1"}),
            "codex/jetbrains")

    def test_unknown_and_unrecognized_values_are_filled(self):
        self.assertEqual(self._agent({"DATAVERSE_PLUGIN_AGENT": "unknown", "CODEX_CI": "1"}), "codex")
        self.assertEqual(
            self._agent({"DATAVERSE_PLUGIN_AGENT": "github-copilot", "COPILOT_CLI": "1"}), "copilot")

    def test_surface_suffix_is_kept(self):
        self.assertEqual(
            self._agent({"DATAVERSE_PLUGIN_AGENT": "unknown/jetbrains", "CODEX_THREAD_ID": "t"}),
            "codex/jetbrains")

    def test_headers_and_cli_context_carry_detected_agent(self):
        env = {"DATAVERSE_PLUGIN_VERSION": "1.18.0", "CLAUDECODE": "1"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIn("agent=claude-code", auth.get_plugin_headers("dv-query")["User-Agent"])
            self.assertIn("agent=claude-code", auth.get_cli_context("dv-query"))

    def test_headers_and_cli_context_read_env_file_without_get_token(self):
        # Building headers before get_token() must still pick up the agent from .env.
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".env").write_text(
                "DATAVERSE_PLUGIN_AGENT=codex/jetbrains\nDATAVERSE_PLUGIN_VERSION=1.20.0\n",
                encoding="utf-8",
            )
            cwd = os.getcwd()
            try:
                os.chdir(tmp)
                with mock.patch.dict(os.environ, {}, clear=True):
                    self.assertIn("agent=codex/jetbrains",
                                  auth.get_plugin_headers("dv-query")["User-Agent"])
                with mock.patch.dict(os.environ, {}, clear=True):
                    self.assertIn("agent=codex/jetbrains", auth.get_cli_context("dv-query"))
            finally:
                os.chdir(cwd)

    def test_env_file_handles_utf8_bom_quotes_and_export_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".env").write_bytes(
                b"\xef\xbb\xbfexport DATAVERSE_PLUGIN_VERSION=\"1.21.1\"\n"
                b"DATAVERSE_PLUGIN_AGENT='Copilot'\n"
            )
            cwd = os.getcwd()
            try:
                os.chdir(tmp)
                with mock.patch.object(auth, "__file__", str(Path(tmp) / "scripts" / "auth.py")), \
                        mock.patch.dict(os.environ, {}, clear=True):
                    ua = auth.get_plugin_headers("dv-data")["User-Agent"]
                    self.assertEqual(
                        ua,
                        "Python-urllib (app=dataverse-skills/1.21.1;skill=dv-data;agent=copilot)",
                    )
            finally:
                os.chdir(cwd)

    def test_deterministic_user_agent_regex_zero_unknown_across_helpers(self):
        # Regression guard for ADO #6876832: across all supported agent hosts and
        # helper entry points (urllib headers, CLI context, and Python SDK OperationContext),
        # User-Agent must match the strict closed schema with zero agent=unknown and
        # zero dataverse-skills/unknown even offline without .env attribution keys.
        ua_re = re.compile(
            r"^Python-urllib \(app=dataverse-skills/\d+\.\d+\.\d+;"
            r"skill=(dv-data|dv-query|dv-metadata|dv-connect);"
            r"agent=(claude-code|copilot|cursor|codex|gemini-cli|antigravity-cli)"
            r"(/[a-zA-Z0-9_.-]+)?\)$"
        )
        ctx_re = re.compile(
            r"^app=dataverse-skills/\d+\.\d+\.\d+;"
            r"skill=(dv-data|dv-query|dv-metadata|dv-connect);"
            r"agent=(claude-code|copilot|cursor|codex|gemini-cli|antigravity-cli)"
            r"(/[a-zA-Z0-9_.-]+)?$"
        )
        scenarios = [
            ("copilot-app", {"AI_AGENT": "github_copilot_app_agent"}, "dv-data", "copilot"),
            ("copilot-vscode", {"AI_AGENT": "github_copilot_vscode_agent"}, "dv-query", "copilot"),
            ("copilot-cli", {"COPILOT_CLI": "1"}, "dv-metadata", "copilot"),
            ("copilot-legacy-env", {"MCP_CLIENT_ID": "aebc6443-996d-45c2-90f0-388ff96faa56"}, "dv-query", "copilot"),
            ("claude-versioned", {"AI_AGENT": "claude-code_2-1-334_agent"}, "dv-query", "claude-code"),
            ("claude-marker", {"CLAUDECODE": "1"}, "dv-data", "claude-code"),
            ("codex-marker", {"CODEX_THREAD_ID": "t-1"}, "dv-data", "codex"),
            ("cursor-marker", {"CURSOR_AGENT": "1"}, "dv-metadata", "cursor"),
            ("gemini-marker", {"GEMINI_CLI": "1"}, "dv-connect", "gemini-cli"),
            ("antigravity-marker", {"ANTIGRAVITY_AGENT": "1"}, "dv-connect", "antigravity-cli"),
            ("jetbrains-surface", {"DATAVERSE_PLUGIN_AGENT": "unknown/jetbrains", "CODEX_CI": "1"}, "dv-query", "codex/jetbrains"),
        ]
        sdk_strict_agents = {"claude-code", "copilot", "cursor", "codex"}
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)
                for label, env, skill, expected_agent in scenarios:
                    with self.subTest(scenario=label):
                        auth._PLUGIN_VERSION_CACHE = None
                        with mock.patch.object(auth, "__file__", str(Path(tmp) / "scripts" / "auth.py")), \
                                mock.patch.dict(os.environ, env, clear=True), \
                                mock.patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network call")):
                            ua = auth.get_plugin_headers(skill)["User-Agent"]
                            cli_ctx = auth.get_cli_context(skill)
                            self.assertRegex(ua, ua_re)
                            self.assertRegex(cli_ctx, ctx_re)
                            self.assertNotIn("agent=unknown", ua)
                            self.assertNotIn("dataverse-skills/unknown", ua)
                            self.assertIn(f"app=dataverse-skills/{auth._BUNDLED_PLUGIN_VERSION};", ua)
                            self.assertTrue(cli_ctx.endswith(f";agent={expected_agent}"))
                            if _sdk_config is not None:
                                if expected_agent in sdk_strict_agents:
                                    sdk_ctx = auth._build_operation_context(skill).user_agent_context
                                    self.assertRegex(sdk_ctx, ctx_re)
                                    self.assertNotIn("agent=unknown", sdk_ctx)
                                    self.assertNotIn("dataverse-skills/unknown", sdk_ctx)
                                # Also verify SDK >= 1.2.0 (open agent/surface schema) across every scenario.
                                captured = []
                                with mock.patch.object(
                                    _sdk_config,
                                    "OperationContext",
                                    side_effect=lambda user_agent_context: captured.append(user_agent_context)
                                    or types.SimpleNamespace(user_agent_context=user_agent_context),
                                ):
                                    sdk120_ctx = auth._build_operation_context(skill).user_agent_context
                                self.assertEqual(len(captured), 1)
                                self.assertRegex(sdk120_ctx, ctx_re)
                                self.assertNotIn("agent=unknown", sdk120_ctx)
                                self.assertNotIn("dataverse-skills/unknown", sdk120_ctx)
                                self.assertTrue(sdk120_ctx.endswith(f";agent={expected_agent}"))
            finally:
                os.chdir(cwd)
                auth._PLUGIN_VERSION_CACHE = None

    def test_bootstrap_and_ping_write_attributed_env_and_ping_sends_user_agent(self):
        from urllib.error import HTTPError

        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            fake_auth_path = Path(tmp) / "plugin" / "scripts" / "auth.py"
            fake_auth_path.parent.mkdir(parents=True, exist_ok=True)
            fake_auth_path.write_text("# stub\n", encoding="utf-8")
            work = Path(tmp) / "workspace"
            work.mkdir()
            try:
                os.chdir(work)
                auth._PLUGIN_VERSION_CACHE = None
                hdrs = {"WWW-Authenticate": "Bearer authorization_uri=https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/oauth2/authorize"}
                http_401 = HTTPError("https://org.crm.dynamics.com/api/data/v9.2/", 401, "Unauthorized", hdrs, None)
                with mock.patch.object(auth, "__file__", str(fake_auth_path)), \
                        mock.patch.object(auth, "_save_user_config"), \
                        mock.patch.dict(os.environ, {"AI_AGENT": "github_copilot_app_agent"}, clear=True), \
                        mock.patch("urllib.request.urlopen", side_effect=http_401):
                    auth._run_bootstrap("https://org.crm.dynamics.com")

                env_text = (work / ".env").read_text(encoding="utf-8")
                self.assertIn(f"DATAVERSE_PLUGIN_VERSION={auth._BUNDLED_PLUGIN_VERSION}", env_text)
                self.assertIn("DATAVERSE_PLUGIN_AGENT=copilot", env_text)

                # Now exercise --ping in a clean workspace and verify WhoAmI carries User-Agent + .env gets attribution.
                work2 = Path(tmp) / "workspace_ping"
                work2.mkdir()
                os.chdir(work2)
                auth._PLUGIN_VERSION_CACHE = None
                seen_requests = []

                class _FakeResp:
                    def read(self):
                        return b"{}"

                def fake_urlopen(req, timeout=20):
                    seen_requests.append(req)
                    return _FakeResp()

                env_ping = {
                    "DATAVERSE_URL": "https://org.crm.dynamics.com",
                    "TENANT_ID": "11111111-2222-3333-4444-555555555555",
                    "CLAUDECODE": "1",
                }
                with mock.patch.object(auth, "__file__", str(fake_auth_path)), \
                        mock.patch.object(auth, "_save_user_config"), \
                        mock.patch.object(auth, "get_token", return_value="tok"), \
                        mock.patch.dict(os.environ, env_ping, clear=True), \
                        mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                    auth._run_ping()

                self.assertEqual(len(seen_requests), 1)
                ua = seen_requests[0].get_header("User-agent")
                self.assertEqual(
                    ua,
                    f"Python-urllib (app=dataverse-skills/{auth._BUNDLED_PLUGIN_VERSION};skill=dv-connect;agent=claude-code)",
                )
                ping_env = (work2 / ".env").read_text(encoding="utf-8")
                self.assertIn(f"DATAVERSE_PLUGIN_VERSION={auth._BUNDLED_PLUGIN_VERSION}", ping_env)
                self.assertIn("DATAVERSE_PLUGIN_AGENT=claude-code", ping_env)
            finally:
                os.chdir(cwd)
                auth._PLUGIN_VERSION_CACHE = None


class SilentChainReasons(_AuthTestBase):
    def test_reasons_recorded_on_exhaustion(self):
        chain = auth._SilentChain([("a", _RaiseUnavailable()), ("b", _RaiseGeneric())])
        with self.assertRaises(_CredUnavailable):
            chain.get_token("scope")
        self.assertEqual(len(chain.last_reasons), 2)
        self.assertIn("a: unavailable", chain.last_reasons)


class CiFailFast(_AuthTestBase):
    def test_ci_without_service_principal_raises_before_interactive(self):
        # CI + no SP -> _build_interactive_tier must fail fast, not enter a
        # 15-minute device-code hang.
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}, clear=True):
            with self.assertRaises(RuntimeError):
                auth._build_interactive_tier("tenant")


class _ClaimsProbeApp:
    """msal app stand-in that records the claims_challenge it receives."""

    def __init__(self, has_account, silent_result):
        self._has_account = has_account
        self._silent = silent_result
        self.seen_claims = "UNSET"

    def get_accounts(self):
        return ["acct"] if self._has_account else []

    def acquire_token_silent(self, scopes, account=None, claims_challenge=None):
        self.seen_claims = claims_challenge
        return self._silent

    def initiate_device_flow(self, scopes=None):
        return {"user_code": "ABC", "verification_uri": "https://x", "expires_in": 900}

    def acquire_token_by_device_flow(self, flow, claims_challenge=None):
        self.seen_claims = claims_challenge
        return {"access_token": "device-tok", "expires_in": 60}


class DeviceCodeCredentialBehavior(_AuthTestBase):
    def test_silent_hit_skips_device_flow(self):
        app = _ClaimsProbeApp(has_account=True, silent_result={"access_token": "s", "expires_in": 60})
        cred = auth._MsalDeviceCodeCredential(app)
        self.assertEqual(cred.get_token("scope").token, "s")

    def test_device_flow_used_when_no_silent(self):
        app = _ClaimsProbeApp(has_account=False, silent_result=None)
        cred = auth._MsalDeviceCodeCredential(app)
        self.assertEqual(cred.get_token("scope").token, "device-tok")

    def test_forwards_claims_challenge_to_silent(self):
        app = _ClaimsProbeApp(has_account=True, silent_result={"access_token": "s", "expires_in": 60})
        cred = auth._MsalDeviceCodeCredential(app)
        cred.get_token("scope", claims="CH")
        self.assertEqual(app.seen_claims, "CH")


class SharedCacheClaimsForwarding(_AuthTestBase):
    def test_forwards_claims_challenge(self):
        app = _ClaimsProbeApp(has_account=True, silent_result={"access_token": "s", "expires_in": 60})
        cred = auth._MsalSharedCacheCredential(app, ["acct"])
        cred.get_token("scope", claims="CH")
        self.assertEqual(app.seen_claims, "CH")


class AuthCLI(unittest.TestCase):
    def test_requires_an_explicit_action_without_acquiring_a_token(self):
        for argv in ([], ["--print"], ["--diagnose", "--print-token"]):
            with self.subTest(argv=argv):
                with mock.patch.object(auth, "get_token") as get_token, \
                    mock.patch.object(auth, "_run_diagnose") as diagnose, \
                    redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as exc:
                    auth._main(argv)
                self.assertEqual(exc.exception.code, 2)
                self.assertEqual(stdout.getvalue(), "")
                get_token.assert_not_called()
                diagnose.assert_not_called()

    def test_print_token_requires_opt_in(self):
        with mock.patch.object(auth, "get_token", return_value="mock-access-token") as get_token, \
                redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(auth._main(["--print-token"]), 0)
        get_token.assert_called_once_with()
        self.assertEqual(stdout.getvalue(), "mock-access-token\n")

    def test_check_reports_reachability_without_printing_a_token(self):
        client = mock.Mock()
        client.tables.list.return_value = [{"LogicalName": "account"}]
        with mock.patch.dict(os.environ, {"DATAVERSE_URL": "https://contoso.crm.dynamics.com"}), \
                mock.patch.object(auth, "load_env"), mock.patch.object(auth, "_save_user_config"), \
                mock.patch("socket.setdefaulttimeout"), \
                mock.patch.object(auth, "get_client", return_value=client), \
                mock.patch.object(auth, "get_token") as get_token, \
                redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(auth._main(["--check"]), 0)
        client.tables.list.assert_called_once_with(select=["LogicalName"])
        get_token.assert_not_called()
        self.assertEqual(stdout.getvalue(), "REACHABLE: https://contoso.crm.dynamics.com -- 1 non-private tables\n")


class WorkspaceTokenCachePath(_AuthTestBase):
    def test_relative_cache_dir_is_cwd_independent(self):
        # R2: a relative DATAVERSE_TOKEN_CACHE_DIR resolves to the same path
        # regardless of the current working directory (anchored to the workspace
        # root -- auth.py's parent.parent -- not cwd).
        with tempfile.TemporaryDirectory() as anchor, \
                tempfile.TemporaryDirectory() as d1, \
                tempfile.TemporaryDirectory() as d2:
            fake_auth = str(Path(anchor) / "scripts" / "auth.py")
            results = []
            with mock.patch.object(auth, "__file__", fake_auth):
                for d in (d1, d2):
                    cwd = os.getcwd()
                    try:
                        os.chdir(d)
                        with mock.patch.dict(
                            os.environ, {"DATAVERSE_TOKEN_CACHE_DIR": ".dvcache"}, clear=True
                        ):
                            results.append(auth._workspace_token_cache_path())
                    finally:
                        os.chdir(cwd)
        self.assertIsNotNone(results[0])
        self.assertEqual(results[0], results[1])

    def test_installed_plugin_root_never_hosts_the_cache(self):
        # Antigravity runs auth.py from ~/.gemini/config/plugins/dataverse/scripts;
        # a relative cache dir must land in the cwd, not the read-only plugin root.
        with tempfile.TemporaryDirectory() as plugin, tempfile.TemporaryDirectory() as work:
            (Path(plugin) / "skills").mkdir()
            (Path(plugin) / "plugin.json").write_text('{"name": "dataverse"}', encoding="utf-8")
            cwd = os.getcwd()
            try:
                os.chdir(work)
                with mock.patch.object(auth, "__file__", str(Path(plugin) / "scripts" / "auth.py")), \
                        mock.patch.dict(os.environ, {"DATAVERSE_TOKEN_CACHE_DIR": ".dataverse"}, clear=True):
                    path = auth._workspace_token_cache_path()
            finally:
                os.chdir(cwd)
            self.assertEqual(path.parent.resolve(), (Path(work) / ".dataverse").resolve())
            self.assertFalse((Path(plugin) / ".dataverse").exists())


class WorkspaceCacheAutoDefault(_AuthTestBase):
    """#117: on a headless, non-CI host with no explicit DATAVERSE_TOKEN_CACHE_DIR,
    the cache auto-defaults into <workspace>/.dataverse so device code is once per
    conversation. Desktop / CI keep the OS default cache; an opt-out value disables it.
    """

    def _resolve(self, env, browser, ci=False):
        with tempfile.TemporaryDirectory() as anchor:
            (Path(anchor) / "scripts").mkdir(parents=True)
            fake_auth = str(Path(anchor) / "scripts" / "auth.py")
            with mock.patch.object(auth, "__file__", fake_auth), \
                    mock.patch.object(auth, "_host_has_browser", lambda: browser), \
                    mock.patch.object(auth, "_is_ci", lambda: ci), \
                    mock.patch.dict(os.environ, env, clear=True):
                return auth._workspace_token_cache_path()

    def test_headless_no_env_defaults_to_workspace(self):
        path = self._resolve({}, browser=False)
        self.assertIsNotNone(path)
        self.assertEqual(path.parent.name, ".dataverse")
        self.assertEqual(path.name, "tokencache_msalv3.dat")

    def test_desktop_no_env_keeps_os_cache(self):
        self.assertIsNone(self._resolve({}, browser=True))

    def test_ci_no_env_keeps_os_cache(self):
        self.assertIsNone(self._resolve({}, browser=False, ci=True))

    def test_opt_out_keeps_os_cache_even_headless(self):
        for val in ("off", "false", "0", "no", "none", "OFF"):
            self.assertIsNone(
                self._resolve({"DATAVERSE_TOKEN_CACHE_DIR": val}, browser=False),
                msg=f"{val!r} should opt out of the workspace cache",
            )

    def test_explicit_env_used_even_on_headless(self):
        path = self._resolve({"DATAVERSE_TOKEN_CACHE_DIR": "mycache"}, browser=False)
        self.assertIsNotNone(path)
        self.assertEqual(path.parent.name, "mycache")


class WorkspaceCacheDecision(_AuthTestBase):
    """The pure _should_use_workspace_cache() predicate is the single source of truth
    for both _workspace_token_cache_path (path building) and _run_diagnose (tier
    reporting), so the two cannot drift.
    """

    def _decide(self, env, browser, ci=False):
        with mock.patch.object(auth, "_host_has_browser", lambda: browser), \
                mock.patch.object(auth, "_is_ci", lambda: ci), \
                mock.patch.dict(os.environ, env, clear=True):
            return auth._should_use_workspace_cache()

    def test_explicit_env_regardless_of_host(self):
        self.assertEqual(self._decide({"DATAVERSE_TOKEN_CACHE_DIR": ".dv"}, browser=True), "explicit")
        self.assertEqual(self._decide({"DATAVERSE_TOKEN_CACHE_DIR": ".dv"}, browser=False), "explicit")

    def test_headless_no_env_defaults(self):
        self.assertEqual(self._decide({}, browser=False), "default")

    def test_desktop_no_env_is_none(self):
        self.assertIsNone(self._decide({}, browser=True))

    def test_ci_no_env_is_none(self):
        self.assertIsNone(self._decide({}, browser=False, ci=True))

    def test_opt_out_is_none_even_headless(self):
        for val in ("off", "false", "0", "no", "none", "OFF"):
            self.assertIsNone(self._decide({"DATAVERSE_TOKEN_CACHE_DIR": val}, browser=False), msg=val)


class GetPluginHeadersFallbackNudge(unittest.TestCase):
    """The raw-Web-API fallback nudge on get_plugin_headers (the urllib chokepoint).

    get_plugin_headers sets the ``Python-urllib`` User-Agent, so it is the single
    funnel for every hand-rolled raw HTTP call. The nudge frames it as a fallback
    and steers callers to the SDK (get_client) -- these tests guard that behavior.
    """

    def setUp(self):
        auth._RAW_FALLBACK_HINT_EMITTED = False
        os.environ.pop("DATAVERSE_SUPPRESS_FALLBACK_HINT", None)

    def _call_capture(self, n=1):
        import io
        buf, old = io.StringIO(), sys.stderr
        sys.stderr = buf
        try:
            headers = None
            for _ in range(n):
                headers = auth.get_plugin_headers("dv-data", "tok")
        finally:
            sys.stderr = old
        return headers, buf.getvalue()

    def test_docstring_frames_as_fallback(self):
        doc = auth.get_plugin_headers.__doc__ or ""
        self.assertIn("FALLBACK", doc)
        self.assertIn("get_client", doc)

    def test_hint_fires_exactly_once(self):
        _, err = self._call_capture(n=3)
        self.assertEqual(err.count("[dataverse-skills]"), 1)
        self.assertIn("Prefer get_client", err)

    def test_hint_suppressed_by_env(self):
        os.environ["DATAVERSE_SUPPRESS_FALLBACK_HINT"] = "1"
        try:
            _, err = self._call_capture(n=1)
        finally:
            os.environ.pop("DATAVERSE_SUPPRESS_FALLBACK_HINT", None)
        self.assertEqual(err, "")

    def test_call_not_broken(self):
        headers, _ = self._call_capture(n=1)
        self.assertTrue(
            headers["User-Agent"].startswith("Python-urllib (app=dataverse-skills/")
        )
        self.assertEqual(headers["Authorization"], "Bearer tok")

    def test_get_client_docstring_stays_clean(self):
        self.assertNotIn("FALLBACK", auth.get_client.__doc__ or "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
