# MCP availability check

Detail for `dv-overview`.

If the user's request involves MCP — explicitly or implicitly — search your callable tools for any tool whose name or description contains `dataverse` (same search as Hard Rule 0).

**If MCP NOT available and user explicitly asked for MCP** ("use MCP to query"):
1. **Do NOT silently fall back** to the Python SDK or Web API
2. Tell the user: "Dataverse MCP tools aren't configured in this session yet."
3. Load `dv-connect` to set up the MCP server
4. After MCP is configured, **stop** — the session must restart for MCP tools to appear. Do not proceed with SDK.

**If MCP NOT available and user asked a data question** ("how many accounts?"):
1. Use the CLI (if profile exists) or SDK to answer. Do not block the user.
2. After answering, offer: "MCP would handle this conversationally — want me to set it up?"

The distinction matters: explicit MCP request → block and set up MCP; implicit question → answer with SDK, offer MCP setup.

**If MCP tools ARE available**, prefer MCP for simple reads/queries/small CRUD. Use the SDK only when a script is needed.

## Common MCP Errors and Recovery

| Failure | Root Cause | Recovery |
|---|---|---|
| `POST /api/mcp` returns **403 Forbidden** | Client app (`0c412cc3-0dd6-449b-987f-05b053db9457` for the CLI stdio proxy) is not allowlisted (`ApplicationIdNotPresentInList`), **MCP Server** is disabled in PPAC, or environment is in **Admin Only** mode (`0x8004a113`) | Stop retrying `/api/mcp`. Run `dataverse mcp allow 0c412cc3-0dd6-449b-987f-05b053db9457` and verify **MCP Server** is On in PPAC (see `dv-connect`). If you lack admin rights, fall back to the Dataverse CLI (`dataverse data ...`) or Python SDK and tell the user what admin setting is needed. |
| `invoke_api` returns `Custom API '...' not found` | `invoke_api` queries only the `customapi` table (public global Custom APIs). Built-in SDK messages (`RetrieveEntity`, `WhoAmI`, `PublishXml`) are not Custom APIs. | Discover callable Custom APIs via `describe('api/')` (or `search(...)` -> `api/{apiUniqueName}`). For built-in Dataverse Web API/SDK messages, use the Python SDK (`dv-metadata`/`dv-query`/`dv-data`) or `dataverse api request --target dataverse --path "api/data/v9.2/..."`. |
| `invoke_api` returns `apiUniqueName is required` or `Parameter '...' not found` / `Property '...@odata.bind' is not a valid attribute` | Wrong top-level parameter names or Web API `@odata.bind` syntax passed inside `apiInputs`. | Call `describe('api/{apiUniqueName}')` first. Pass exact top-level keys `{"apiUniqueName": "<name>", "apiInputs": {...}}` with entity objects shaped as `{"logicalEntityName": "account", ...}` (no `@odata.bind` keys). |
| `search_data` returns `Skill not found`, `Search scope not found`, `scope parameter cannot be null or empty`, `Tool not found (-32601)`, or `NL2SQ HTTP 400` | `search_data` is for keyword search only (requires Dataverse Search enabled) and rejects invented table/skill names in `scope`. | Obtain valid scopes from `describe('scopes/')` (or omit `scope` when unscoped). For structured table/column filtering, or when `search_data` fails/is disabled, switch to MCP `read_query`, `dataverse data query`, or SDK `client.records.list()`. |
