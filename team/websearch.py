from __future__ import annotations

import html
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

# Built in public web research, original code. No keys, no cookies, no
# accounts, public sources only. Two verified public endpoints:
#   Wikipedia search API (Arabic and English), no key required.
#   Bing search RSS, no key required.
# Agent-Reach and operator MCP search servers remain optional upgrades.
# Set TEAM_WEB_RESEARCH_DISABLE=1 to turn this off (tests, offline runs).

USER_AGENT = "TenAgentTeam/1.0 public research (contact: local operator)"
BLOCKED_DOMAINS = ("linkedin.com",)
_probe_cache = {"at": 0.0, "result": None}


class WebSearchUnavailable(Exception):
    """Public web research could not return sources."""


def enabled() -> bool:
    return os.environ.get("TEAM_WEB_RESEARCH_DISABLE") != "1"


def _timeout() -> float:
    try:
        return float(os.environ.get("TEAM_WEB_RESEARCH_TIMEOUT_S", "12"))
    except ValueError:
        return 12.0


def _get(url: str, timeout: float | None = None) -> bytes:
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT,
                      "Accept": "application/json, application/rss+xml, "
                                "text/html;q=0.8"})
    with urllib.request.urlopen(request, timeout=timeout or _timeout()) as r:
        return r.read(2_000_000)


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, address: str, timeout: float):
        super().__init__(host, port=port, timeout=timeout)
        self._address = address

    def connect(self):
        self.sock = socket.create_connection(
            (self._address, self.port), self.timeout, self.source_address)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, address: str, timeout: float):
        super().__init__(host, port=port, timeout=timeout,
                         context=ssl.create_default_context())
        self._address = address

    def connect(self):
        sock = socket.create_connection(
            (self._address, self.port), self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(
            sock, server_hostname=self.host)


def _get_public_page(url: str, timeout: float | None = None) -> bytes:
    """Fetch one public URL without redirects and pin DNS to a public IP."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise WebSearchUnavailable("Only public http or https URLs.")
    if parsed.username or parsed.password or "%" in parsed.hostname:
        raise WebSearchUnavailable("Credentials and scoped hosts are refused.")
    host = parsed.hostname
    expected_port = 443 if parsed.scheme == "https" else 80
    try:
        port = parsed.port or expected_port
    except ValueError:
        raise WebSearchUnavailable("Invalid URL port.") from None
    if port != expected_port:
        raise WebSearchUnavailable("Only standard web ports are allowed.")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise WebSearchUnavailable("Could not resolve public host.") from None
    addresses = []
    for info in infos:
        address = info[4][0].split("%", 1)[0]
        try:
            public = ipaddress.ip_address(address).is_global
        except ValueError:
            public = False
        if not public:
            raise WebSearchUnavailable(
                "Private or local addresses are refused.")
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise WebSearchUnavailable("No public address was returned.")

    connection_type = (_PinnedHTTPSConnection if parsed.scheme == "https"
                       else _PinnedHTTPConnection)
    connection = connection_type(
        host, port, addresses[0], timeout or _timeout())
    target = urllib.parse.urlunsplit(
        ("", "", parsed.path or "/", parsed.query, ""))
    try:
        connection.request("GET", target, headers={
            "Host": parsed.netloc,
            "User-Agent": USER_AGENT,
            "Accept": "text/html, application/xhtml+xml;q=0.9, */*;q=0.1",
            "Connection": "close",
        })
        response = connection.getresponse()
        if 300 <= response.status < 400:
            raise WebSearchUnavailable("Redirects are refused for reference URLs.")
        if not 200 <= response.status < 300:
            raise WebSearchUnavailable("The public page could not be fetched.")
        return response.read(2_000_000)
    except WebSearchUnavailable:
        raise
    except (OSError, http.client.HTTPException):
        raise WebSearchUnavailable("The public page could not be fetched.") from None
    finally:
        connection.close()


def _strip_html(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", text or "")).strip()


def _wikipedia(query: str, lang: str, limit: int) -> list:
    params = urllib.parse.urlencode({
        "action": "query", "list": "search", "srsearch": query,
        "format": "json", "srlimit": limit, "srprop": "snippet|timestamp"})
    url = f"https://{lang}.wikipedia.org/w/api.php?{params}"
    data = json.loads(_get(url).decode("utf-8", "replace"))
    sources = []
    for item in (data.get("query") or {}).get("search") or []:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        page = urllib.parse.quote(title.replace(" ", "_"))
        sources.append({
            "title": title,
            "url": f"https://{lang}.wikipedia.org/wiki/{page}",
            "text": _strip_html(str(item.get("snippet") or ""))[:1200],
            "date": str(item.get("timestamp") or "")[:10],
            "origin": f"builtin-web:wikipedia-{lang}",
        })
    return sources


def _bing_rss(query: str, limit: int) -> list:
    params = urllib.parse.urlencode({"format": "rss", "q": query})
    raw = _get(f"https://www.bing.com/search?{params}")
    root = ET.fromstring(raw)
    sources = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not title or not link.startswith(("http://", "https://")):
            continue
        host = (urllib.parse.urlparse(link).hostname or "").lower()
        if any(host == d or host.endswith("." + d)
               for d in BLOCKED_DOMAINS):
            continue
        sources.append({
            "title": title, "url": link,
            "text": _strip_html(item.findtext("description") or "")[:1200],
            "date": (item.findtext("pubDate") or "")[:25],
            "origin": "builtin-web:bing-rss",
        })
        if len(sources) >= limit:
            break
    return sources


_STOPWORDS = {
    "ابن", "اعمل", "جهز", "حزمة", "إطلاق", "اطلاق", "كاملة", "خطة",
    "مواصفة", "بحث", "بمصادر", "حقيقية", "نظام", "تصميم", "صفحة",
    "هبوط", "فيديو", "عمودي", "ثانية", "بمشاهد", "ترجمة", "مشهد",
    "ثلاثي", "الأبعاد", "مراجعة", "دفتر", "تكلفة", "لمنتج", "منتج",
    "بسعر", "جنيه", "جرام", "وأسئلة", "شائعة", "عن", "في", "من",
    "إلى", "على", "مع", "build", "make", "create", "launch",
    "package", "landing", "page", "video", "research", "design",
    "review", "cost", "plan", "with", "for", "and", "the", "a",
}


def _normalize(word: str) -> str:
    word = word.lower()
    if word.startswith("ل") and len(word) > 4:
        word = word[1:]
    if word.startswith("ال") and len(word) > 4:
        word = word[2:]
    return word


def content_words(query: str) -> list:
    words = re.findall(r"[a-z0-9\u0600-\u06ff]+", (query or "").lower())
    out = []
    for word in words:
        word = _normalize(word)
        if (len(word) > 2 and word not in _STOPWORDS
                and not word.isdigit() and word not in out):
            out.append(word)
    return out


def _shorten(query: str) -> str:
    query = re.sub(r"\s+", " ", query or "").strip()
    return query[:140]


_NEGATIVE = ("مسلسل", "فيلم", "أغنية", "tv series", "film)")


def _relevant(source: dict, words: list) -> bool:
    title = (source.get("title") or "").lower()
    if any(neg in title for neg in _NEGATIVE):
        return False
    if not words:
        return True
    haystack = f"{source.get('title', '')} {source.get('text', '')}".lower()
    tokens = {_normalize(w) for w in
              re.findall(r"[a-z0-9\u0600-\u06ff]+", haystack)}
    return any(word in tokens or word in haystack
               for word in words[:6])


def public_search(query: str, limit: int = 6) -> list:
    """Search public sources. Raises WebSearchUnavailable on failure."""
    if not enabled():
        raise WebSearchUnavailable(
            "Built in web research is disabled by the operator "
            "(TEAM_WEB_RESEARCH_DISABLE=1).")
    query = _shorten(query)
    if not query:
        raise WebSearchUnavailable("Empty research query.")
    arabic = any("\u0600" <= ch <= "\u06ff" for ch in query)
    attempts = []
    sources, errors = [], []
    words = content_words(query)
    topic = " ".join(words[:5]) or query
    wiki = "wiki-ar" if arabic else "wiki-en"
    plan = [(wiki, topic), ("bing", topic)]
    if arabic:
        plan.append(("wiki-en", topic))
    if topic != query:
        plan.append((wiki, query))
        plan.append(("bing", query))
    # Brand names are unknown to public indexes. Narrow to the
    # category words so research still returns real evidence.
    for narrow in (" ".join(words[:3]), " ".join(words[::2][:3]),
                   words[0] if words else ""):
        if narrow and narrow != topic:
            plan.append((wiki, narrow))
            plan.append(("bing", narrow))
    seen = set()
    for kind, q in plan:
        if len(sources) >= max(4, limit - 2):
            break
        attempts.append(kind)
        try:
            if kind == "bing":
                found = _bing_rss(q, limit)
            else:
                found = _wikipedia(q, kind.split("-")[1], 3)
        except Exception as e:  # noqa: BLE001, report and try next source
            errors.append(f"{kind}: {type(e).__name__}")
            continue
        for source in found:
            if source["url"] not in seen and _relevant(source, words):
                seen.add(source["url"])
                sources.append(source)
    if not sources:
        raise WebSearchUnavailable(
            "Public web research returned no sources "
            f"(tried {', '.join(attempts)}"
            + (f"; errors: {'; '.join(errors)}" if errors else "")
            + "). The network may be unreachable.")
    def rank(source):
        haystack = f"{source.get('title', '')} {source.get('text', '')}".lower()
        return sum(1 for word in words[:6] if word in haystack)

    sources.sort(key=rank, reverse=True)
    return sources[:limit]


def fetch_public_page(url: str, max_chars: int = 6000) -> dict:
    """Fetch one public page as text. SSRF guarded, read only."""
    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise WebSearchUnavailable("Only public http or https URLs.")
    host = parsed.hostname.lower()
    if any(host == d or host.endswith("." + d) for d in BLOCKED_DOMAINS):
        raise WebSearchUnavailable("That domain is refused by policy.")
    raw = _get_public_page(url)
    text = raw.decode("utf-8", "replace")
    text = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", text)
    title_match = re.search(r"(?is)<title[^>]*>(.*?)</title>", text)
    title = _strip_html(title_match.group(1)) if title_match else host
    body = re.sub(r"\s+", " ", _strip_html(text)).strip()
    return {"title": title[:200], "url": url,
            "text": body[:max_chars], "origin": "builtin-web:fetch"}


def builtin_status(probe: bool = True) -> dict:
    if not enabled():
        return {"available": False, "source": "",
                "detail": "Built in web research is disabled by the "
                          "operator (TEAM_WEB_RESEARCH_DISABLE=1).",
                "hint": "Remove TEAM_WEB_RESEARCH_DISABLE to enable "
                        "public web research with no keys."}
    if not probe:
        return {"available": True, "source": "builtin-web",
                "detail": "Built in public web research (Bing RSS and "
                          "Wikipedia), no keys or accounts.",
                "hint": ""}
    now = time.time()
    if (_probe_cache["result"] is not None
            and now - _probe_cache["at"] < 300):
        return _probe_cache["result"]
    try:
        sources = _wikipedia("coffee", "en", 1)
        result = {"available": bool(sources), "source": "builtin-web",
                  "detail": "Built in public web research is reachable "
                            "(Bing RSS and Wikipedia), no keys or "
                            "accounts.",
                  "hint": ""}
    except Exception as e:  # noqa: BLE001
        result = {"available": False, "source": "",
                  "detail": "Built in public web research could not "
                            f"reach the network ({type(e).__name__}).",
                  "hint": "Check the internet connection. Agent-Reach "
                          "or an MCP search server can be configured "
                          "as an alternative."}
    _probe_cache.update(at=now, result=result)
    return result
