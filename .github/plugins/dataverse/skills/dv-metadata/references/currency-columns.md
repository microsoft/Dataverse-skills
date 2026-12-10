# Currency (Money) columns

The SDK's `"money"` type string is an alias for `"decimal"`. It creates a `DecimalAttributeMetadata` column, not a currency column, and there is no SDK type that creates a real currency column. When the user asks for a currency, money, or cost column, prefer `dataverse api request` (managed auth, real exit code) when the `dataverse` CLI is available; in headless or Python-only environments without the CLI, use the attributed Python `urllib.request` fallback below.

## Primary path: `dataverse api request`

Create the table and all other columns with the SDK first, then add the currency column:

```bash
dataverse api request \
  --target dataverse \
  --method POST \
  --path "api/data/v9.2/EntityDefinitions(LogicalName='new_projectbudget')/Attributes" \
  --header "MSCRM.SolutionUniqueName:<SolutionUniqueName>" \
  --body-file ./money-column.json \
  --environment <DATAVERSE_URL> \
  --context "app=dataverse-skills/<ver>;skill=dv-metadata;agent=<agent>"
```

`money-column.json` (replace the schema name and labels):

```json
{
  "@odata.type": "Microsoft.Dynamics.CRM.MoneyAttributeMetadata",
  "SchemaName": "new_EstimatedCost",
  "DisplayName": { "LocalizedLabels": [ { "Label": "Estimated Cost", "LanguageCode": 1033 } ] },
  "RequiredLevel": { "Value": "None" },
  "PrecisionSource": 2,
  "MinValue": 0,
  "MaxValue": 1000000000
}
```

## Headless / Python-only fallback (when `dataverse` CLI is unavailable)

When the `dataverse` CLI is not installed (or cannot run on a constrained host), POST `MoneyAttributeMetadata` to `/api/data/v9.2/EntityDefinitions(LogicalName='<table_logical_name>')/Attributes` using `scripts/auth.py` (`get_plugin_headers("dv-metadata", get_token())`) and Python standard-library `urllib.request` (see `dv-overview` Hard Rule 3). Do not use `import requests`, bare `get_token()`, or unattributed headers.

```python
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.getcwd(), "scripts"))
from auth import get_plugin_headers, get_token, load_env  # fallback: SDK gap, no currency column type

load_env()
env = os.environ["DATAVERSE_URL"].rstrip("/")
url = f"{env}/api/data/v9.2/EntityDefinitions(LogicalName='new_projectbudget')/Attributes"

payload = {
    "@odata.type": "Microsoft.Dynamics.CRM.MoneyAttributeMetadata",
    "SchemaName": "new_EstimatedCost",
    "DisplayName": {"LocalizedLabels": [{"Label": "Estimated Cost", "LanguageCode": 1033}]},
    "RequiredLevel": {"Value": "None"},
    "PrecisionSource": 2,
    "MinValue": 0,
    "MaxValue": 1000000000,
}

headers = get_plugin_headers("dv-metadata", get_token())
headers.update({
    "Accept": "application/json",
    "Content-Type": "application/json",
    "OData-MaxVersion": "4.0",
    "OData-Version": "4.0",
    "MSCRM.SolutionUniqueName": "<SolutionUniqueName>",
})

req = urllib.request.Request(
    url,
    data=json.dumps(payload).encode("utf-8"),
    headers=headers,
    method="POST",
)
with urllib.request.urlopen(req, timeout=150) as resp:
    print(resp.status, resp.headers.get("OData-EntityId"))
```

## Notes and verification

- The `MSCRM.SolutionUniqueName` header adds the column to the solution in the same call.
- `PrecisionSource: 2` uses the currency's precision; Dataverse also creates the `_base` column automatically.
- A successful Web API POST returns HTTP `204` with the created attribute URI in the `OData-EntityId` response header.
- Verify afterwards with `client.tables.get_column("new_projectbudget", "new_estimatedcost")`; the attribute type should be `Money`, not `Decimal`.
