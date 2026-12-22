# gnews-server

An MCP server for the [GNews API](https://gnews.io). It is built with the MCP Python SDK's high-level server interface. In `mcp` 2.x that interface is called `MCPServer`; before 2.0 it was called `FastMCP`.

## Tools

| Tool | GNews endpoint | Purpose |
|---|---|---|
| `search_news` | `GET /api/v4/search` | Search articles by keywords (`q` is required). You can filter by `lang`, `country`, `search_in`, `from_date`/`to_date` and `nullable`, sort with `sortby`, and page with `page`. |
| `get_top_headlines` | `GET /api/v4/top-headlines` | Get the current top headlines by `category`. You can also filter by `lang`, `country`, `q` and dates, and page with `page`. |

Both tools return `{ totalArticles, articles[] }`, with a structured output schema. Errors from GNews, such as a bad key (401), a used-up quota (403) or a rate limit (429), are returned as MCP tool errors.

## Setup

1. Get an API key at https://gnews.io.
2. Install the dependencies: `uv sync`
3. Run the server over stdio:

   ```powershell
   $env:GNEWS_API_KEY = "your-key"
   uv run gnews-server
   ```

To test it interactively, use the MCP Inspector:

```powershell
npx @modelcontextprotocol/inspector uv --directory . run gnews-server
```

## Claude Desktop / Claude Code config

```json
{
  "mcpServers": {
    "gnews": {
      "command": "uv",
      "args": ["--directory", "C:\\Users\\ChristinaMalliou\\Documents\\mcp-server\\gnews-server", "run", "python", "-m", "gnews_server"],
      "env": { "GNEWS_API_KEY": "your-key" }
    }
  }
}
```

If you use Claude Code, you can add the server with this command instead:

```powershell
claude mcp add gnews --scope user -e GNEWS_API_KEY=your-key -- uv --directory C:\Users\ChristinaMalliou\Documents\mcp-server\gnews-server run python -m gnews_server
```

> On Windows, the `gnews-server.exe` launcher may be blocked with "Access is denied". `python -m gnews_server` avoids it.
