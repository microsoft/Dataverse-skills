# Metadata troubleshooting

Detail for `dv-metadata`.

## Common Web API Error Codes

| Error Code | Meaning | Recovery |
|---|---|---|
| `0x80040216` | Transient metadata cache error. Column or table metadata not yet propagated. | Wait 3-5 seconds and retry. Usually succeeds on second attempt. |
| `0x80048d19` | Invalid property in payload. A field name doesn't match any column on the table. | Check logical column names — use `EntityDefinitions(LogicalName='...')/Attributes` to verify. |
| `0x80040237` | Schema name already exists. | Verify the column/table exists before creating a new one — it may have been created by a previous timed-out call. |
| `0x8004431a` | Publisher prefix mismatch. | Ensure all schema names use the solution's publisher prefix. |
| `0x80060891` | Metadata cache not ready after table creation. | Call `GET EntityDefinitions(LogicalName='...')` first to force cache refresh, then retry. |

Always translate error codes to plain English before presenting them to the user.

## EntityDefinitions and `$metadata` Limitations

| Pitfall | Status / Error | Fix |
|---|---|---|
| `startswith()` or `contains()` in `$filter` on `EntityDefinitions` | **HTTP 501** (`function isn't supported for Metadata Entities`) | Query a single table by `EntityDefinitions(LogicalName='...')`, or fetch `EntityDefinitions?$select=LogicalName,EntitySetName` and filter client-side. |
| `$top`, `$orderby`, or `$count` on `EntityDefinitions` | **HTTP 400** (`The query parameter is not supported`) | Omit `$top`, `$orderby`, and `$count` on metadata endpoints; filter/sort client-side. |
| `$select=MaxLength` / `Format` / `OptionSet` / `Targets` on base `EntityDefinitions(...)/Attributes` | **HTTP 400** (`Could not find a property named '...' on type 'Microsoft.Dynamics.CRM.AttributeMetadata'` or `0x80044183`) | Use `client.tables.list_columns(table, typed=True)` (SDK) or `dataverse data describe --table <logicalname> --include all --json`. For raw OData, cast to the derived type first (e.g., `/Attributes/Microsoft.Dynamics.CRM.StringAttributeMetadata?$select=LogicalName,MaxLength`). |
| `GET /api/data/v9.2/$metadata` with `Accept: application/json` | **HTTP 415** (Unsupported Media Type) or **HTTP 400** (`Accept: application/json, application/xml` when `-H` appends on CLI `<=1.0.100`) | Prefer `client.tables.list_columns(table, typed=True)`, `dataverse data describe`, or `EntityDefinitions`. If CSDL XML is genuinely needed via Python `urllib`, replace `headers["Accept"] = "application/xml"` (do not keep `application/json`). |

```text
# BROKEN — 501 Not Implemented (startswith and contains unsupported on Metadata Entities)
GET api/data/v9.2/EntityDefinitions?$filter=startswith(LogicalName,'new_')
GET api/data/v9.2/EntityDefinitions?$filter=contains(LogicalName,'budget')

# BROKEN — 400 Bad Request ($top/$orderby unsupported; MaxLength is on StringAttributeMetadata, not base AttributeMetadata)
GET api/data/v9.2/EntityDefinitions?$top=10
GET api/data/v9.2/EntityDefinitions(LogicalName='account')/Attributes?$select=LogicalName,MaxLength

# WORKING — single table by LogicalName, or list all and filter client-side
GET api/data/v9.2/EntityDefinitions(LogicalName='new_projectbudget')?$select=LogicalName,EntitySetName
GET api/data/v9.2/EntityDefinitions?$select=LogicalName,EntitySetName
GET api/data/v9.2/EntityDefinitions(LogicalName='account')/Attributes/Microsoft.Dynamics.CRM.StringAttributeMetadata?$select=LogicalName,MaxLength
```
