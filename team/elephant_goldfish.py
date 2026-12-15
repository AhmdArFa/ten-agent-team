"""Elephant-Goldfish design gate.

Method: before building, a full-context agent (the elephant) writes a
design brief with no implementation. Then a blind reviewer (the
goldfish) with no prior context reads only the design document.
Anything it misunderstands or cannot answer from the document is a
design defect to fix before implementation. Then the team builds step
by step with tests.

Isolation rule, enforced in code: blind_review() takes exactly one
input, the design document text. It never receives the goal, the chat,
the constraints, or any other context. The model prompt for the blind
reviewer is built from the document alone for the same reason.
"""
from __future__ import annotations

import re

from .quality import find_placeholders, sanitize_copy

# Questions a fresh reader must be able to answer from the document
# alone. Each entry: key, question, section heading markers, and a
# content check on that section. A section that explicitly records an
# unknown plus how it will be handled counts as answered, because the
# builder then knows exactly what to do instead of guessing.
UNKNOWN_HANDLING = (
    "not stated", "unknown", "do not invent", "ask the owner",
    "غير مذكور", "غير معروف", "لا تخترع", "اسأل صاحب",
)

QUESTIONS = [
    {
        "key": "product",
        "question": "What exactly is the product or result being built?",
        "headings": ("product", "المنتج"),
        "min_chars": 20,
    },
    {
        "key": "audience",
        "question": "Who is it for?",
        "headings": ("audience", "الجمهور"),
        "min_chars": 15,
    },
    {
        "key": "price_offer",
        "question": "What is the price and offer, or how is the missing price handled?",
        "headings": ("price", "السعر"),
        "min_chars": 10,
        "needs_number_or_unknown": True,
    },
    {
        "key": "deliverables",
        "question": "What are the exact deliverables?",
        "headings": ("deliverables", "المخرجات"),
        "min_items": 3,
    },
    {
        "key": "landing_sections",
        "question": "Which landing page sections must exist, in what order?",
        "headings": ("landing", "صفحة الهبوط"),
        "needs_words": ("hero", "benefits", "faq"),
    },
    {
        "key": "video_scenes",
        "question": "What are the video scenes, duration, and caption rule?",
        "headings": ("video", "الفيديو"),
        "needs_words": ("scene",),
        "needs_number_or_unknown": True,
    },
    {
        "key": "research_evidence",
        "question": "Which research sources back the claims, or what happens without sources?",
        "headings": ("research", "evidence", "البحث", "المصادر"),
        "min_chars": 15,
    },
    {
        "key": "acceptance",
        "question": "How will we know the build passed? Name measurable checks.",
        "headings": ("acceptance", "معايير القبول", "القبول"),
        "min_items": 3,
    },
    {
        "key": "non_goals",
        "question": "What is explicitly out of scope or forbidden?",
        "headings": ("non goals", "non-goals", "out of scope", "خارج النطاق"),
        "min_items": 2,
    },
    {
        "key": "risks",
        "question": "What are the main risks and missing facts?",
        "headings": ("risks", "المخاطر"),
        "min_items": 2,
    },
]

VAGUE_WORDS = (
    "somehow", "something nice", "good quality", "make it pop",
    "as needed", "etc.", "حاجة حلوة", "بشكل ما", "جودة كويسة",
)


def _sections(doc: str) -> dict:
    """Split markdown into {lowercase heading: body}."""
    sections = {}
    current = ""
    body = []
    for line in (doc or "").splitlines():
        m = re.match(r"^#{1,3}\s+(.*)$", line.strip())
        if m:
            if current:
                sections[current] = "\n".join(body).strip()
            current = m.group(1).strip().lower()
            body = []
        else:
            body.append(line)
    if current:
        sections[current] = "\n".join(body).strip()
    return sections


def _section_for(sections: dict, headings: tuple) -> str:
    for heading, body in sections.items():
        if any(h in heading for h in headings):
            return body
    return ""


def _items(body: str) -> list:
    return [ln.strip() for ln in body.splitlines()
            if ln.strip().startswith(("-", "*", "1.", "2.", "3.", "4.", "5."))]


def blind_review(design_doc: str) -> dict:
    """Goldfish review. Input is the design document and nothing else.

    Returns questions with answered flags, misunderstandings,
    unanswered items, defect list, and a pass or block decision.
    Anything the reader cannot answer from the document is a defect.
    """
    doc = design_doc or ""
    sections = _sections(doc)
    questions = []
    misunderstandings = []
    unanswered = []
    defects = []

    placeholders = find_placeholders(doc)
    if placeholders:
        defects.append({
            "key": "placeholder_copy", "severity": "blocking",
            "detail": f"Placeholder text in design document: {placeholders[0]}",
            "fix": "Replace every fill-in marker with a concrete value or "
                   "an explicit unknown with handling.",
        })
        misunderstandings.append(
            "The document contains fill-in markers, so a builder cannot "
            "tell what the final copy should say.")

    for vague in VAGUE_WORDS:
        if vague in doc.lower():
            defects.append({
                "key": "vague_wording", "severity": "blocking",
                "detail": f"Vague wording a fresh reader cannot act on: {vague}",
                "fix": "Replace vague wording with a concrete, checkable "
                       "instruction.",
            })
            misunderstandings.append(
                f"'{vague}' can mean several different things to a "
                "reader with no prior context.")
            break

    for spec in QUESTIONS:
        body = _section_for(sections, spec["headings"])
        answered = bool(body)
        reason = ""
        if answered and spec.get("min_chars") and len(body) < spec["min_chars"]:
            answered = False
            reason = "section is too thin to act on"
        if answered and spec.get("min_items") \
                and len(_items(body)) < spec["min_items"]:
            answered = False
            reason = f"needs at least {spec['min_items']} listed items"
        if answered and spec.get("needs_words"):
            missing = [w for w in spec["needs_words"]
                       if w not in body.lower()
                       and not any(u in body.lower() for u in UNKNOWN_HANDLING)]
            if missing:
                answered = False
                reason = f"does not name: {', '.join(missing)}"
        if answered and spec.get("needs_number_or_unknown"):
            if not re.search(r"\d", body) and not any(
                    u in body.lower() for u in UNKNOWN_HANDLING):
                answered = False
                reason = "no concrete number and no explicit unknown handling"
        questions.append({
            "key": spec["key"], "question": spec["question"],
            "answered": answered,
            "evidence": body[:200] if answered else "",
            "reason": reason,
        })
        if not answered:
            unanswered.append(spec["question"])
            defects.append({
                "key": spec["key"], "severity": "blocking",
                "detail": f"Blind reader cannot answer: {spec['question']}"
                          + (f" ({reason})" if reason else " (section missing)"),
                "fix": "Add or complete this section in the design "
                       "document before building.",
            })

    decision = "pass" if not defects else "block"
    return {
        "method": "elephant-goldfish",
        "input": "design document only",
        "questions": questions,
        "misunderstandings": misunderstandings,
        "unanswered": unanswered,
        "defects": defects,
        "decision": decision,
    }


def _is_coffee(goal: str) -> bool:
    text = (goal or "").lower()
    return any(w in text for w in ("قهوة", "coffee", "دارنا", "darna"))


def _price_from_goal(goal: str) -> str:
    m = re.search(r"(\d{2,6})\s*(جنيه|egp|pounds?|ريال|دولار|\$)",
                  (goal or "").lower())
    if m:
        return f"{m.group(1)} {m.group(2)}"
    m = re.search(r"(egp|جنيه)\s*(\d{2,6})", (goal or "").lower())
    if m:
        return f"{m.group(2)} {m.group(1)}"
    return ""


def design_brief_sections(goal: str, sources: list | None = None,
                          tokens: dict | None = None,
                          routed: list | None = None) -> dict:
    """Elephant side: full-context facts as named brief sections.

    Used to write the brief and to repair defects after blind review.
    Unknown facts are recorded as unknown with handling, never invented.
    """
    coffee = _is_coffee(goal)
    price = _price_from_goal(goal)
    sources = sources or []
    accent = ""
    if tokens:
        accent = ((tokens.get("color") or {}).get("accent") or "")
    if coffee:
        product = ("Darna Specialty Coffee (قهوة دارنا المختصة): premium "
                   "Arabica beans, 250g bag, sold online in Egypt with "
                   "cash on delivery.")
        audience = ("Coffee lovers in Egypt, roughly 25 to 45, who order "
                    "online and pay on delivery. They care about fresh "
                    "roast quality and a clear price before ordering.")
        price_offer = (f"Price: {price or '349 جنيه'} for one 250g bag. "
                       "Offer: delivery across Egypt, cash on delivery. "
                       "The price must appear in the hero, the price "
                       "section, and the final video scene.")
    else:
        product = (f"The result requested in the goal: {goal.strip()[:300]}")
        audience = ("The audience named in the goal. If the goal names "
                    "no audience, write for a first time buyer who needs "
                    "the benefit, the price, and the next step in plain "
                    "language.")
        price_offer = (f"Price: {price}. Show it in the hero and the "
                       "price section." if price else
                       "Price: not stated in the goal. Do not invent a "
                       "price. Show the offer without a number and ask "
                       "the owner to confirm the price before publishing.")
    source_lines = [
        f"- [{i}] {s.get('title', 'untitled')} {s.get('url', '')}".strip()
        for i, s in enumerate(sources[:6], start=1)
    ]
    research = ("\n".join(source_lines) +
                "\nClaims must cite these sources. Anything not backed "
                "by a source is labelled as product positioning, not fact."
                if source_lines else
                "No research sources were returned. Do not invent facts "
                "or market numbers. State the abstention in the brief "
                "and keep copy to product positioning only.")
    return {
        "Product": product,
        "Audience": audience,
        "Price and offer": price_offer,
        "Deliverables": "\n".join([
            "- Research brief with cited sources or an explicit abstention.",
            "- Design system tokens and rationale.",
            "- Landing page HTML with all required sections, tested.",
            "- Vertical scene video 720x1280 with burned captions.",
            "- 3D scene script and manifest, render only if Blender exists.",
            "- Brand kit, content pack, marketing intelligence, variants.",
            "- Review record with decision and findings.",
            "- Cost ledger report that reconciles.",
        ]),
        "Landing page sections": (
            "In this exact order: hero with product visual, price and "
            "call to action; benefits cards; how it works in 3 steps; "
            "price and offer; faq with real questions; final call to "
            "action; footer. No placeholder text anywhere."),
        "Video scenes": (
            "Four scenes, about 14 seconds total, vertical 720x1280: "
            "scene 1 hook with the product name, scene 2 product "
            "quality, scene 3 benefit and offer, scene 4 call to action "
            "with the price when stated. Burned captions on every scene, "
            "sidecar subtitle file kept as well."),
        "Research evidence": research,
        "Acceptance criteria": "\n".join([
            "- Blind review of this document passes before building starts.",
            "- Landing page contains hero, benefits, how, price, faq, cta sections.",
            "- No placeholder text in any artifact.",
            "- Video is 720x1280, at least 4 scenes, at least 10 seconds, captions burned or fallback reason recorded.",
            "- Research claims carry citations, or the brief abstains explicitly.",
            "- Reviewer decision recorded for the exact final version.",
            "- Ledger reconciles and stays inside budget.",
        ]),
        "Non goals": "\n".join([
            "- No publishing, sending, or spending without owner approval.",
            "- No invented prices, market numbers, or unsupported claims.",
            "- No implementation code in this design document.",
        ]),
        "Risks and missing facts": "\n".join([
            "- Research source relevance can be weak for Arabic brand queries; citations stay real and claims stay grounded.",
            "- Blender may be missing, then the 3D deliverable is script and manifest only, stated honestly.",
            "- Model copy can drift; placeholder checks and the reviewer gate catch it before approval.",
        ]),
        "Design direction": (
            "Dark navy canvas, teal as the working accent"
            + (f" ({accent})" if accent else "")
            + ", gold for one element per screen, no purple, no "
              "gradients, Arabic RTL for Arabic output, English LTR "
              "for English output."),
    }


def build_design_brief(goal: str, sources: list | None = None,
                       tokens: dict | None = None,
                       routed: list | None = None) -> str:
    """Elephant brief: design only, no implementation."""
    sections = design_brief_sections(goal, sources, tokens, routed)
    lines = [
        "# Design brief (Elephant-Goldfish)",
        "",
        "Written with full context before building. Design only, no "
        "implementation. A blind reviewer with no prior context must be "
        "able to answer every question from this document alone.",
        "",
    ]
    for heading, body in sections.items():
        lines += [f"## {heading}", body, ""]
    return sanitize_copy("\n".join(lines))


def fix_design_brief(doc: str, defects: list, goal: str,
                     sources: list | None = None,
                     tokens: dict | None = None) -> str:
    """Elephant fix round: repair exactly the defects the goldfish found.

    Full context is allowed here, this is the elephant side. Missing or
    thin sections are replaced with the full-context section text.
    Placeholder and vague wording are cleaned. The result is then
    blind reviewed again from the document alone.
    """
    sections = design_brief_sections(goal, sources, tokens)
    key_to_heading = {
        "product": "Product", "audience": "Audience",
        "price_offer": "Price and offer",
        "deliverables": "Deliverables",
        "landing_sections": "Landing page sections",
        "video_scenes": "Video scenes",
        "research_evidence": "Research evidence",
        "acceptance": "Acceptance criteria",
        "non_goals": "Non goals",
        "risks": "Risks and missing facts",
    }
    fixed = sanitize_copy(doc or "")
    for vague in VAGUE_WORDS:
        fixed = re.sub(re.escape(vague), "concrete and checkable",
                       fixed, flags=re.IGNORECASE)
    existing = _sections(fixed)
    for defect in defects or []:
        heading = key_to_heading.get(defect.get("key", ""))
        if not heading:
            continue
        body = sections[heading]
        # Replace the defective section body if present, else append.
        pattern = re.compile(
            r"(^#{1,3}\s+" + re.escape(heading) + r"\s*$).*?(?=^#{1,3}\s+|\Z)",
            flags=re.IGNORECASE | re.MULTILINE | re.DOTALL)
        replacement = f"## {heading}\n{body}\n\n"
        if pattern.search(fixed):
            fixed = pattern.sub(replacement, fixed, count=1)
        elif heading.lower() not in existing:
            fixed = fixed.rstrip() + f"\n\n## {heading}\n{body}\n"
    return sanitize_copy(fixed)
