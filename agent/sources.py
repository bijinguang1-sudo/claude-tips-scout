"""Pluggable search/fetch sources for the scout.

Source priority (first one that works wins for search):
  1. Tavily via the Sprites connector gateway  <-- the Hack-mas connector.
     Inside a Sprite the agent discovers the connector through the
     gateway list endpoint (GET <gateway>/v1/gateway/list), exactly as
     docs.fly.io/sprites/concepts/connectors describes. The API key
     never enters the Sprite; the gateway attaches it.
  2. Tavily direct API (TAVILY_API_KEY env) — local dev / BYOK fallback.
  3. Keyless public fallback (DuckDuckGo HTML) — so the agent still runs
     end-to-end with zero credentials, e.g. for a local demo.

Full-text fetching is plain HTTP + a small stdlib HTML text extractor.
Any source can be swapped by implementing `search(query, max_results)`.
"""

import json
import os
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from config import HTTP_TIMEOUT, USER_AGENT


def http_json(url, payload=None, headers=None, timeout=HTTP_TIMEOUT):
    data = None
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def http_text(url, timeout=HTTP_TIMEOUT):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        ctype = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(ctype, "replace")


# ---------------------------------------------------------------- Tavily core

def _tavily_search(base_url, query, max_results, extra_headers=None):
    """POST {base}/search — same body shape for gateway and direct API."""
    body = {
        "query": query,
        "max_results": max_results,
        "search_depth": "advanced",
        "include_answer": False,
    }
    out = http_json(base_url.rstrip("/") + "/search", payload=body,
                    headers=extra_headers)
    results = []
    for r in out.get("results", []):
        results.append({
            "title": r.get("title") or "",
            "url": r.get("url") or "",
            "snippet": r.get("content") or "",
            "published": r.get("published_date") or "",
            "source": "tavily",
        })
    return results


def _tavily_extract(base_url, urls, extra_headers=None):
    body = {"urls": urls, "extract_depth": "basic", "format": "text"}
    out = http_json(base_url.rstrip("/") + "/extract", payload=body,
                    headers=extra_headers)
    texts = {}
    for r in out.get("results", []):
        texts[r.get("url", "")] = r.get("raw_content") or ""
    return texts


class TavilyGatewaySource:
    """Tavily reached through the Sprites connector gateway.

    Discovery: GET <gateway>/v1/gateway/list returns the connections the
    Sprite may use, each with a gateway_base_url. We look for a provider
    whose name mentions 'tavily'. Two wire shapes exist behind the
    gateway and we speak both:
      - REST connections (provider 'tavily'): POST <base>/search and
        <base>/extract with the Tavily API body shape.
      - MCP connections (provider 'tavily_mcp', the OAuth variant): the
        connection's usage_snippet points at <base>/mcp, an MCP
        streamable-HTTP endpoint. We do the JSON-RPC handshake and call
        its tavily_search / tavily_extract tools; the tool results carry
        the same JSON payloads as the REST API, so scoring never knows
        the difference.
    Env overrides (useful in demos):
      SCOUT_GATEWAY_BASE   e.g. http://sprite.internal/v1/gateway
      SCOUT_TAVILY_BASE    full base URL of the tavily connection
    """

    name = "tavily-connector"

    def __init__(self):
        self.base = os.environ.get("SCOUT_TAVILY_BASE")
        self.gateway = os.environ.get(
            "SCOUT_GATEWAY_BASE", "http://sprite.internal/v1/gateway")
        self.mcp = False
        self._session = None
        self._rpc_id = 0

    def _discover(self):
        if self.base:
            return self.base
        listing = http_json(self.gateway.rstrip("/") + "/list")
        conns = listing.get("connections") or listing.get("connectors") or []
        for c in conns:
            provider = (c.get("provider") or c.get("name") or "").lower()
            if "tavily" in provider and c.get("gateway_base_url"):
                self.base = c["gateway_base_url"]
                self.mcp = "mcp" in provider
                return self.base
        raise RuntimeError("no tavily connection in gateway list")

    # ------------------------------------------------------- MCP transport

    def _mcp_post(self, payload, timeout=90):
        """One JSON-RPC POST to <base>/mcp. Returns the parsed message.
        Responses arrive as SSE ('data: {...}' lines) or plain JSON."""
        data = json.dumps(payload).encode("utf-8")
        hdrs = {"User-Agent": USER_AGENT,
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream"}
        if self._session:
            hdrs["Mcp-Session-Id"] = self._session
        req = urllib.request.Request(self.base.rstrip("/") + "/mcp",
                                     data=data, headers=hdrs)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            body = resp.read().decode("utf-8", "replace")
        if "mcp-session-id" in headers:
            self._session = headers["mcp-session-id"]
        for line in body.splitlines():
            line = line.strip()
            if line.startswith("data:"):
                try:
                    msg = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if "result" in msg or "error" in msg:
                    return msg
        return json.loads(body)

    def _mcp_init(self):
        if self._session:
            return
        self._session = ""  # guard against re-entry; replaced by header
        msg = self._mcp_post({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "claude-tips-scout",
                                      "version": "1.0"}}})
        if "error" in msg:
            raise RuntimeError(f"mcp initialize failed: {msg['error']}")
        try:
            self._mcp_post({"jsonrpc": "2.0",
                            "method": "notifications/initialized"},
                           timeout=20)
        except Exception:
            pass  # notification: no response is expected or required

    def _mcp_call(self, tool, args):
        self._mcp_init()
        self._rpc_id += 1
        msg = self._mcp_post({
            "jsonrpc": "2.0", "id": 100 + self._rpc_id,
            "method": "tools/call",
            "params": {"name": tool, "arguments": args}})
        if "error" in msg:
            raise RuntimeError(f"mcp {tool} failed: {msg['error']}")
        result = msg.get("result") or {}
        payload = result.get("structuredContent")
        if not (isinstance(payload, dict) and "results" in payload):
            payload = None
            for block in result.get("content") or []:
                if block.get("type") == "text" and block.get("text"):
                    payload = json.loads(block["text"])
                    break
        if result.get("isError"):
            raise RuntimeError(f"mcp {tool} returned an error: "
                               f"{str(payload)[:300]}")
        if payload is None:
            raise RuntimeError(f"mcp {tool}: no payload in result")
        return payload

    def _mcp_search(self, query, max_results):
        out = self._mcp_call("tavily_search", {
            "query": query, "max_results": max_results,
            "search_depth": "advanced", "include_published_date": True})
        results = []
        for r in out.get("results", []):
            results.append({
                "title": r.get("title") or "",
                "url": r.get("url") or "",
                "snippet": r.get("content") or "",
                "published": r.get("published_date") or "",
                "source": "tavily",
            })
        return results

    def _mcp_extract(self, urls):
        out = self._mcp_call("tavily_extract", {
            "urls": urls, "extract_depth": "basic", "format": "text"})
        texts = {}
        for r in out.get("results", []):
            texts[r.get("url", "")] = (r.get("raw_content")
                                       or r.get("content") or "")
        return texts

    # ------------------------------------------------------------ interface

    def search(self, query, max_results):
        base = self._discover()
        if self.mcp:
            return self._mcp_search(query, max_results)
        return _tavily_search(base, query, max_results)

    def extract(self, urls):
        base = self._discover()
        if self.mcp:
            return self._mcp_extract(urls)
        return _tavily_extract(base, urls)


class TavilyDirectSource:
    name = "tavily-direct"

    def __init__(self, api_key):
        self.key = api_key

    def search(self, query, max_results):
        return _tavily_search("https://api.tavily.com", query, max_results,
                               {"Authorization": f"Bearer {self.key}"})

    def extract(self, urls):
        return _tavily_extract("https://api.tavily.com", urls,
                               {"Authorization": f"Bearer {self.key}"})


# ------------------------------------------------------------- keyless fallback

class _DDGParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.results, self._cur, self._field = [], None, None

    def handle_starttag(self, tag, attrs):
        cls = dict(attrs).get("class", "")
        if tag == "a" and "result__a" in cls:
            self._cur = {"title": "", "url": dict(attrs).get("href", ""),
                         "snippet": "", "published": "", "source": "ddg"}
            self._field = "title"
        elif tag == "a" and "result__snippet" in cls and self._cur is not None:
            self._field = "snippet"

    def handle_data(self, data):
        if self._cur is not None and self._field:
            self._cur[self._field] += data

    def handle_endtag(self, tag):
        if tag == "a" and self._field == "title" and self._cur is not None:
            self._field = None
        elif tag == "a" and self._field == "snippet" and self._cur is not None:
            self.results.append(self._cur)
            self._cur, self._field = None, None


def _unwrap_ddg(href):
    m = re.search(r"uddg=([^&]+)", href or "")
    return urllib.parse.unquote(m.group(1)) if m else (href or "")


class DuckDuckGoSource:
    """Keyless public search fallback (HTML endpoint)."""

    name = "duckduckgo-keyless"

    def search(self, query, max_results):
        url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query)
        parser = _DDGParser()
        parser.feed(http_text(url))
        out = []
        for r in parser.results[:max_results]:
            r["url"] = _unwrap_ddg(r["url"])
            r["title"] = r["title"].strip()
            r["snippet"] = r["snippet"].strip()
            out.append(r)
        return out

    def extract(self, urls):
        return {u: extract_text(http_text(u)) for u in urls}


# ------------------------------------------------------------- text extraction

_SKIP = {"script", "style", "noscript", "svg", "head"}


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self._skip += 1
        if tag in ("p", "br", "li", "h1", "h2", "h3", "pre"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def extract_text(html):
    p = _TextExtractor()
    try:
        p.feed(html)
    except Exception:
        pass
    text = "".join(p.parts)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


# ------------------------------------------- keyless public APIs (no signup)

class KeylessPublicSource:
    """Zero-credential fallback built from public APIs that need no key:
    Hacker News (Algolia API), dev.to (public articles API) and
    Google News RSS. DuckDuckGo's HTML endpoint is tried last — some
    networks get a bot wall from it (observed 2026-12-28: anomaly page),
    in which case it simply contributes nothing.

    This is the replaceable seam: on the Sprite, the Tavily connector
    above is the primary source; this class only guarantees the agent
    still runs end-to-end with no credentials at all.
    """

    name = "keyless-public"

    def search(self, query, max_results):
        out = []
        out += self._hn(query, max_results)
        out += self._devto(query, max_results)
        out += self._gnews(query, max_results)
        return out

    def _hn(self, query, max_results):
        import time
        cutoff = int(time.time()) - 14 * 24 * 3600
        url = ("https://hn.algolia.com/api/v1/search_by_date?tags=story"
               f"&numericFilters=created_at_i>{cutoff}&hitsPerPage={max_results}"
               "&query=" + urllib.parse.quote(query))
        try:
            data = http_json(url)
        except Exception:
            return []
        return [{"title": h.get("title") or h.get("story_title") or "",
                 "url": h.get("url") or
                        f"https://news.ycombinator.com/item?id={h.get('objectID')}",
                 "snippet": (h.get("story_text") or "")[:400],
                 "published": h.get("created_at") or "",
                 "source": "hn"} for h in data.get("hits", [])]

    def _devto(self, query, max_results):
        # dev.to has no keyword search on the public API; pull the newest
        # Claude-tagged articles and keep the ones matching the query's
        # key term locally.
        term = "claude"
        out = []
        for tag in ("claudecode", "claude"):
            try:
                arts = http_json(
                    f"https://dev.to/api/articles?tag={tag}&per_page=15")
            except Exception:
                continue
            for a in arts:
                blob = (a.get("title", "") + " " +
                        a.get("description", "")).lower()
                if term in blob:
                    out.append({
                        "title": a.get("title", ""),
                        "url": a.get("url", ""),
                        "snippet": a.get("description", ""),
                        "published": a.get("published_at", ""),
                        "source": "devto"})
        return out[:max_results]

    def _gnews(self, query, max_results):
        import xml.etree.ElementTree as ET
        url = ("https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q="
               + urllib.parse.quote(query))
        try:
            root = ET.fromstring(http_text(url))
        except Exception:
            return []
        out = []
        for item in root.iter("item"):
            out.append({"title": item.findtext("title", ""),
                        "url": item.findtext("link", ""),
                        "snippet": "",
                        "published": item.findtext("pubDate", ""),
                        "source": "gnews"})
        return out[:max_results]

    def extract(self, urls):
        texts = {}
        for u in urls:
            try:
                if "dev.to/" in u:
                    slug = u.rstrip("/").split("/")[-1]
                    user = u.rstrip("/").split("/")[-2]
                    art = http_json(
                        f"https://dev.to/api/articles/{user}/{slug}")
                    texts[u] = art.get("body_markdown") or ""
                else:
                    texts[u] = extract_text(http_text(u))
            except Exception:
                texts[u] = ""
        return texts


def pick_source():
    """Return (source, label). Order = connector first, keyless last."""
    errors = []
    gw = TavilyGatewaySource()
    try:
        gw._discover()
        return gw, gw.name
    except Exception as e:  # not inside a Sprite / connector not set up yet
        errors.append(f"gateway: {e}")
    key = os.environ.get("TAVILY_API_KEY")
    if key:
        return TavilyDirectSource(key), "tavily-direct"
    return KeylessPublicSource(), "keyless-public (connector not reachable: " \
        + "; ".join(errors) + ")"
