<!-- mcp-name: com.microsoft/dataverse -->

# Microsoft Dataverse MCP Server

Connect AI agents to Microsoft Dataverse to query, create, and manage
tables, records, and solutions. The local stdio MCP server is distributed
through the `@microsoft/dataverse` npm package.

## Connect from a web client

Start with the [Microsoft Learn overview](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-platform-mcp-other-clients), then choose the setup guide for your web client.

| Surface | Connection type | Who provides the Microsoft Entra app? | Microsoft Learn setup |
| --- | --- | --- | --- |
| ChatGPT Web | Remote Dataverse MCP endpoint | Your organization | [ChatGPT setup](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-platform-mcp-chatgpt-web) |
| Claude Web | Remote Dataverse MCP endpoint | Your organization | [Claude setup](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-platform-mcp-claude-web) |
| Cursor Web | Remote Dataverse MCP endpoint | Your organization | [Cursor setup](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-platform-mcp-cursor-web) |
| Grok Web | Remote Dataverse MCP endpoint | Your organization | [Grok setup](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-platform-mcp-grok-web) |
| Lovable Web | Built-in Dataverse connector: shared App + chat or per-user access in a published app (not a custom MCP server) | Lovable for App + chat; your organization for the App user connector | [Lovable setup](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-platform-mcp-lovable-web) |

## Connect using the local proxy

Before setup, review the [Microsoft Learn instructions for connecting with
the local proxy](https://learn.microsoft.com/power-apps/maker/data-platform/data-platform-mcp-other-clients#connect-using-the-local-proxy)
for prerequisites, authentication, and client configuration.

To start the proxy, replace the example URL with your Dataverse environment
URL and run:

```bash
npx -y @microsoft/dataverse mcp https://yourorg.crm.dynamics.com
```

Sign in when prompted. Once connected, try asking your agent: "List the
tables in my Dataverse environment."

- [Dataverse MCP overview and tools](https://learn.microsoft.com/power-apps/maker/data-platform/data-platform-mcp)
- [Official MCP Registry listing](https://registry.modelcontextprotocol.io/?q=com.microsoft%2Fdataverse)
- [Dataverse skills plugin](../README.md)
