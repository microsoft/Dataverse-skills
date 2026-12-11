# Local Choice Labels & Adding Components to Solutions

## Local Choice (`IntEnum`) Display Labels

When you pass a plain Python `IntEnum` to `client.tables.create(...)` or `client.tables.add_columns(...)`, the SDK uses the enum member names verbatim as option display labels (for example, `IN_REVIEW = 100000001` produces `"IN_REVIEW"` rather than `"In Review"`).

### Set exact labels at creation time (`__labels__`, preferred)

In `PowerPlatform-Dataverse-Client >= 1.2.0`, attach a `__labels__` mapping (`{lcid: {member_name: display_label}}`) to the `IntEnum` class so Dataverse creates the exact mixed-case or multi-word labels in one call:

```python
import os, sys
from enum import IntEnum
sys.path.insert(0, os.path.join(os.getcwd(), "scripts"))
from auth import get_client

client = get_client("dv-metadata")

class BudgetStatus(IntEnum):
    DRAFT = 100000000
    IN_REVIEW = 100000001
    APPROVED = 100000002

    __labels__ = {
        1033: {
            "DRAFT": "Draft",
            "IN_REVIEW": "In Review",
            "APPROVED": "Approved",
        }
    }

client.tables.add_columns("new_ProjectBudget", {"new_Status": BudgetStatus})
```

### Relabeling an existing choice column (`UpdateOptionValue`)

Use the unbound `UpdateOptionValue` action only when relabeling options on an **already-existing** choice column:

```bash
dataverse api request --target dataverse --method POST \
  --path "/api/data/v9.2/UpdateOptionValue" \
  --body '{"EntityLogicalName":"new_projectbudget","AttributeLogicalName":"new_status","Value":100000001,"Label":{"@odata.type":"Microsoft.Dynamics.CRM.Label","LocalizedLabels":[{"@odata.type":"Microsoft.Dynamics.CRM.LocalizedLabel","Label":"In Review","LanguageCode":1033}]},"MergeLabels":true}' \
  --environment <DATAVERSE_URL> \
  --context "app=dataverse-skills/<ver>;skill=dv-metadata;agent=<agent>"
```

After relabeling with `UpdateOptionValue`, publish (`PublishXml`), then verify via `client.tables.get_column("new_projectbudget", "new_status", typed=True)` so the final option labels match the requested wording.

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
