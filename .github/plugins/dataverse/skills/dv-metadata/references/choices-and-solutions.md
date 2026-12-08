# Local Choice Labels & Adding Components to Solutions

## Local Choice (`IntEnum`) Display Labels

When you pass a Python `IntEnum` to `client.tables.create(...)` or `client.tables.add_columns(...)`, the SDK uses the **enum member names verbatim** as the option display labels (for example, `NEEDS_REPAIR = 100000001` creates the label `"NEEDS_REPAIR"`, not `"Needs Repair"`).

If the user requires mixed-case, spaced, or punctuated option labels (e.g., `"Active"`, `"Needs Repair"`, `"Retired"`):

1. **Update labels after creation** with the unbound `UpdateOptionValue` action via `dataverse api request`:
   ```bash
   dataverse api request --target dataverse --method POST \
     --path "/api/data/v9.2/UpdateOptionValue" \
     --body '{"EntityLogicalName":"new_asset","AttributeLogicalName":"new_status","Value":100000001,"Label":{"@odata.type":"Microsoft.Dynamics.CRM.Label","LocalizedLabels":[{"@odata.type":"Microsoft.Dynamics.CRM.LocalizedLabel","Label":"Needs Repair","LanguageCode":1033}]},"MergeLabels":true}' \
     --environment <DATAVERSE_URL> \
     --context "app=dataverse-skills/<ver>;skill=dv-metadata;agent=<agent>"
   ```
2. **Or create the column with `PicklistAttributeMetadata`** containing explicit `LocalizedLabels` via `dataverse api request` (include the `MSCRM.SolutionUniqueName:<SolutionName>` header so the column is added to the solution in the same call).

Always publish (`PublishXml`) or verify via `client.tables.get_column(table, col, typed=True)` so the final option labels match the user's requested wording.

---

## Solution Ordering & `AddSolutionComponent`

- **Create the solution before tables and columns.** `client.tables.create(..., solution="<UniqueName>")` binds the new table to the solution; `client.tables.add_columns(...)` does **not** accept a `solution=` parameter. Adding or creating the parent custom table (`ComponentType: 1`) in a solution includes its custom columns in Dataverse.
- **There is no `client.api` method on `DataverseClient`.** To call `AddSolutionComponent` for an existing table or component, use `pac solution add-solution-component` or `dataverse api request`:

```bash
dataverse api request --target dataverse --method POST \
  --path "/api/data/v9.2/AddSolutionComponent" \
  --body '{"ComponentId":"<entity-metadata-id>","ComponentType":1,"SolutionUniqueName":"<SOLUTION_NAME>","AddRequiredComponents":true}' \
  --environment <DATAVERSE_URL> \
  --context "app=dataverse-skills/<ver>;skill=dv-metadata;agent=<agent>"
```

When `dataverse` CLI and `pac` are both unavailable in a headless environment, use `scripts/auth.py` `get_plugin_headers("dv-metadata", get_token())` against `/api/data/v9.2/AddSolutionComponent` (see `dv-overview` Hard Rule 3).
