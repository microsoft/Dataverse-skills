# Elastic tables: create and verify

An elastic table is a Dataverse table backed by Azure Cosmos DB. The SDK's `client.tables.create()` has no `TableType` option and **always creates a standard table**, so create the table with `dataverse api request`. Once it is verified, columns and lookups go back through the SDK.

> **A success response does not prove the table is elastic.** An environment has been reported to accept `"TableType": "Elastic"`, return success, and create a standard table. Always run the read-back in Step 2 before adding columns or reporting success.

## When to use one

| Choose elastic | Choose standard |
|---|---|
| High-volume reads and writes, automatic horizontal scaling | Strong consistency outside a single session |
| Unstructured or changing data (JSON columns) | Transactions across records or tables |
| Rows that expire automatically (time to live) | Complex joins, filters on related tables |

Check the limits below against the user's requirements **before** creating the table.

## Step 1: Create the table

Confirm the environment and solution first, as for any metadata change. The System Customizer role is enough.

Save the definition as `elastic-table.json`:

```json
{
  "@odata.type": "Microsoft.Dynamics.CRM.EntityMetadata",
  "SchemaName": "contoso_SensorData",
  "TableType": "Elastic",
  "DisplayName": {
    "@odata.type": "Microsoft.Dynamics.CRM.Label",
    "LocalizedLabels": [{ "@odata.type": "Microsoft.Dynamics.CRM.LocalizedLabel", "Label": "Sensor Data", "LanguageCode": 1033 }]
  },
  "DisplayCollectionName": {
    "@odata.type": "Microsoft.Dynamics.CRM.Label",
    "LocalizedLabels": [{ "@odata.type": "Microsoft.Dynamics.CRM.LocalizedLabel", "Label": "Sensor Data", "LanguageCode": 1033 }]
  },
  "Description": {
    "@odata.type": "Microsoft.Dynamics.CRM.Label",
    "LocalizedLabels": [{ "@odata.type": "Microsoft.Dynamics.CRM.LocalizedLabel", "Label": "IoT data emitted from devices", "LanguageCode": 1033 }]
  },
  "OwnershipType": "UserOwned",
  "IsActivity": false,
  "HasActivities": false,
  "HasNotes": false,
  "ChangeTrackingEnabled": true,
  "CanCreateCharts": { "Value": false, "CanBeChanged": true },
  "Attributes": [{
    "@odata.type": "Microsoft.Dynamics.CRM.StringAttributeMetadata",
    "SchemaName": "contoso_SensorType",
    "IsPrimaryName": true,
    "MaxLength": 100,
    "FormatName": { "Value": "Text" },
    "RequiredLevel": { "Value": "None" },
    "DisplayName": {
      "@odata.type": "Microsoft.Dynamics.CRM.Label",
      "LocalizedLabels": [{ "@odata.type": "Microsoft.Dynamics.CRM.LocalizedLabel", "Label": "Sensor Type", "LanguageCode": 1033 }]
    }
  }]
}
```

```bash
dataverse api request \
  --target dataverse \
  --method POST \
  --path /api/data/v9.2/EntityDefinitions \
  --body-file ./elastic-table.json \
  --header "MSCRM.SolutionUniqueName: <SolutionName>" \
  --include \
  --environment <DATAVERSE_URL> \
  --context "app=dataverse-skills/<ver>;skill=dv-metadata;agent=<agent>"
```

Expect `204 No Content`.

## Step 2: Verify `TableType` (mandatory)

`client.tables.get()` doesn't return the table type, so read it directly, using the table's **logical** (lowercase) name:

```bash
dataverse api request --target dataverse --method GET \
  --path "/api/data/v9.2/EntityDefinitions(LogicalName='contoso_sensordata')?%24select=LogicalName,TableType" \
  --header "Consistency: Strong" \
  --environment <DATAVERSE_URL> \
  --context "app=dataverse-skills/<ver>;skill=dv-metadata;agent=<agent>"
```

- **`"TableType": "Elastic"`**: continue to Step 3.
- **Anything else (for example `Standard`)**: stop.
  1. Don't add columns, keys, or data, and don't retry with a different API version.
  2. Tell the user that the environment returned success but created a table of a different type.
  3. Ask before deleting the table. Delete it only if this session created it.
  4. Offer the maker portal: **Tables > New table > Set advanced properties > Advanced options > Type: Elastic**. Then repeat this check on the new table.
  5. If the portal gives the same result, suggest a Microsoft support request.

## Step 3: Add columns and lookups (SDK)

JSON columns work only on elastic tables. Use `string` for small documents and `memo` for large ones:

```python
import os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "scripts"))
from auth import get_client

client = get_client("dv-metadata")

# add_columns() has no solution parameter. The Step 1 header added the table to
# the solution with all its components, so new columns are already included.
client.tables.add_columns("contoso_SensorData", {
    "contoso_Reading": "decimal",
    "contoso_EnergyConsumption": {"type": "string", "format": "Json", "max_length": 3500},
    "contoso_RawPayload": {"type": "memo", "format": "Json", "max_length": 100000},
})

# For a lookup ON an elastic table, Dataverse rejects the SDK default
# ("RemoveLink"), so cascade_delete must be set explicitly.
client.tables.create_lookup_field(
    referencing_table="contoso_sensordata",
    lookup_field_name="contoso_DeviceId",
    referenced_table="contoso_device",
    cascade_delete="NoCascade",
    solution="<SolutionName>",
)
```

For a lookup on a **standard** table that points **to** an elastic table, do the opposite: leave `cascade_delete` out. Dataverse rejects `NoCascade` in that direction. It also adds a `<lookup name>pid` column that holds the related row's `partitionid`.

## Limits

| Area | Not supported |
|---|---|
| Columns | Currency (Money), multi-select choice, image, calculated, rollup, formula, custom State/Status, Customer lookups, whole number formats other than None |
| Keys | Custom alternate keys. Don't run the alternate-key step used for standard tables |
| Relationships | Many-to-many; cascading from a parent row to elastic rows |
| Queries | Filters on related tables, column comparison, ordering on lookup columns, some aggregates |
| Table features | Business rules, business process flows, charts, duplicate detection, table sharing, access teams, queues, attachments |
| Transactions | Multi-record transactions |

## Partitioning and time to live

Dataverse adds these columns to every elastic table. Don't create them yourself.

- **`partitionid`**: groups rows into logical partitions. Agree on a strategy with the user before loading data, because the value can't be changed after a row is created: Dataverse ignores the change but still returns success. Pick a value with many distinct entries (for example, a device ID), at most 100 characters (the column's default `MaxLength`), without any of `/ < > * % & : \ ? +`. Dataverse accepts those characters on create, but some of them break access by key later. If it is left unset, it reads back as null and each row uses its own ID as the partition.
- **`ttlinseconds`**: Dataverse deletes the row this many seconds after it was last modified. Confirm the retention period with the user before setting it, because expired rows are removed automatically. A row without a value never expires, so set it on every create.

## Working with rows

> **A `PATCH` without `If-Match: *` replaces the whole row.** On elastic tables that request is an upsert: columns you don't send are cleared, including `ttlinseconds`, so the row also stops expiring. It still returns success. Use the SDK's `client.records.update()`, which sends the header.

When rows use a custom `partitionid`, the row ID alone doesn't identify a row:

| Task | How |
|---|---|
| Read | `client.records.list(table, filter="<table>id eq <id> and partitionid eq '<value>'")`. `client.records.retrieve()` returns `None` |
| Update | `client.records.update(table, id, {..., "partitionid": "<value>"})`. Without `partitionid` it fails with 404 |
| Delete one row | `dataverse api request --method DELETE` on `/api/data/v9.2/<entity set>(<id>)?partitionId=<value>`. `client.records.delete(table, id)` fails with 404 |
| Delete many rows | Repeat the single-row delete for each row. `client.records.delete(table, [ids])` filters on the ID alone, so it also deletes rows with the same ID in other partitions. Use it only when every ID is unique across the whole table |

The built-in alternate key `keyfornosqlentitywithpkpartitionid` (primary key plus `partitionid`) also identifies a row in Web API paths: `<entity set>(<table>id=<id>,partitionid='<value>')`.

Microsoft Learn: [Create elastic tables using code](https://learn.microsoft.com/power-apps/developer/data-platform/create-elastic-tables), [Elastic tables for developers](https://learn.microsoft.com/power-apps/developer/data-platform/elastic-tables), [Use elastic tables using code](https://learn.microsoft.com/power-apps/developer/data-platform/use-elastic-tables)
