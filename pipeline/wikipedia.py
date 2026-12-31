"""Free grounding source for Part 1: one Wikipedia fetch per topic, not per fact.

This is the design decision that keeps generation inside the $0.50/1,000-kept-facts
budget -- per-fact live search would cost 10-50x the entire budget; a topic-level
Wikipedia fetch is effectively free and amortized across up to 10 kept facts.

Handles the brief's hard cases:
  - ambiguous names (Mercury): detected via the REST summary's `type: disambiguation`,
    resolved into a capped list of named senses via a follow-up search.
  - fiction (Godzilla), living people, places: these just resolve like any other topic,
    since Wikipedia covers them directly.
  - topics with little written about them: a short or missing extract is a legitimate
    "generate fewer or zero facts" signal, passed through as-is, not papered over.
"""
import asyncio
import hashlib
import os
import re

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

# Wikimedia asks clients to include a contact. Set WIKIPEDIA_USER_AGENT to add yours;
# no personal address is baked into the code.
USER_AGENT = os.environ.get("WIKIPEDIA_USER_AGENT") or "FunFactsCatalogue/0.2 (educational prototype)"
REST_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/{title}"
ACTION_API = "https://en.wikipedia.org/w/api.php"
MAX_DISAMBIGUATION_SENSES = 3
EXTRACT_CHAR_CAP = 6000
MULTI_SENSE_CHAR_CAP = 3500  # several senses share one rate-limit budget  # lead summaries are mostly taxonomy and dates; the surprising facts are further down


async def _get(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    """GET that waits out Wikimedia's rate limit instead of hammering it."""
    resp = await client.get(url, **kwargs)
    if resp.status_code == 429:
        wait = resp.headers.get("retry-after", "")
        await asyncio.sleep(min(int(wait), 60) if wait.isdigit() else 10)
        resp = await client.get(url, **kwargs)
    return resp


class WikiSense:
    def __init__(self, title: str, extract: str, url: str, qid: str | None = None):
        self.title = title
        self.extract = extract[:EXTRACT_CHAR_CAP]
        self.url = url
        self.qid = qid

    @property
    def snapshot_hash(self) -> str:
        return hashlib.sha256(self.extract.encode("utf-8")).hexdigest()[:16]


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
async def _search_titles(client: httpx.AsyncClient, query: str, limit: int = 5) -> list[str]:
    resp = await _get(
        client,
        ACTION_API,
        params={
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": limit,
            "format": "json",
        },
    )
    resp.raise_for_status()
    data = resp.json()
    if "query" not in data:  # an API error arrives as HTTP 200; it is not "no results"
        raise RuntimeError(f"Wikipedia search failed: {data.get('error', {}).get('code', 'unknown')}")
    return [r["title"] for r in data["query"].get("search", [])]


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
async def _fetch_summary(client: httpx.AsyncClient, title: str) -> dict | None:
    resp = await _get(client, REST_SUMMARY.format(title=title.replace(" ", "_")))
    if resp.status_code == 404:
        return None  # genuinely no such page -- not a transient failure, don't retry
    resp.raise_for_status()  # 5xx / rate-limit -> raises -> tenacity retries
    return resp.json()


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
async def _article_text(client: httpx.AsyncClient, title: str, fallback: str) -> str:
    """Plain text of the article body (truncated by WikiSense); the summary if unavailable."""
    resp = await _get(
        client,
        ACTION_API,
        params={"action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1, "titles": title, "format": "json"},
    )
    resp.raise_for_status()
    pages = resp.json().get("query", {}).get("pages", {})
    text = next((p.get("extract", "") for p in pages.values()), "")
    text = re.sub(r"\n*=+ [^\n]* =+\n*", "\n", text)  # drop section headings
    return text if len(text) > len(fallback) else fallback


async def resolve_senses(topic_text: str) -> list[WikiSense]:
    """Returns 0 (no good grounding found), 1 (unambiguous), or up to
    MAX_DISAMBIGUATION_SENSES WikiSense objects (ambiguous name)."""
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=10.0) as client:
        titles = await _search_titles(client, topic_text, limit=5)
        if not titles:
            return []

        top_summary = await _fetch_summary(client, titles[0])
        if top_summary is None:
            return []

        if top_summary.get("type") != "disambiguation":
            extract = top_summary.get("extract", "")
            if not extract or len(extract) < 40:
                return []  # too little written about it -- legitimate zero-facts case
            return [
                WikiSense(
                    title=top_summary.get("title", titles[0]),
                    extract=await _article_text(client, top_summary.get("title", titles[0]), extract),
                    url=top_summary.get("content_urls", {}).get("desktop", {}).get("page", ""),
                    qid=top_summary.get("wikibase_item"),
                )
            ]

        # Disambiguation page: treat the remaining distinct search hits as candidate
        # senses (approximate -- see design note "what doesn't work yet" for the
        # limitations of this heuristic vs. parsing the disambig page's structured list).
        senses: list[WikiSense] = []
        for t in titles[1:]:
            if len(senses) >= MAX_DISAMBIGUATION_SENSES:
                break
            summ = await _fetch_summary(client, t)
            if not summ or summ.get("type") == "disambiguation":
                continue
            extract = summ.get("extract", "")
            if not extract or len(extract) < 40:
                continue
            senses.append(
                WikiSense(
                    title=summ.get("title", t),
                    extract=await _article_text(client, summ.get("title", t), extract),
                    url=summ.get("content_urls", {}).get("desktop", {}).get("page", ""),
                    qid=summ.get("wikibase_item"),
                )
            )
        for sense in senses:
            sense.extract = sense.extract[:MULTI_SENSE_CHAR_CAP]
        return senses


def normalize_for_match(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def snippet_is_grounded(snippet: str, source_extract: str) -> bool:
    """Rule-based cross-check: does the model's cited evidence snippet actually appear
    (near-verbatim) in the source text, or is it fabricated? This is a cheap, reliable
    safeguard layered on top of the LLM's own 'True' judgment."""
    if not snippet:
        return False
    norm_snippet = normalize_for_match(snippet)
    norm_source = normalize_for_match(source_extract)
    if not norm_snippet:
        return False
    if norm_snippet in norm_source:
        return True
    # Fuzzy fallback: require most of the snippet's words to appear as a contiguous
    # run somewhere in the source (handles minor punctuation/quoting differences).
    words = norm_snippet.split()
    if len(words) < 4:
        return norm_snippet in norm_source
    window = " ".join(words[: max(4, len(words) // 2)])
    return window in norm_source
