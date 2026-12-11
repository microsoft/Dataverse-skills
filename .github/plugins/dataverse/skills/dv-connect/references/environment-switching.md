# Safe Environment Switching & Discovery

Use this guide when switching a workspace to a different Dataverse environment or discovering environments without a known URL.

## Discover Environments Without a URL

Never invent or guess an environment URL. Discover available environments first, present the choices to the user, and wait for their selection:

```bash
# Option 1: PAC CLI (preferred when authenticated)
pac org list
pac admin list

# Option 2: Dataverse CLI (inspect already-saved profiles)
dataverse auth list
```

When PAC CLI is unavailable or you need to query the tenant's Discovery Service directly, use the Global Discovery endpoint:

- `https://globaldisco.crm.dynamics.com/api/discovery/v2.0/Instances` (requires a bearer token scoped to `https://globaldisco.crm.dynamics.com/.default`).

After the user selects an environment:
1. Authenticate to the chosen environment (`dataverse auth create --environment <url>` and `pac auth create --name <profile> --environment <url>`).
2. Verify the resolved environment URL, org ID, and tenant via `dataverse org who` / `pac org who` / `WhoAmI`.
3. **Only after verification succeeds**, write or update `.env`.

If the user asked for guidance only (no live execution), present these discovery, authentication, verification, and `.env` steps in order without running interactive sign-in.

---

## Safe Environment Switch Sequence (Verify Before Updating `.env`)

Never overwrite `.env` before confirming the new environment is reachable and authenticated — otherwise a failed switch leaves `.env` pointing at an unverified or broken target.

1. **Inspect current state:**
   ```bash
   dataverse auth list
   dataverse auth who
   pac auth list
   pac org who
   ```
2. **Authenticate or select the target profile:**
   ```bash
   # Switch to an existing Dataverse CLI profile, or create one for the new URL
   dataverse auth select --name <profile-name>
   # Or create a new profile if none matches the target URL:
   dataverse auth create --environment <target-url>

   # Front-load matching PAC CLI profile for dv-solution / dv-admin / dv-security
   pac auth create --name <profile-name> --environment <target-url>
   ```
3. **Verify the target environment and identity BEFORE editing `.env`:**
   ```bash
   dataverse org who --context "app=dataverse-skills/<ver>;skill=dv-connect;agent=<agent>"
   pac org who --environment <target-url>
   ```
   Confirm the returned environment URL, organization ID, and tenant ID match the user's intended target (and `WhoAmI` resolves the expected user/principal). For live organization identity and current Dataverse version (when `organization.uniquename` is `null` and because `organization` has no `version` column while `initialversion` is provisioning-only), call the read-only unbound Web API functions via `dataverse api request` (with `--context`) or `scripts/auth.py` `get_token()` + `get_plugin_headers("dv-connect", token)` — not `mcp:invoke_api`:
   ```bash
   dataverse api request --target dataverse --method GET --path "/api/data/v9.2/RetrieveCurrentOrganization(AccessType=Microsoft.Dynamics.CRM.EndpointAccessType'Default')" --context "app=dataverse-skills/<ver>;skill=dv-connect;agent=<agent>"
   dataverse api request --target dataverse --method GET --path "/api/data/v9.2/RetrieveVersion()" --context "app=dataverse-skills/<ver>;skill=dv-connect;agent=<agent>"
   ```
4. **Update `.env` only after Step 3 passes:** update `DATAVERSE_URL` and `TENANT_ID` (preserving non-secret attribution keys `MCP_CLIENT_ID`, `DATAVERSE_PLUGIN_VERSION`, `DATAVERSE_PLUGIN_AGENT`, and any CI service-principal path `CLIENT_ID` / `CLIENT_CERTIFICATE_PATH` if applicable).
5. **Re-verify the Python SDK path:**
   ```bash
   python scripts/auth.py --check
   ```
6. **Update MCP server registration** if the host's configured Dataverse MCP entry still points to the old environment URL (see [mcp-configuration.md](mcp-configuration.md)), then remind the user to restart/reload the host.

---

## Actionable Failure Recovery

| Failure | Cause | What to do |
|---|---|---|
| **Wrong or unreachable URL** (DNS error, 404, timeout) | Typo in org name or wrong regional suffix (`.crm.dynamics.com` vs `.crm4.dynamics.com`, etc.) | Do **not** update `.env`. Run `pac org list` / `pac admin list` or query Global Discovery (`https://globaldisco.crm.dynamics.com/api/discovery/v2.0/Instances`) to confirm the exact URL, then re-verify. |
| **Missing permissions / 403** (`prvRead*` denied or user is not a member of the org) | Authenticated identity is disabled, lacks a security role, or is not in the environment's Entra security group | Keep the previous working profile and `.env` unchanged. Report the exact error and ask an environment admin to add the user/app registration to the environment's security group and assign a role (see `dv-security`). |
| **Tenant mismatch** (`AADSTS50020`, `AADSTS700016`, or org belongs to another tenant) | Cached profile belongs to a different Entra tenant than the target URL | Do **not** reuse the old profile. Discover the target org's tenant via the `WWW-Authenticate` header on `https://<org>.crm.dynamics.com/api/data/v9.2/`, then create a separate profile signed in to the target tenant (`dataverse auth create --environment <url>` and `pac auth create --environment <url> --tenant <tenant-id>`). Update `TENANT_ID` in `.env` only after `org who` succeeds. |

---

## Secret Hygiene When Inspecting `.env`

- **Never print raw `.env` contents** (`cat .env`, `cat -A .env`, `type .env`) to terminal output — `.env` may contain `CLIENT_SECRET` or other sensitive values in local workspaces.
- Inspect only variable names (e.g., `grep -o '^[^#=]*' .env`) or redact values before logging.
- Keep `.env`, `.token_cache.bin`, `.dataverse/`, and certificate private key files listed in `.gitignore`.
