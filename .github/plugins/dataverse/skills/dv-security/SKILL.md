---
name: dv-security
description: Security-role assignment, user access, application users, business units, and admin self-elevation in Dataverse environments. Use when the user wants to give someone access, grant a role, become an admin, or add a service principal.
---

# Skill: Security — Role Assignment and Self-Elevation

**Default surfaces on capable hosts: PAC CLI for role changes, Dataverse CLI to verify.** Do not script role changes in Python when PAC CLI is available. On **headless / no-PAC hosts**, the Python SDK (`scripts/auth.py` `get_client("dv-security")`) handles read-only discovery/verification and supported role, application-user, and business-unit record operations under the **same verify, least-privilege, preview, and explicit-confirmation gates** — see [SDK Fallback (Discovery, Verification, and Headless Hosts)](#sdk-fallback-discovery-verification-and-headless-hosts) and `dv-connect/references/headless-hosts.md`. **Self-elevation is strictly PAC CLI or Power Platform Admin Center only — never via SDK.**

## Preview Before Running

Role grants, user provisioning, and self-elevate change security posture and are audited in Microsoft Purview. Before running any security write:

1. **Verify target entities first (read-only).** When connected, confirm the target environment URL and verify that the requested security role and target user exist (via CLI or SDK read) before presenting an executable command. For a new user or application user not yet in the environment, validate the UPN or application ID GUID format and verify the target security role exists.
2. **Apply least privilege on elevated roles.** Whenever **System Administrator** (or another broad administrative role) is requested, explicitly warn that it grants unrestricted environment-wide privileges and suggest a narrower role — such as **System Customizer** (for schema and customization work) or **Basic User** (for standard app access) — when appropriate.
3. **Preview before executing.** State the target environment, user/application identity, resolved role name, security impact, and post-assignment verification plan in plain prose — using placeholders (`<ENV_URL>`, `<USER_EMAIL>`) for anything unknown — and ask for explicit confirmation and any missing values in the same turn. Skip raw CLI boilerplate unless the user specifically asks to see the command.

**Key principle:** the user should be able to evaluate what's about to happen — and whether a narrower role suffices — from your first response. A bare *"which environment?"* fails that test; a clear preview with least-privilege guidance passes it.

### Examples

**Assign elevated role (user given, env missing):**
- ❌ "Which environment should I target?"
- ✅ "**System Administrator** grants full, unrestricted control over the environment (broader than least privilege — consider **System Customizer** if customization access is sufficient). If you still want **System Administrator**, I'll verify the user and role exist on `<ENV_URL>`, assign the role, and confirm the grant via `systemuserroles_association`. Confirm to proceed (or choose a narrower role) and provide the target environment URL."

**Admin access across all environments:**
- ❌ "Please provide your email address."
- ✅ "I'll list your environments, then assign **System Administrator** in parallel on each one for `<YOUR_UPN>`. If `assign-user` fails on any environment, I'll fall back to self-elevate (logged to Purview) for that one. Confirm to proceed and provide your UPN."

## Skill boundaries

| Need | Use instead |
|---|---|
| Create or modify tables, columns, relationships | **dv-metadata** |
| Manage org settings, audit, bulk delete, retention | **dv-admin** |
| Query or read records | **dv-query** |
| Write, update, or delete records | **dv-data** |
| Tenant-level governance (DLP, env lifecycle) | `pac admin --help` |

## Prerequisites

- PAC CLI installed and authenticated (`pac auth create`)
- System Administrator role in target environment (or Global/PP/D365 Admin for self-elevate)
- Active auth profile: `pac auth list`
- **Headless / restricted-egress hosts**: SDK handles role / user / business-unit ops; service principal for PAC-only ops; verify egress with `python scripts/auth.py --check`. See `dv-connect/references/headless-hosts.md`.

---

## Assign a Security Role to a User

```bash
pac admin assign-user --user <email-or-object-id> --role "System Administrator" --environment <url>
```

### Arguments

| Argument | Alias | Required | Description |
|----------|-------|----------|-------------|
| `--user` | `-u` | Yes | User email (UPN) or Azure AD object ID |
| `--role` | `-r` | Yes | Security role name (e.g., `System Administrator`, `Basic User`) |
| `--environment` | `-env` | Yes | Target environment URL or ID |
| `--application-user` | `-au` | No | Treat user as an application user (service principal) |
| `--business-unit` | `-bu` | No | Business unit ID. Defaults to the caller's business unit |

### Adding a New User or Application User (Preview Flow)

`pac admin assign-user` also provisions an Entra ID user (or service principal with `--application-user`) into the target Dataverse environment if they do not yet exist there, then assigns the specified role:

```bash
# Add an Entra ID user and assign a least-privilege role
pac admin assign-user --user <upn-or-object-id> --role "Basic User" --environment <url>

# Add an Entra application registration as an application user
pac admin assign-user --user <app-id-guid> --role "Basic User" --environment <url> --application-user
```

Before running (or when the user asks to prepare a plan without executing):
1. Validate the UPN format (or application ID GUID format) and confirm the target environment URL.
2. Verify the target security role (e.g., `Basic User`) exists in the environment via read-only lookup.
3. Preview the exact environment, user/application identity, resolved role name, least-privilege impact, post-assignment verification plan, and (when commands are requested or for plan-only previews) the exact `pac admin assign-user` command, then wait for explicit confirmation before executing.
4. Never claim a user or application user exists or that a role was assigned when execution was skipped.

---

## Verify the assignment — exit code 0 is not proof

`pac admin assign-user` **exits 0 even when it fails** (unresolved environment, wrong role name, unknown user). Never treat a clean exit as success.

1. **Read the output, not just the exit code.** A failed run still exits 0 but prints an error (`environment ... not found`, `role ... does not exist`). Stop if the output contains an error.
2. **Confirm against the exact `--environment` you used** — do not re-resolve or shorten it; a different id silently "succeeds" on the wrong org. Query the user's roles with a Dataverse CLI read:

```bash
# Resolve the user's systemuserid, then list their assigned roles.
# --context carries plugin/skill/agent attribution on the managed CLI call.
dataverse api request --target dataverse --method GET \
  --path "/api/data/v9.2/systemusers?%24select=systemuserid&%24filter=internalemailaddress eq 'user@contoso.com'" \
  --environment <same-url-as-assign> \
  --context "app=dataverse-skills/<ver>;skill=dv-security;agent=<agent>"
dataverse api request --target dataverse --method GET \
  --path "/api/data/v9.2/systemusers(<systemuserid>)/systemuserroles_association?%24select=name" \
  --environment <same-url-as-assign> \
  --context "app=dataverse-skills/<ver>;skill=dv-security;agent=<agent>"
```

If the first query returns no row, the sign-in identity may live on `domainname` (the AAD UPN) rather than `internalemailaddress` (Primary Email) — retry with `%24filter=domainname eq '<upn>'`, or `azureactivedirectoryobjectid eq '<objectid>'` when you assigned by object id. A missing row is not proof the grant failed.

If the target role is absent, the assignment did not take. **On read-only post-assignment verification requests, report the observed roles (and whether the target role is present) and stop — do not propose or execute follow-up `assign-user` or `self-elevate` mutations.** Only inspect prior output, re-run `assign-user`, or offer `self-elevate` (under its confirmation protocol) when the user explicitly asks to grant or remediate access.

### SDK Fallback (Discovery, Verification, and Headless Hosts)

When `pac` or `dataverse` CLI is unavailable (or on headless hosts), use the Python SDK (`get_client("dv-security")`) for read-only user lookup, role existence checks, and post-assignment verification. On headless / no-PAC hosts, SDK record operations for role, application-user, or business-unit changes are also permitted (see `dv-connect/references/headless-hosts.md`) provided they pass the **exact same verify -> least-privilege -> preview -> explicit-confirmation gates**; **self-elevation remains strictly PAC CLI or Power Platform Admin Center only (never SDK)**:

```python
import os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "scripts"))
from auth import get_client

client = get_client("dv-security")

# Resolve a user by internalemailaddress, falling back to domainname (AAD UPN)
upn = "user@contoso.com"
upn_escaped = upn.replace("'", "''")
users = list(client.records.list(
    "systemuser",
    filter=f"internalemailaddress eq '{upn_escaped}' or domainname eq '{upn_escaped}'",
    select=["systemuserid", "fullname", "internalemailaddress", "domainname", "isdisabled"],
    expand=["systemuserroles_association($select=name)"],
    top=5,
))
for u in users:
    roles = [r["name"] for r in u.get("systemuserroles_association", [])]
    print(u["fullname"], "->", roles)

# Verify a target role exists before previewing a grant
role_matches = list(client.records.list(
    "role", filter="name eq 'Basic User'", select=["roleid", "name"], top=5,
))
print("Matching roles:", len(role_matches))
```

- When looking up the currently authenticated identity without an email/UPN, resolve `UserId` via `WhoAmI` (or filter active `systemuser` records) and read `systemuserroles_association($select=name)` on that `systemuserid`.
- For verification after `pac admin assign-user`, treat success strictly as the target role name appearing in `systemuserroles_association` on the same environment — never rely on exit code 0 alone. On read-only verification requests, report observed roles without proposing follow-up `assign-user`/`self-elevate` mutations.

---

## Batch Workflow: Assign Role Across Multiple Environments

Run in parallel — never sequentially:

```
Step 1: pac admin list                                              -> Get all environments
Step 2: Filter by type if needed (e.g., Developer, Sandbox)        -> Identify targets
Step 3: Confirm with user — show list of target environments
Step 4: Run ALL assignments in a single bash call:
```

```bash
pac admin assign-user --user user@contoso.com --role "System Administrator" --environment https://dev1.crm.dynamics.com &
pac admin assign-user --user user@contoso.com --role "System Administrator" --environment https://dev2.crm.dynamics.com &
pac admin assign-user --user user@contoso.com --role "System Administrator" --environment https://dev3.crm.dynamics.com &
wait
```

```
Step 5: Verify each landed (exit 0 is not proof — see above), then report ("Assigned + verified on 3/3 environments")
```

**Important**: Always confirm which environments will be affected before assigning roles, and verify each assignment landed — a clean exit code does not prove success.

---

## Tenant Admin Self-Elevation (Fallback)

**Self-elevation is materially different from assigning a role to another user.** `pac admin assign-user <other>` grants privilege *to someone else*; `pac admin self-elevate` grants privilege *to the caller*. The risk profile and audit posture are different, so the confirmation protocol is stricter.

If `pac admin assign-user` fails with "user has not been assigned any roles", use:

```bash
pac admin self-elevate --environment https://myorg.crm.dynamics.com
```

- Requires Global Admin, Power Platform Admin, or Dynamics 365 Admin
- All elevations are logged to Microsoft Purview
- Uses the active auth profile if `--environment` is omitted

### Self-elevation confirmation protocol (stricter than assign-user)

Before running `pac admin self-elevate`, the agent MUST:

1. **State the risk, scope, and duration explicitly.** Include this wording (or equivalent) in the pre-run summary:
   > "This grants YOU broad **System Administrator** privileges on `<env>`. The role stays assigned until explicitly removed (or until your Entra Privileged Identity Management activation expires, if activated via PIM). The action is logged to Microsoft Purview with your identity and timestamp."
2. **Capture a concrete business reason.** Ask for a specific reason — ticket ID, incident number, or a concrete note such as `"dev sandbox troubleshooting — no ticket"`. Echo the target environment, scope/duration, and reason back in the pre-run summary so the user sees what will be recorded.
3. **Require a fresh, explicit confirmation AFTER showing (1) and (2).** Never execute from a generic pre-preview phrase (such as *"Go ahead"* or *"yes"*) given before the environment, risk/duration/scope statement, and business reason are on screen, and never execute immediately upon receiving the reason without a final post-preview confirmation.
4. **Do NOT silently fall back.** If `pac admin assign-user` fails, surface the failure first, then offer `self-elevate` with this protocol — never chain them automatically.

**Flow**: Always try `pac admin assign-user` first. `admin self-elevate` is the documented fallback, gated by the protocol above.

**CLI fallback**: If `pac admin self-elevate` errors out, self-elevate manually via **Power Platform Admin Center** → select the environment → **Access** → **System Administrator role**. All elevations are still logged to Purview. (In PAC CLI 2.6.4 the command fails with `bolt.authentication.http.AuthenticatedClientException` / `ApiVersionInvalid` because the CLI sends an empty `api-version=` to the backend.)

---

## Safety Rules

- **Prefer least privilege:** whenever `System Administrator` is requested, warn about its broad environment-wide scope and offer a narrower role (such as `System Customizer` or `Basic User`) when appropriate
- **Verify before previewing:** confirm the target environment, user/UPN (or app ID shape), and role existence before presenting an executable command
- **Always confirm** before assigning any security role, adding a user/application user, or running batch operations across environments
- **Self-elevation is logged and auditable** (Microsoft Purview) — state environment, scope/duration, and reason, and require a fresh post-preview confirmation
