# Connect a Dataverse organization to ChatGPT or Claude

Use this guide to connect an existing Dataverse environment as a custom MCP
server, independently of installing the Dataverse skills plugin. A registry
listing makes a server discoverable; it does not configure your environment,
grant tenant consent, or add a preset to every client's interface.

> **Before connecting:** obtain your organization's approval to share Dataverse
> data with the selected AI provider. Start with a development environment and a
> user with only the required Dataverse privileges. MCP tools can modify data;
> disable write tools where the client supports it and keep approval prompts on.
> Never put a password, token, or client secret in a chat, URL, screenshot,
> repository, or support ticket.

## Choose the connection path

| Client surface | Connection | Identity |
| --- | --- | --- |
| ChatGPT web custom MCP server | Hosted HTTPS connection to your environment's `/api/mcp` | Customer-owned Entra OAuth client; see the ChatGPT section |
| Claude account custom web connector, including when used in Claude Desktop | Hosted HTTPS connection to `/api/mcp`, originating from Anthropic's cloud | Customer-owned Entra OAuth client; see the Claude section |
| Claude Desktop local MCP configuration | Local `npx` stdio proxy | Microsoft Dataverse CLI first-party app |
| Claude Code or Codex CLI on your computer | Local `npx` stdio proxy | Microsoft Dataverse CLI first-party app |

**Validation status:** the instructions below were checked against first-party
documentation on December 1, 2026. Microsoft documents the local proxy and generic
custom-app remote endpoint; OpenAI and Anthropic document their respective
connector and OAuth interfaces. The hosted **Dataverse + ChatGPT** and
**Dataverse + Claude** combinations have **not been tested end to end for this
guide**. Discovery, tenant/account-type compatibility, scopes, and token refresh
must pass the verification steps before treating either combination as working.
The local configurations are documentation-backed, not live-tested here either.
Sovereign-cloud and cross-tenant configurations are outside this guide.

Jump to [environment prerequisites](#1-collect-the-environment-and-tenant-details),
[remote Entra app setup](#2-register-an-entra-app-for-a-hosted-remote-connector),
[ChatGPT](#3a-chatgpt-web-custom-mcp-server),
[Claude](#3b-claude-custom-web-connector),
[local clients](#4-local-proxy-claude-desktop-claude-code-and-codex-cli),
[verification](#5-verify-without-changing-data), or
[troubleshooting](#6-troubleshooting).

## 1. Collect the environment and tenant details

In [Power Platform admin center](https://admin.powerplatform.microsoft.com/),
open **Manage > Environments**, select the intended environment, and copy its
**Environment URL**. Preserve its actual regional hostname; do not substitute a
maker-portal URL, environment GUID, or model-driven app URL.

Record these values privately with your administrator:

| Placeholder | Meaning and source |
| --- | --- |
| `<ENVIRONMENT_URL>` | Environment origin, for example `https://contoso.crm.dynamics.com`, with no trailing slash |
| `<MCP_URL>` | `<ENVIRONMENT_URL>/api/mcp`, for example `https://contoso.crm.dynamics.com/api/mcp` |
| `<TENANT_ID>` | Directory GUID for the environment's customer tenant, not the environment ID |
| `<CLIENT_ID>` | **Application (client) ID** of the customer-owned app you register below, not its Object ID |
| `<CLIENT_SECRET_VALUE>` | Secret **Value**, only for a confidential OAuth client; not the secret's ID |
| `<CHATGPT_REDIRECT_URI>` | Exact redirect URI displayed by ChatGPT for this connection |

Find the tenant GUID in [Entra admin center](https://entra.microsoft.com/) under
**Entra ID > Overview > Properties > Tenant ID**. If you have multiple directories,
switch to the environment's directory first. See
[Find your tenant ID](https://learn.microsoft.com/en-us/entra/fundamentals/how-to-find-tenant).
A "personal app ID" here means an application your organization owns; it does
**not** mean a personal Microsoft account or a special Dataverse user identifier.

A Power Platform administrator must enable **Settings > Product > Features >
Dataverse Model Context Protocol > Allow MCP clients to interact with Dataverse
MCP server** for this environment. Under **Advanced Settings**, enable the
specific client identity used by your chosen path. See
[Configure the Dataverse MCP server](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-platform-mcp-disable).
Consent in Entra and client allowlisting in Dataverse are separate requirements.

Use the GA `/api/mcp` endpoint. `/api/mcp_preview` and the proxy's `--preview`
option are opt-in preview paths, not fixes for authentication errors.

## 2. Register an Entra app for a hosted remote connector

Skip this section for the local proxy. For remote setup, involve an app owner
with app-registration rights, an administrator authorized to consent to the
requested permissions, and a Power Platform administrator for MCP settings.
Ordinary users do not need System Administrator in Dataverse just to connect;
their existing security roles still determine which data and tools they can use.

Use separate registrations for ChatGPT and Claude to isolate credentials,
redirects, consent, and revocation.

1. In the **customer tenant**, open **Entra ID > App registrations > New
   registration**. Name the app, for example `Dataverse MCP - Claude - Dev`.
   For a tenant-only integration, start with **Single tenant only** (also shown as
   **Accounts in this organizational directory only**).
   [Microsoft's registration guide](https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app)
   recommends single tenant for most apps. Dataverse's
   [remote endpoint guide](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-platform-mcp-other-clients#connect-using-the-remote-endpoint)
   leaves account type dependent on the client. Single-tenant compatibility with
   each hosted client's discovered authority is unverified here: if discovery
   selects `/common` and sign-in rejects a single-tenant app, stop and resolve
   that mismatch with your identity administrator. Do not silently broaden to
   multitenant or personal accounts.
2. Record **Application (client) ID** and **Directory (tenant) ID** from
   **Overview**. Confirm the latter matches `<TENANT_ID>`.
3. Configure the **Web** platform redirect under **Authentication**, using the
   client-specific value below. These hosted OAuth authorization-code flows are
   not SPA, device-code, or desktop loopback registrations. Do not enable public
   client flows or implicit grants as a workaround.
4. Under **API permissions > Add a permission > Microsoft APIs > Dynamics CRM**,
   add **mcp.tools**, as specified by Microsoft's Dataverse guide. This is
   delegated user access, not an app-only/client-credentials integration.
   Have the tenant administrator review and grant consent as required by the
   permission and tenant consent policy. Confirm the grant in **API permissions**.
   If `mcp.tools` is unavailable, stop and check the tenant/cloud and current
   Microsoft guidance rather than substituting Graph permissions or guessing.
5. For a confidential client that uses a secret, open **Certificates & secrets >
   Client secrets > New client secret**, choose an approved short lifetime, and
   copy its **Value** directly into the client's protected OAuth-secret field.
   Keep the administrative copy in your organization's approved secret store.
   [Microsoft recommends certificates or federated credentials for production,
   rather than client secrets](https://learn.microsoft.com/en-us/entra/identity-platform/how-to-add-credentials).
   The connector forms described here do not establish support for those
   alternatives; a secret-only form is not a reason to bypass your organization's
   credential policy. Obtain approval or use an approved local path instead.
6. In this environment's **Dataverse Model Context Protocol > Advanced Settings**,
   add a client entry with this app's `<CLIENT_ID>`, set **Is Enabled = Yes**, and
   **Save & Close**. Use the Application ID, not the secret, tenant ID, or
   Microsoft's Dataverse CLI app ID.

**Scopes and discovery:** `mcp.tools` is the permission name Microsoft tells you
to select in Entra, not a universal scope string to paste into every UI. Hosted
clients discover the authorization server, requested scopes, and token endpoint
from the MCP server's challenge/metadata. Do not invent a scope URI by appending
`mcp.tools` to an environment URL, or substitute `.default` or `user_impersonation`
without product documentation. Refresh access depends on `offline_access` being
advertised/requested and refresh tokens being issued. If the UI requires manual
authority, scope, or resource fields and discovery does not supply usable values,
the direct combination is **not established by this guide**; stop and confirm
those values with the product owner. Do not build your own OAuth proxy to work
around missing metadata as part of this setup.

### 3a. ChatGPT web custom MCP server

Use [OpenAI's current connection instructions](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
and [OAuth contract](https://developers.openai.com/plugins/build/auth).
Full MCP support is documented for Business and Enterprise/Edu on the web;
Business creation requires an admin/owner, while Enterprise/Edu can delegate
creation through RBAC (**Create plugins with MCPs**). OpenAI documents a more
limited read/fetch experience for Pro. Do not assume plan or workspace permissions
from a visible catalog entry.

1. Open **Plugins > + > Add custom MCP server**. Name it for the environment,
   for example `Dataverse - Contoso Dev`.
2. Under **Connection**, use the public HTTPS `<MCP_URL>`. Do not enter `npx`,
   stdio JSON, or a local filesystem path. The current workflow does not require
   enabling Developer Mode first. Older workspaces may expose **Settings >
   Apps > Create** and **Scan Tools** instead.
3. Choose OAuth authentication. Use a predefined/customer-owned OAuth client
   **only if your connection UI exposes that option**: supply `<CLIENT_ID>` and,
   for the confidential registration, `<CLIENT_SECRET_VALUE>` in its protected
   secret field. OpenAI documents predefined clients but does not give a single
   stable set of field labels for all these UI versions. If the UI only offers
   automatic registration and cannot accept your registered client, stop: this
   custom-Entra-app path is not verified for that UI. Do not select **No auth**.
4. Obtain the exact redirect URI from this MCP connection's management page and
   add it as a **Web** redirect in Entra **before completing sign-in**:
   - It can be `https://chatgpt.com/connector/oauth/{callback_id}`. Copy the
     actual value; `{callback_id}` is not a tenant ID or a literal to register.
   - `https://chatgpt.com/connector_platform_oauth_redirect` applies when the
     issuer-identification requirements in OpenAI's OAuth guide are met, and to
     retained older connections. Do not assume it applies to a new connection.
   If no exact callback is available before authorization, pause setup rather
   than register a guessed URI or wildcard.
5. Review the risk warning, select **I understand and want to continue**, and
   use **Create as a plugin** (or **Scan Tools/Create** in the legacy UI).
   Complete Microsoft sign-in as a user in the environment's tenant. Review the
   app name, tenant, and requested permissions before consenting.
6. Review discovered tools, install/select the resulting plugin with `@` in a
   new conversation, and run the read-only verification below. Workspace
   publication is a separate admin decision; it is not required to claim that a
   private connection was tested.

OpenAI's OAuth flow requires compatible protected-resource and authorization
server discovery, authorization code with S256 PKCE, and correct issuer/resource
handling. Registering an Entra app alone does not prove that the Dataverse
endpoint's metadata meets that contract. CIMD/DCR identities are not interchangeable
with your Entra application GUID. Do not assume automatic registration works
with your tenant just because the client offers it.

### 3b. Claude custom web connector

Follow [Anthropic's custom connector setup](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)
and [authentication requirements](https://claude.com/docs/connectors/building/authentication).
Anthropic currently lists custom connectors across individual and organization
plans (Free has a one-connector limit). Organization creation is restricted:
Team requires an Owner/Primary Owner; Enterprise also permits a custom role with
**Manage access to Libraries**. Members connect individually after an owner adds
the connector. Availability and controls can change; check the linked guidance.

1. For an individual account, open **Customize > Connectors > + Add > Add custom
   connector**. For an organization, an authorized owner opens **Organization
   settings > Connectors > Add > Custom > Web**.
2. Enter a recognizable name and `<MCP_URL>`, including `/api/mcp`, then
   **Continue**. Review the detected authentication settings.
3. Under **Authentication**, select **Sign in now**. Under **OAuth client**,
   select **Use your own OAuth client**, then enter `<CLIENT_ID>` and the
   confidential app's `<CLIENT_SECRET_VALUE>`. For this path, use the customer
   registration rather than **Use Claude's published identity** or **Register
   automatically**.
4. In that app registration, add this exact **Web** redirect URI:
   `https://claude.ai/api/mcp/auth_callback`. It applies to the Claude
   account-brokered remote connector, including its use in Claude Desktop.
   It is **not** Claude Code's direct-HTTP loopback callback.
5. Do not add a static `Authorization` header or choose **No sign in** for this
   delegated setup. Select **Add**, then **Connect** if prompted. Sign in with
   the intended customer-tenant user and review consent.
6. Enable the connector for the conversation and perform read-only verification.
   Team/Enterprise members find the owner's connector in **Customize >
   Connectors** and select **Connect** with their own identity.

Anthropic uses S256 PKCE and discovery-provided scopes; its cloud must reach
both the MCP endpoint and authorization metadata/token endpoints. This applies
even when you add a remote connector from Claude Desktop: it does not use your
laptop's VPN route. If **Use your own OAuth client** is unavailable, or discovery
cannot complete, do not assume an older **Advanced settings** form exists.
Confirm the supported UI with Anthropic or use the local proxy below.

## 4. Local proxy: Claude Desktop, Claude Code, and Codex CLI

This is the [Microsoft-documented local proxy path](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-platform-mcp-other-clients#connect-using-the-local-proxy).
It requires Node.js 18+ and `npx` on the **client process's PATH**. A hosted
ChatGPT web or Claude web connector cannot execute this command on your computer;
no tunnel or hosting setup is part of this guide.

The local proxy uses the Microsoft **Dataverse CLI** first-party application
`0c412cc3-0dd6-449b-987f-05b053db9457`, not your remote connector's app.
A tenant administrator must review and grant consent once per tenant using:

```text
https://login.microsoftonline.com/<TENANT_ID>/adminconsent?client_id=0c412cc3-0dd6-449b-987f-05b053db9457
```

In each target environment's MCP **Advanced Settings**, enable **Dataverse CLI**
with that same Application ID; add the entry if missing. You do not create an
app, redirect URI, or customer client secret for this local path. Sign in with
the intended tenant user when the proxy prompts.

### Claude Desktop local stdio

Open **Settings > Developer > Edit Config** and merge this entry into
`claude_desktop_config.json` without replacing other servers:

```json
{
  "mcpServers": {
    "dataverse-contoso-dev": {
      "command": "npx",
      "args": [
        "-y",
        "@microsoft/dataverse",
        "mcp",
        "https://contoso.crm.dynamics.com"
      ]
    }
  }
}
```

Replace the example origin with `<ENVIRONMENT_URL>` (not `<MCP_URL>`).
Exit and reopen Claude Desktop, complete sign-in, and inspect **Search and tools**.
This local config is separate from the account's custom web connectors.

### Claude Code local stdio

Run in a terminal, replacing the example origin:

```bash
claude mcp add --transport stdio dataverse-contoso-dev -- npx -y @microsoft/dataverse mcp https://contoso.crm.dynamics.com
```

Restart Claude Code, complete sign-in, and inspect `/mcp`. See
[Claude Code MCP configuration](https://code.claude.com/docs/en/mcp) for
client-specific process-launch troubleshooting if `npx` cannot start.

### Codex CLI local stdio

Merge the following into your local `~/.codex/config.toml` (on Windows,
`%USERPROFILE%\.codex\config.toml`), replacing the environment origin:

```toml
[mcp_servers.dataverse_contoso_dev]
command = "npx"
args = ["-y", "@microsoft/dataverse", "mcp", "https://contoso.crm.dynamics.com"]
```

Restart the local Codex client, complete proxy sign-in, and inspect `/mcp`.
Use [OpenAI's MCP configuration reference](https://developers.openai.com/codex/mcp)
for current CLI/IDE/desktop surfaces and launcher options. This is a local-host
configuration, not a promise that a Codex cloud task can run the proxy or reach
your organization. Direct remote OAuth for Codex and Claude Code is not covered;
do not reuse the hosted clients' redirects for it.

## 5. Verify without changing data

1. Confirm the client reports the server connected and lists tools. Discovery
   alone is not proof of authorized Dataverse access.
2. Select only this environment's server and ask:
   **"Using the Dataverse MCP server, describe the account table schema only.
   Do not read records or create, update, or delete anything."**
   Review the proposed tool and arguments before approving it.
3. Confirm an actual successful metadata tool result, not a model-generated
   explanation. Check the configured environment origin and the signed-in
   account/tenant in the connection or sign-in UI. Do not paste tokens into a
   decoder or chat to check identity.
4. If testing hosted OAuth, reconnect after the initial access token expires
   to check refresh or reauthorization behavior. Record the client version/date,
   endpoint, transport, permission name, callback used, and sanitized outcome
   privately. Mark refresh **unverified** until it has actually been observed.

Do not seed sample data or enable write tools just to prove the connection.
Keep sensitive schema/results out of public issues.

## 6. Troubleshooting

| Symptom | Check and safe next step |
| --- | --- |
| Server appears in a registry but not in an add-server preset list | Registry discovery and client-specific quick-add UI are separate. Use the custom URL or stdio path your client supports; publication does not grant consent. |
| Custom connector creation or OAuth-client fields are missing | Check plan, workspace role, admin policy, and current vendor instructions. Do not invent fields or use anonymous authentication. |
| `AADSTS65001`, consent required, or admin approval requested | Have an authorized tenant administrator review the correct app and Dynamics CRM permission. Local proxy consent and customer-app consent are distinct. |
| Client denied or tools fail with 403 | Verify MCP enablement and the **actual OAuth Application ID** in this environment's allowed clients. Also check the user's Dataverse roles and environment access; consent does not grant a role. |
| `AADSTS50011` / redirect mismatch | Compare the exact callback in the failed sign-in with the app's Web redirects, including path and casing. ChatGPT's callback can be connection-specific; Claude's hosted callback is different from Claude Code's. |
| `invalid_client` or secret expired | Check Application ID vs Object ID, secret **Value** vs secret ID, and expiration. Rotate through the protected connector UI, never through chat. |
| Wrong directory/account, app not found, or single-tenant `/common` error | Compare tenant IDs, selected browser account, and discovered authority with the registration. Resolve authority/account-type compatibility; do not widen account types to make the error disappear. |
| Invalid scope, audience/resource error, or discovery/DCR failure | Check the endpoint, `mcp.tools` grant, and current vendor requirements. Do not guess scope URIs or replace delegated OAuth with a service principal. Escalate metadata incompatibility with sanitized errors. |
| Works locally but hosted connection times out | Hosted traffic comes from the provider's cloud, not your browser/VPN. Ask your network/security admin to review Dataverse network restrictions and the provider's published egress requirements; do not disable controls. |
| Works initially, later needs sign-in | Verify discovery advertises `offline_access` and the flow issues refresh tokens. Check secret expiry and tenant session/Conditional Access policies. Reconnect if required; do not weaken those policies. |
| `npx` missing, process fails, or no local tools | Check Node version and the desktop/CLI process's PATH; restart after installation. Keep the environment origin as the positional argument after `mcp`, not an invented environment variable or `/api/mcp` argument. Inspect sanitized client logs. |

## 7. Disconnect, rotate, and revoke

Disconnect/remove the connection in the client's connector/plugin settings.
Claude organization owners can remove it in **Organization settings >
Connectors**; personal users use **Customize > Connectors**. For local clients,
remove only the named MCP entry and restart the client. Removing a local config
does not itself revoke cached sign-in or tenant consent.

For a customer-owned app, ask its administrator to revoke relevant grants or
disable the enterprise app when access must be withdrawn, and disable that
Application ID in this environment's MCP allowed-client list. Remove expired or
unused secrets after confirming no connection still needs them. To rotate a
secret, create an approved replacement, update the protected connector field
(remove/re-add the connector if required), reconnect and verify, then delete the
old credential. Do not delete shared registrations or revoke the Dataverse CLI
tenant-wide grant without checking other users and environments.

Disabling the entire Dataverse MCP server affects other clients too; prefer
removing the specific client entry when that is the intended scope. Disconnecting
does not remove data already returned to a conversation; apply your AI provider's
retention and deletion controls separately.
