from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from .mcp import MCPError, MCPRegistry
from .websearch import (WebSearchUnavailable, builtin_status,
                        public_search)

# Live research adapter for the Researcher agent. Original code, no
# copied implementation. Source priority:
#   1. Agent-Reach CLI, only when the operator installed it AND enabled
#      it (TEAM_AGENT_REACH_ENABLE=1). Read only public web research.
#   2. A read only MCP search tool (the bundled server by default).
#   3. Built in public web research (Bing RSS and Wikipedia), no keys.
#   4. Honest abstention only when the network truly fails.
# Hard rules: no LinkedIn, no cookies, no logged in platform access,
# public sources only. Sources from blocked domains are dropped.

BLOCKED_DOMAINS = ("linkedin.com",)
_FORBIDDEN_ARG_MARKERS = ("cookie", "linkedin", "--login", "session")


MARKETPLACE_DOMAINS = (
    "noon.com", "jumia.com", "amazon.", "ebay.", "aliexpress.",
    "carrefour", "souq.com", "talabat", "instashop")
REFERENCE_DOMAINS = (
    "wikipedia.org", "britannica.com", "sca.coffee", "ico.org")
HIJRI_MONTHS = (
    "محرم", "صفر", "ربيع الأول", "ربيع الثاني", "جمادى الأولى",
    "جمادى الآخرة", "رجب", "شعبان", "رمضان", "شوال", "ذو القعدة",
    "ذو الحجة", "هجري", "هـ")
ARABIC_GREGORIAN_MONTHS = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4,
    "مايو": 5, "يونيو": 6, "يوليو": 7, "أغسطس": 8, "اغسطس": 8,
    "سبتمبر": 9, "أكتوبر": 10, "اكتوبر": 10, "نوفمبر": 11,
    "ديسمبر": 12,
}


def clean_date(value: str) -> str:
    """Clean Gregorian date display, or empty when not reliable.

    Truncated Hijri fragments from search results are dropped rather
    than shown half converted. ISO and RFC dates become YYYY-MM-DD.
    """
    raw = str(value or "").strip()
    if not raw or any(month in raw for month in HIJRI_MONTHS):
        return ""
    iso = re.search(r"(20\d{2})-(\d{2})-(\d{2})", raw)
    if iso:
        return iso.group(0)
    try:
        from email.utils import parsedate_to_datetime
        parsed = parsedate_to_datetime(raw)
        if parsed is not None:
            return parsed.date().isoformat()
    except (TypeError, ValueError, OverflowError):
        pass
    for name, month in ARABIC_GREGORIAN_MONTHS.items():
        match = re.search(
            rf"(\d{{1,2}})\s+{re.escape(name)}\s+(20\d{{2}})", raw)
        if match:
            return (f"{match.group(2)}-{month:02d}-"
                    f"{int(match.group(1)):02d}")
    return ""


def classify_source(source: dict, goal: str = "") -> dict:
    """Label a source honestly and score goal relevance.

    Product evidence requires the exact product or brand in the
    source and a non marketplace page. Generic market pages are
    competitor, marketplace, or reference context, never proof that
    the product works or sells.
    """
    url = str(source.get("url") or "")
    host = (urlparse(url).hostname or "").lower()
    title = str(source.get("title") or "")
    text = str(source.get("text") or "")
    haystack = f"{title} {text} {host}".lower()
    goal_lower = (goal or "").lower()
    brand_terms = []
    if any(w in goal_lower for w in ("دارنا", "darna")):
        brand_terms = ["قهوة دارنا المختصة", "darna specialty coffee",
                       "دارنا", "darna"]
    exact_brand = any(term in haystack for term in brand_terms)
    if any(domain in host for domain in MARKETPLACE_DOMAINS):
        label = "marketplace"
    elif exact_brand:
        label = "product_evidence"
    elif any(domain in host for domain in REFERENCE_DOMAINS):
        label = "reference"
    elif any(w in haystack for w in (
            "coffee", "قهوة", "بن", "roaster", "محمصة")):
        label = "competitor"
    else:
        label = "reference"
    goal_words = {w for w in re.findall(
        r"[a-z0-9\u0600-\u06ff]+", goal_lower) if len(w) > 3}
    overlap = sum(1 for w in goal_words if w in haystack)
    score = min(100, overlap * 12 + (40 if exact_brand else 0)
                + (15 if label == "reference" else 0))
    return {"source_type": label, "relevance_score": score,
            "date_display": clean_date(source.get("date", ""))}


def classify_sources(sources: list, goal: str = "") -> list:
    out = []
    for source in sources or []:
        item = dict(source)
        item.update(classify_source(item, goal))
        item["date"] = item["date_display"]
        out.append(item)
    return out


class ResearchUnavailable(Exception):
    """No live research source is configured or reachable."""


def _clean_sources(raw_items, origin: str) -> list:
    sources = []
    seen = set()
    for item in raw_items or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or item.get("link") or "").strip()
        title = str(item.get("title") or "").strip()
        text = str(item.get("text") or item.get("snippet")
                   or item.get("summary") or item.get("content")
                   or "").strip()
        date = str(item.get("date") or item.get("published")
                   or item.get("published_at") or "").strip()
        if not url or url in seen:
            continue
        host = (urlparse(url).hostname or "").lower()
        if urlparse(url).scheme not in ("http", "https"):
            continue
        if any(host == d or host.endswith("." + d)
               for d in BLOCKED_DOMAINS):
            continue
        seen.add(url)
        sources.append({"title": title or host, "url": url,
                        "text": text[:1200], "date": date,
                        "origin": origin})
    return sources[:8]


def _sources_from_text(text: str, origin: str) -> list:
    """Parse JSON payloads, or fall back to bare public URLs in text."""
    text = (text or "").strip()
    if not text:
        return []
    for candidate in (text,):
        try:
            data = json.loads(candidate)
        except ValueError:
            match = re.search(r"(\[.*\]|\{.*\})", candidate, re.DOTALL)
            if not match:
                break
            try:
                data = json.loads(match.group(1))
            except ValueError:
                break
        if isinstance(data, dict):
            for key in ("results", "sources", "items", "data"):
                if isinstance(data.get(key), list):
                    return _clean_sources(data[key], origin)
            return _clean_sources([data], origin)
        if isinstance(data, list):
            return _clean_sources(data, origin)
    items = []
    for line in text.splitlines():
        url_match = re.search(r"https?://\S+", line)
        if url_match:
            url = url_match.group(0).rstrip(").,]")
            title = line.replace(url, "").strip(" -:|")[:160]
            items.append({"title": title, "url": url, "text": title})
    return _clean_sources(items, origin)


def agent_reach_status() -> dict:
    command = os.environ.get("TEAM_AGENT_REACH_CMD", "agent-reach")
    installed = shutil.which(command) is not None or Path(command).exists()
    enabled = os.environ.get("TEAM_AGENT_REACH_ENABLE") == "1"
    if installed and enabled:
        detail = "Agent-Reach CLI installed and enabled by the operator."
        hint = ""
    elif installed:
        detail = ("Agent-Reach CLI is installed but not enabled. "
                  "It is not used until the operator enables it.")
        hint = "Set TEAM_AGENT_REACH_ENABLE=1 to allow public web research."
    else:
        detail = "Agent-Reach CLI is not installed on this machine."
        hint = ("Install Agent-Reach, then set TEAM_AGENT_REACH_ENABLE=1. "
                "Public sources only, no LinkedIn, no cookies.")
    return {"installed": installed, "enabled": enabled,
            "available": bool(installed and enabled),
            "detail": detail, "hint": hint}


def _agent_reach_search(query: str, cwd=None) -> list:
    status = agent_reach_status()
    if not status["available"]:
        raise ResearchUnavailable(status["detail"])
    command = os.environ.get("TEAM_AGENT_REACH_CMD", "agent-reach")
    raw_args = os.environ.get("TEAM_AGENT_REACH_ARGS", "").strip()
    if raw_args:
        try:
            template = json.loads(raw_args)
            args = [str(a).replace("{query}", query) for a in template]
        except (ValueError, TypeError):
            raise ResearchUnavailable(
                "TEAM_AGENT_REACH_ARGS is not a JSON list.") from None
    else:
        args = ["search", query, "--json"]
    joined = " ".join(args).lower()
    if any(marker in joined for marker in _FORBIDDEN_ARG_MARKERS):
        raise ResearchUnavailable(
            "Agent-Reach arguments request cookies, login, or LinkedIn "
            "access, which this system refuses. Public sources only.")
    if "linkedin" in query.lower():
        raise ResearchUnavailable(
            "LinkedIn research is refused by policy. Public sources only.")
    timeout_s = float(os.environ.get("TEAM_RESEARCH_TIMEOUT_S", "60") or 60)
    env = {k: v for k, v in os.environ.items()
           if not any(m in k.upper() for m in
                      ("KEY", "TOKEN", "SECRET", "PASSWORD", "AUTH",
                       "CREDENTIAL", "COOKIE"))}
    try:
        proc = subprocess.run(
            [command, *args], capture_output=True, text=True,
            timeout=timeout_s, cwd=str(cwd or Path.cwd()), env=env)
    except subprocess.TimeoutExpired:
        raise ResearchUnavailable(
            f"Agent-Reach timed out after {timeout_s:g}s.") from None
    except OSError as e:
        raise ResearchUnavailable(
            f"Agent-Reach could not start ({type(e).__name__}).") from None
    if proc.returncode != 0:
        raise ResearchUnavailable(
            f"Agent-Reach exited with code {proc.returncode}.")
    return _sources_from_text(proc.stdout, "agent-reach")


def _mcp_search(query: str, registry: MCPRegistry, cwd=None) -> list:
    tool = registry.find_tool(
        ("search", "research", "web_search", "web search"), cwd=cwd)
    if tool is None:
        raise ResearchUnavailable(
            "No read only MCP search tool is configured.")
    schema = tool.get("input_schema") or {}
    properties = schema.get("properties") or {}
    argument = "query"
    for candidate in ("query", "q", "question", "keyword", "keywords"):
        if candidate in properties:
            argument = candidate
            break
    else:
        required = schema.get("required") or []
        if required:
            argument = str(required[0])
    try:
        result = registry.call(tool["server"], tool["name"],
                               {argument: query}, cwd=cwd)
    except MCPError as e:
        raise ResearchUnavailable(str(e)) from None
    structured = result.get("structured")
    if isinstance(structured, dict):
        for key in ("results", "sources", "items", "data"):
            if isinstance(structured.get(key), list):
                return _clean_sources(
                    structured[key], f"mcp:{tool['server']}/{tool['name']}")
    if isinstance(structured, list):
        return _clean_sources(
            structured, f"mcp:{tool['server']}/{tool['name']}")
    return _sources_from_text(
        result.get("text") or "", f"mcp:{tool['server']}/{tool['name']}")


def live_research(query: str, registry: MCPRegistry | None = None,
                  cwd=None) -> dict:
    """Return {sources, origin, detail}. Empty sources means abstain."""
    query = (query or "").strip()
    if not query:
        return {"sources": [], "origin": "",
                "detail": "Empty research query."}
    errors = []
    if agent_reach_status()["available"]:
        try:
            sources = _agent_reach_search(query, cwd=cwd)
            if sources:
                return {"sources": sources, "origin": "agent-reach",
                        "detail": f"{len(sources)} public sources from "
                                  "Agent-Reach."}
            errors.append("Agent-Reach returned no usable public sources.")
        except ResearchUnavailable as e:
            errors.append(str(e))
    registry = registry or MCPRegistry.from_env()
    if registry.configs:
        try:
            sources = _mcp_search(query, registry, cwd=cwd)
            if sources:
                origin = sources[0].get("origin", "mcp")
                return {"sources": sources, "origin": origin,
                        "detail": f"{len(sources)} public sources from "
                                  f"{origin}."}
            errors.append("MCP search returned no usable public sources.")
        except ResearchUnavailable as e:
            errors.append(str(e))
    try:
        sources = _clean_sources(public_search(query), "builtin-web")
        if sources:
            return {"sources": sources, "origin": "builtin-web",
                    "detail": f"{len(sources)} public sources from "
                              "built in web research (Bing RSS and "
                              "Wikipedia)."}
        errors.append("Built in web research returned no usable sources.")
    except WebSearchUnavailable as e:
        errors.append(str(e))
    return {"sources": [], "origin": "", "detail": " ".join(errors)}


def research_status(registry: MCPRegistry | None = None) -> dict:
    reach = agent_reach_status()
    if reach["available"]:
        return {"available": True, "source": "agent-reach",
                "detail": reach["detail"], "hint": ""}
    registry = registry or MCPRegistry.from_env()
    if registry.configs:
        tool = registry.find_tool(
            ("search", "research", "web_search", "web search"))
        if tool is not None:
            return {"available": True,
                    "source": f"mcp:{tool['server']}/{tool['name']}",
                    "detail": "Read only MCP search tool is configured.",
                    "hint": ""}
    builtin = builtin_status()
    if builtin["available"]:
        return {"available": True, "source": "builtin-web",
                "detail": builtin["detail"], "hint": ""}
    return {"available": False, "source": "",
            "detail": builtin["detail"],
            "hint": builtin["hint"] or reach["hint"]}
