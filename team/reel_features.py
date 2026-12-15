from __future__ import annotations

import re

# Suitable ideas from the Ahmed Ashraf reel, implemented originally:
# 1. Docs grounding (Context7 pattern): official docs cited at build
#    time, deprecated APIs flagged in generated code.
# 2. Component kit (21st MCP pattern): original built in components
#    Hands composes, external component MCP optional through MCP.
# 3. Safe security check (Strix pattern, bounded): scan only our own
#    generated artifacts, prove findings with evidence lines, never
#    attack or probe external sites.
# Agent Skills is already covered by the staged agent pipeline with
# the Elephant-Goldfish gate. Graphify is an existing standing tool
# for codebase maps. Neither is copied or vendored here.

DOCS_REGISTRY = {
    "react": {
        "label": "React",
        "url": "https://react.dev/reference/react",
        "keywords": ["react", "jsx", "componentwillmount", "usestate",
                     "useactionstate"],
    },
    "nextjs": {
        "label": "Next.js",
        "url": "https://nextjs.org/docs",
        "keywords": ["next.js", "nextjs", "next js"],
    },
    "tailwind": {
        "label": "Tailwind CSS",
        "url": "https://tailwindcss.com/docs",
        "keywords": ["tailwind"],
    },
    "vue": {
        "label": "Vue",
        "url": "https://vuejs.org/guide/introduction.html",
        "keywords": ["vue", "vue.js", "nuxt"],
    },
    "angular": {
        "label": "Angular",
        "url": "https://angular.dev/overview",
        "keywords": ["angular"],
    },
    "fastapi": {
        "label": "FastAPI",
        "url": "https://fastapi.tiangolo.com/",
        "keywords": ["fastapi"],
    },
    "django": {
        "label": "Django",
        "url": "https://docs.djangoproject.com/en/stable/",
        "keywords": ["django"],
    },
    "flask": {
        "label": "Flask",
        "url": "https://flask.palletsprojects.com/en/stable/",
        "keywords": ["flask"],
    },
    "python": {
        "label": "Python",
        "url": "https://docs.python.org/3/",
        "keywords": ["python", "pip install"],
    },
    "node": {
        "label": "Node.js",
        "url": "https://nodejs.org/docs/latest/api/",
        "keywords": ["node.js", "nodejs", "npm install"],
    },
    "ffmpeg": {
        "label": "FFmpeg",
        "url": "https://ffmpeg.org/documentation.html",
        "keywords": ["ffmpeg", "ffprobe"],
    },
    "blender": {
        "label": "Blender",
        "url": "https://docs.blender.org/manual/en/latest/",
        "keywords": ["blender", "bpy"],
    },
    "ollama": {
        "label": "Ollama",
        "url": "https://github.com/ollama/ollama/blob/main/docs/api.md",
        "keywords": ["ollama"],
    },
}

# Deprecated or removed APIs worth warning about in generated code.
# Each entry: pattern, library, severity, message, replacement.
DEPRECATED_APIS = [
    (r"\bcomponentWillMount\b", "react", "high",
     "componentWillMount is deprecated in React.",
     "Use componentDidMount or useEffect for side effects."),
    (r"\bcomponentWillReceiveProps\b", "react", "high",
     "componentWillReceiveProps is deprecated in React.",
     "Use getDerivedStateFromProps or useEffect."),
    (r"\bcomponentWillUpdate\b", "react", "high",
     "componentWillUpdate is deprecated in React.",
     "Use getSnapshotBeforeUpdate or useEffect."),
    (r"ReactDOM\.render\s*\(", "react", "high",
     "ReactDOM.render is removed in React 19.",
     "Use createRoot from react-dom/client."),
    (r"\bdefaultProps\b", "react", "medium",
     "defaultProps on function components is deprecated.",
     "Use default parameter values instead."),
    (r"@app\.on_event\s*\(", "fastapi", "medium",
     "FastAPI on_event handlers are deprecated.",
     "Use lifespan event handlers."),
    (r"\bpydantic\.BaseSettings\b|from pydantic import.*BaseSettings",
     "fastapi", "medium",
     "BaseSettings moved out of pydantic core.",
     "Use pydantic-settings."),
    (r"django\.conf\.urls\.url\s*\(|from django\.conf\.urls import",
     "django", "high",
     "django.conf.urls.url was removed in Django 4.",
     "Use django.urls.path or re_path."),
    (r"\bimp\.load_source\b|import imp\b", "python", "high",
     "The imp module was removed in Python 3.12.",
     "Use importlib."),
    (r"datetime\.utcnow\s*\(", "python", "medium",
     "datetime.utcnow is deprecated since Python 3.12.",
     "Use datetime.now(timezone.utc)."),
    (r"\bnew Buffer\s*\(", "node", "high",
     "new Buffer() is deprecated in Node.js.",
     "Use Buffer.from or Buffer.alloc."),
    (r"require\(['\"]request['\"]\)", "node", "medium",
     "The request package is deprecated.",
     "Use the built in fetch API."),
]

COMPONENT_KIT = [
    {"name": "hero", "label": "Hero with product visual and price",
     "variants": ["split", "centered"]},
    {"name": "benefits", "label": "Benefit cards grid",
     "variants": ["cards", "list"]},
    {"name": "how", "label": "How it works steps",
     "variants": ["numbered", "timeline"]},
    {"name": "pricing", "label": "Price and offer block",
     "variants": ["single", "tiers"]},
    {"name": "testimonial", "label": "Customer testimonial",
     "variants": ["quote", "stars"]},
    {"name": "faq", "label": "Frequently asked questions",
     "variants": ["accordion", "list"]},
    {"name": "cta", "label": "Final call to action",
     "variants": ["banner", "centered"]},
    {"name": "footer", "label": "Footer",
     "variants": ["simple", "columns"]},
]


def detect_libraries(text: str) -> list:
    lowered = (text or "").lower()
    found = []
    for key, entry in DOCS_REGISTRY.items():
        if any(word in lowered for word in entry["keywords"]):
            found.append(key)
    return found


def scan_deprecated(text: str, source_name: str = "") -> list:
    warnings = []
    for lineno, line in enumerate((text or "").splitlines(), start=1):
        for pattern, library, severity, message, fix in DEPRECATED_APIS:
            if re.search(pattern, line):
                warnings.append({
                    "library": library,
                    "severity": severity,
                    "message": message,
                    "fix": fix,
                    "source": source_name,
                    "line": lineno,
                    "evidence": line.strip()[:160],
                    "docs_url": DOCS_REGISTRY[library]["url"],
                })
    return warnings


def fetch_official_docs(url: str, max_chars: int = 2000) -> dict:
    """Fetch one registry official docs page. Allowlist only.

    The URL must be an exact DOCS_REGISTRY entry, so no user supplied
    address is ever fetched through this path.
    """
    allowed = {entry["url"] for entry in DOCS_REGISTRY.values()}
    if url not in allowed:
        raise ValueError("Only registry official docs URLs are fetched.")
    import html as html_mod
    import urllib.request
    request = urllib.request.Request(
        url, headers={"User-Agent": "TenAgentTeam/1.0 docs grounding",
                      "Accept": "text/html;q=0.8"})
    with urllib.request.urlopen(request, timeout=12) as response:
        raw = response.read(500_000).decode("utf-8", "replace")
    title_match = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw)
    title = html_mod.unescape(
        re.sub(r"<[^>]+>", " ", title_match.group(1))).strip() \
        if title_match else url
    body = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", raw)
    body = re.sub(r"\s+", " ",
                  html_mod.unescape(re.sub(r"<[^>]+>", " ", body))).strip()
    return {"title": title[:200], "url": url, "text": body[:max_chars],
            "origin": "builtin-docs:official-fetch"}


def docs_grounding(goal: str, code_texts: dict | None = None,
                   live: bool = True, fetcher=None) -> dict:
    """Cite official docs for libraries in the goal or generated code.

    Live mode fetches each official docs page through the public
    fetch tool and records the real page title. Offline or failed
    fetches still cite the verified registry URL and say so honestly.
    Context7 or any docs MCP server stays an optional upgrade through
    the MCP layer, never a requirement.
    """
    code_texts = code_texts or {}
    goal_libraries = detect_libraries(goal or "")
    code_libraries = []
    for text in code_texts.values():
        for key in detect_libraries(text or ""):
            if key not in code_libraries:
                code_libraries.append(key)
    libraries = goal_libraries + [
        key for key in code_libraries if key not in goal_libraries]
    # No fallback library. A coffee launch with no code library gets
    # an honest not applicable card, never Python docs theatre.
    sources = []
    for key in libraries[:4]:
        entry = DOCS_REGISTRY[key]
        source = {"library": key, "label": entry["label"],
                  "url": entry["url"], "title": entry["label"] + " docs",
                  "origin": "builtin-docs-registry",
                  "scope": ("goal_library" if key in goal_libraries
                            else "generated_code_library"),
                  "fetched": False, "fetch_note": ""}
        if live:
            fetch = fetcher or fetch_official_docs
            try:
                page = fetch(entry["url"], max_chars=2000)
                source["title"] = page.get("title") or source["title"]
                source["fetched"] = True
                source["origin"] = "builtin-docs:official-fetch"
            except Exception as e:  # noqa: BLE001
                source["fetch_note"] = (
                    "Official docs page could not be fetched live "
                    f"({type(e).__name__}); registry URL cited.")
        else:
            source["fetch_note"] = (
                "Live docs fetch off for this run; verified registry "
                "URL cited.")
        sources.append(source)
    warnings = []
    for name, text in code_texts.items():
        warnings.extend(scan_deprecated(text or "", name))
    applicable = bool(libraries)
    return {
        "applicable": applicable,
        "status": "cited" if applicable else "not_applicable",
        "note": ("" if applicable else
                 "Not applicable for this goal: no code library or "
                 "platform build was named in the goal or generated "
                 "code, so no library docs are cited as product "
                 "evidence."),
        "libraries": libraries,
        "sources": sources,
        "deprecated_warnings": warnings,
        "live": bool(live),
        "method": "Context7 pattern, original built in registry plus "
                  "public official docs fetch. A Context7 MCP server "
                  "can be configured as an optional upgrade.",
    }


def component_kit_status() -> dict:
    return {
        "available": True,
        "components": COMPONENT_KIT,
        "detail": "Original built in component kit: "
                  + ", ".join(c["name"] for c in COMPONENT_KIT)
                  + ". External component libraries connect "
                    "optionally through MCP tools, never scraped.",
    }


# Safe security scan of our own generated artifacts only. Evidence is
# a concrete line from the artifact. Nothing here touches a network,
# probes a host, or exploits anything.
SECURITY_PATTERNS = [
    (r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{6,}['\"]",
     "critical", "exposed_secret",
     "Possible hardcoded secret in generated output.",
     "Remove the secret, rotate it, and load it from the environment."),
    (r"\.innerHTML\s*=\s*[^'\"]", "critical", "xss_innerhtml",
     "innerHTML assigned from a variable can inject markup (XSS).",
     "Use textContent, or sanitize before inserting HTML."),
    (r"document\.write\s*\(", "high", "xss_document_write",
     "document.write can inject unsanitized markup.",
     "Build DOM nodes and set textContent instead."),
    (r"\beval\s*\(", "high", "code_eval",
     "eval executes arbitrary code.",
     "Remove eval; parse data with JSON.parse."),
    (r"dangerouslySetInnerHTML", "high", "xss_react",
     "dangerouslySetInnerHTML bypasses React escaping.",
     "Render text normally or sanitize with a vetted sanitizer."),
    (r"<script[^>]+src=['\"]http://", "high", "mixed_content",
     "Script loaded over plain http.",
     "Load scripts over https only."),
    (r"target=['\"]_blank['\"](?![^>]*rel=)", "medium", "tabnabbing",
     "target _blank without rel noopener.",
     "Add rel=\"noopener noreferrer\"."),
    (r"<form[^>]*method=['\"]get['\"][^>]*>[\s\S]{0,400}type=['\"]password",
     "high", "password_in_get_form",
     "Password field inside a GET form leaks into the URL.",
     "Use POST for credential forms."),
    (r"(?i)autocomplete=['\"]off['\"][^>]*type=['\"]password|"
     r"type=['\"]password['\"][^>]*autocomplete=['\"]off",
     "low", "password_autocomplete",
     "Password field disables autocomplete.",
     "Allow password managers with autocomplete current-password."),
    (r"urlopen\([^)]*timeout\s*=\s*None|requests\.\w+\([^)]*\)\s*$",
     "low", "dependency_risk",
     "Outbound request without a clear timeout can hang workers.",
     "Set an explicit timeout on every outbound request."),
]


def security_scan(artifacts: dict) -> dict:
    """Scan generated artifact texts. Local files only, no network."""
    findings = []
    for name, text in (artifacts or {}).items():
        body = text or ""
        for lineno, line in enumerate(body.splitlines(), start=1):
            for pattern, severity, check, message, fix in SECURITY_PATTERNS:
                if re.search(pattern, line):
                    findings.append({
                        "check": check, "severity": severity,
                        "message": message, "fix": fix,
                        "source": name, "line": lineno,
                        "evidence": line.strip()[:160],
                    })
        if name.endswith(".html"):
            if "<form" in body and "csrf" not in body.lower():
                findings.append({
                    "check": "form_csrf_guidance", "severity": "low",
                    "message": "Form present with no CSRF token marker. "
                               "Static preview only; a real backend "
                               "must add CSRF protection.",
                    "fix": "Add CSRF tokens when wiring a backend.",
                    "source": name, "line": 0, "evidence": "<form",
                })
            lowered = body.lower()
            missing_headers = []
            if "content-security-policy" not in lowered:
                missing_headers.append("Content-Security-Policy")
            if "x-content-type-options" not in lowered:
                missing_headers.append("X-Content-Type-Options")
            if "referrer" not in lowered:
                missing_headers.append("Referrer-Policy")
            if missing_headers:
                findings.append({
                    "check": "security_headers_guidance",
                    "severity": "low",
                    "message": "Page is missing security header "
                               "guidance for: "
                               + ", ".join(missing_headers) + ".",
                    "fix": "Add meta guidance in the page and the "
                           "real headers at the hosting layer.",
                    "source": name, "line": 0,
                    "evidence": "missing: " + ", ".join(missing_headers),
                })
    critical = [f for f in findings if f["severity"] == "critical"]
    return {
        "findings": findings,
        "critical": len(critical),
        "decision": "block" if critical else "pass",
        "scope": "Generated artifacts and local preview only. No "
                 "external site was scanned, probed, or exploited. "
                 "Scanning any external site requires explicit "
                 "owner approval and is out of scope here.",
        "method": "Strix pattern, bounded: prove findings with "
                  "evidence lines from our own output.",
    }
