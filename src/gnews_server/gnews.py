"""GNews MCP server.

Exposes the two GNews API v4 endpoints as MCP tools, using the SDK's
high-level interface (``MCPServer``, called ``FastMCP`` before mcp 2.0):

* ``search_news``       -> GET https://gnews.io/api/v4/search
* ``get_top_headlines`` -> GET https://gnews.io/api/v4/top-headlines

The API key is read from the ``GNEWS_API_KEY`` environment variable.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Annotated, Any, Literal, NotRequired, TypedDict

import httpx
from pydantic import Field

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

# stdio transport: stdout carries the protocol, so logs must go to stderr.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("gnews_server")

GNEWS_BASE_URL = "https://gnews.io/api/v4"
REQUEST_TIMEOUT = 30.0
MAX_ATTEMPTS = 4  # 1 try + up to 3 retries on rate limiting / temporary outage
RETRY_STATUSES = {429, 503}

mcp = MCPServer(
    name="gnews",
    instructions=(
        "Tools for the GNews news API. Use search_news to find articles matching keywords, "
        "and get_top_headlines for the current top stories (optionally by category, "
        "language or country). Dates are ISO 8601 in UTC, e.g. 2025-07-18T21:32:58Z."
    ),
)


# --------------------------------------------------------------------------- #
# Response types (give the tools a structured output schema)
# --------------------------------------------------------------------------- #
class ArticleSource(TypedDict):
    id: str
    name: str
    url: str
    country: NotRequired[str]


class Article(TypedDict):
    id: NotRequired[str]
    title: str
    description: str | None
    content: str | None
    url: str
    image: str | None
    publishedAt: str
    lang: NotRequired[str]
    source: ArticleSource


class NewsResult(TypedDict):
    totalArticles: int
    """Total number of matching articles (not only those returned)."""
    articles: list[Article]
    information: NotRequired[dict[str, Any]]
    """Free-plan notices from GNews, if any."""
    articlesRemovedFromResponse: NotRequired[dict[str, Any]]
    """Free-plan notice about articles removed from the response, if any."""


# --------------------------------------------------------------------------- #
# Shared parameter types
# --------------------------------------------------------------------------- #
LangCode = Annotated[
    str | None,
    Field(
        pattern=r"^[a-z]{2}$",
        description=(
            "2-letter language code, e.g. en, fr, de, el, es, it, pt, ru, zh, ja, ar. "
            "Omit for any language."
        ),
    ),
]
CountryCode = Annotated[
    str | None,
    Field(
        pattern=r"^[a-z]{2}$",
        description=(
            "2-letter code of the country where the source is based, e.g. us, gb, gr, de, "
            "fr, in, au. Omit for any country."
        ),
    ),
]
MaxArticles = Annotated[
    int,
    Field(ge=1, le=100, description="Number of articles to return (1-100; the Free plan caps this at 10)."),
]
Nullable = Annotated[
    list[Literal["description", "content", "image"]] | None,
    Field(
        description=(
            "Fields allowed to be null. By default, articles missing a description, "
            "content or image are excluded."
        ),
    ),
]
DateFrom = Annotated[
    str | None,
    Field(description="Only articles published at or after this ISO 8601 date-time, e.g. 2025-07-18T00:00:00Z."),
]
DateTo = Annotated[
    str | None,
    Field(description="Only articles published at or before this ISO 8601 date-time, e.g. 2025-07-18T23:59:59Z."),
]
Page = Annotated[
    int,
    Field(ge=1, description="Page of results, starting at 1. Pagination stops after 1,000 articles."),
]
TruncateContent = Annotated[
    bool,
    Field(description="Cut article content to 250 characters (always applied on the Free plan)."),
]
QUERY_DESCRIPTION = (
    "Keywords, max 200 characters. Supports exact phrases in double quotes, AND, OR, NOT "
    'and parentheses (OR binds tighter than AND), e.g. "(Apple OR Microsoft) AND NOT iPhone". '
    "Quote words containing characters other than letters or digits."
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True, idempotentHint=True)


# --------------------------------------------------------------------------- #
# HTTP helper
# --------------------------------------------------------------------------- #
_STATUS_HINTS = {
    400: "Bad request (missing/malformed API key or invalid query).",
    401: "The API key does not match any GNews account.",
    403: "Forbidden: daily request quota used up (resets 00:00 UTC) or account email not verified.",
    404: "Endpoint not found.",
    429: "Too many requests per second; slow down and retry.",
    500: "GNews server error; retry later.",
    503: "GNews is temporarily unavailable; retry later.",
}


def _get_api_key() -> str:
    api_key = os.environ.get("GNEWS_API_KEY", "").strip()
    if not api_key:
        raise ToolError("GNEWS_API_KEY is not set. Get an API key at https://gnews.io and set it in the server's environment.")
    return api_key


def _clean(params: dict[str, Any]) -> dict[str, str | int]:
    """Drop unset values and join list values with commas, as GNews expects."""
    out: dict[str, str | int] = {}
    for key, value in params.items():
        if value is None or value == [] or value is False:
            continue
        out[key] = ",".join(value) if isinstance(value, list) else value
    return out


async def _gnews_get(endpoint: str, params: dict[str, Any]) -> NewsResult:
    query = _clean(params)
    # The key goes in a header so it never appears in URLs or logs.
    headers = {"X-Api-Key": _get_api_key()}
    logger.info("GET /%s %s", endpoint, query)

    try:
        async with httpx.AsyncClient(base_url=GNEWS_BASE_URL, timeout=REQUEST_TIMEOUT) as client:
            for attempt in range(MAX_ATTEMPTS):
                response = await client.get(f"/{endpoint}", params=query, headers=headers)
                if response.status_code not in RETRY_STATUSES or attempt == MAX_ATTEMPTS - 1:
                    break
                # Free plan allows 1 request/second; back off 1s, 2s, 4s ...
                delay = 2**attempt
                logger.info("GNews returned %s; retrying in %ss", response.status_code, delay)
                await asyncio.sleep(delay)
    except httpx.HTTPError as exc:
        raise ToolError(f"Could not reach the GNews API: {exc}") from exc

    if response.status_code != 200:
        detail: Any
        try:
            detail = response.json().get("errors", response.text)
        except ValueError:
            detail = response.text
        hint = _STATUS_HINTS.get(response.status_code, "Unexpected error.")
        logger.warning("GNews returned %s: %s", response.status_code, detail)
        raise ToolError(f"GNews API error {response.status_code}: {hint} Details: {detail}")

    data = response.json()
    data.setdefault("totalArticles", 0)
    data.setdefault("articles", [])
    return data


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #
@mcp.tool(title="Search news", annotations=READ_ONLY)
async def search_news(
    q: Annotated[str, Field(min_length=1, max_length=200, description=QUERY_DESCRIPTION)],
    lang: LangCode = None,
    country: CountryCode = None,
    max: MaxArticles = 10,
    search_in: Annotated[
        list[Literal["title", "description", "content"]] | None,
        Field(description="Article fields to search in. Defaults to title and description."),
    ] = None,
    nullable: Nullable = None,
    from_date: DateFrom = None,
    to_date: DateTo = None,
    sortby: Annotated[
        Literal["publishedAt", "relevance"],
        Field(description="publishedAt = newest first; relevance = best matches first."),
    ] = "publishedAt",
    page: Page = 1,
    truncate_content: TruncateContent = False,
) -> NewsResult:
    """Search news articles by keywords, with optional language, country, date range and sorting."""
    return await _gnews_get(
        "search",
        {
            "q": q,
            "lang": lang,
            "country": country,
            "max": max,
            "in": search_in,
            "nullable": nullable,
            "from": from_date,
            "to": to_date,
            "sortby": sortby,
            "page": page,
            "truncate": "content" if truncate_content else None,
        },
    )


@mcp.tool(title="Top headlines", annotations=READ_ONLY)
async def get_top_headlines(
    category: Annotated[
        Literal["general", "world", "nation", "business", "technology", "entertainment", "sports", "science", "health"],
        Field(description="Headline category."),
    ] = "general",
    lang: LangCode = None,
    country: CountryCode = None,
    max: MaxArticles = 10,
    nullable: Nullable = None,
    from_date: DateFrom = None,
    to_date: DateTo = None,
    q: Annotated[
        str | None,
        Field(max_length=200, description="Optional keywords the headlines must match. " + QUERY_DESCRIPTION),
    ] = None,
    page: Page = 1,
    truncate_content: TruncateContent = False,
) -> NewsResult:
    """Get the current top headlines (Google News ranking), optionally filtered by category, language, country, date or keywords."""
    return await _gnews_get(
        "top-headlines",
        {
            "category": category,
            "lang": lang,
            "country": country,
            "max": max,
            "nullable": nullable,
            "from": from_date,
            "to": to_date,
            "q": q,
            "page": page,
            "truncate": "content" if truncate_content else None,
        },
    )



