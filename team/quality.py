from __future__ import annotations

import re
from html.parser import HTMLParser

# Design and UI quality checks, implemented originally from the public
# patterns behind design system skills (tokens, contrast, type and
# spacing scales) and interface critique skills (heading hierarchy,
# labels, alt text, direction). No code copied from those repositories.
# Every finding is concrete: check, severity, detail, fix.

_HEX = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")

# Placeholder copy must never reach a user. Small local models love
# fill-in markers such as [أدخل اسم المنتج هنا] or [Your product name].
# Defense in depth: prompts forbid them, this sanitizer cleans them in
# code, and the landing check blocks approval if any survive.
NO_PLACEHOLDER_RULE = (
    "Never output placeholder text: no bracketed fill-ins like "
    "[product name] or [أدخل اسم المنتج هنا], no TODO, no TBD, no "
    "lorem ipsum, and no instructions telling the reader to fill "
    "anything in. If a name is unknown, invent a clear generic name "
    "from the goal or use a natural generic phrase. Write final copy "
    "that can ship as is.")

_FILL_IN_WORDS = (
    r"أدخل|ادخل|اكتب|ضع|اسم المنتج|اسم الشركة|هنا|insert|enter|"
    r"your|product name|company name|here|placeholder|todo|tbd|"
    r"lorem|xxx|name goes")
_PLACEHOLDER_PATTERNS = (
    # Bracketed or braced fill-ins mentioning a fill-in word.
    re.compile(r"[\[{][^\]}\n:;]{0,80}?(?:" + _FILL_IN_WORDS +
               r")[^\]}\n:;]{0,80}?[\]}]", re.IGNORECASE),
    # Bracketed Arabic phrase: citations like [S1] never contain Arabic.
    re.compile(r"\[[^\]\n]*[\u0600-\u06ff][^\]\n]*\]"),
    # Bracketed multi-word English phrase, e.g. [Product Name Here].
    re.compile(r"\[[A-Za-z][A-Za-z ]{2,60}\]"),
    re.compile(r"(?i)\b(?:todo|tbd|fixme|lorem ipsum|placeholder)\b"
               r"[:\s]*[^\n.!?]*"),
    re.compile(r"(?:أدخل|ادخل)\s+[^\n.!?،]{0,40}"),
    re.compile(r"اسم المنتج هنا|اسم الشركة هنا"),
    re.compile(r"(?i)\b(?:your product name|insert here|enter your|"
               r"product name here)\b[^\n.!?]*"),
)


def find_placeholders(text: str) -> list:
    """Return placeholder snippets found in text, in order, deduped."""
    found = []
    for pattern in _PLACEHOLDER_PATTERNS:
        for match in pattern.finditer(text or ""):
            snippet = match.group(0).strip()
            if snippet and snippet not in found:
                found.append(snippet)
    return found


META_COPY_PATTERNS = (
    re.compile(r"(?i)\b(?:launch bundle|launch package|research service|"
               r"design system|landing page|content pack|brand kit|"
               r"cost ledger|task graph|quality review)\b"),
    re.compile(r"حزمة إطلاق|حزمة الإطلاق|خدمة البحث|نظام تصميم|"
               r"نظام التصميم|صفحة هبوط|صفحة الهبوط|حزمة محتوى|"
               r"دفتر تكلفة|مراجعة جودة"),
    re.compile(r"(?i)\bfaq\b\s+(?:as|is)\s+(?:a\s+)?benefit"),
    re.compile(r"الأسئلة الشائعة\s+(?:ميزة|من المزايا)"),
)


def find_meta_copy(text: str) -> list:
    """Goal or process wording that must not leak into consumer copy."""
    found = []
    for pattern in META_COPY_PATTERNS:
        for match in pattern.finditer(text or ""):
            snippet = match.group(0).strip()
            if snippet and snippet not in found:
                found.append(snippet)
    return found


def sanitize_copy(text: str, generic: str = "") -> str:
    """Remove placeholder markers, keeping natural readable copy.

    Bracketed fill-ins become a generic phrase (منتجنا or our product,
    chosen from the surrounding language unless generic is given).
    TODO style fragments are dropped. Whitespace is tidied.
    """
    cleaned = text or ""
    if not generic:
        generic = ("منتجنا" if any("\u0600" <= ch <= "\u06ff"
                                   for ch in cleaned)
                   else "our product")
    for pattern in _PLACEHOLDER_PATTERNS[:3]:
        cleaned = pattern.sub(generic, cleaned)
    for pattern in _PLACEHOLDER_PATTERNS[3:]:
        cleaned = pattern.sub("", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([.!?،,:;])", r"\1", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip(" \t\n-،,:;")


def _rgb(color: str):
    match = _HEX.search(color or "")
    if not match:
        return None
    value = match.group(0)[1:]
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return tuple(int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def relative_luminance(color: str):
    rgb = _rgb(color)
    if rgb is None:
        return None
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
              for c in rgb]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(foreground: str, background: str):
    """WCAG contrast ratio, or None when a color cannot be parsed."""
    lum_fg = relative_luminance(foreground)
    lum_bg = relative_luminance(background)
    if lum_fg is None or lum_bg is None:
        return None
    lighter, darker = max(lum_fg, lum_bg), min(lum_fg, lum_bg)
    return (lighter + 0.05) / (darker + 0.05)


def _finding(check, severity, detail, fix):
    return {"check": check, "severity": severity,
            "detail": detail, "fix": fix}


def _px(value) -> float | None:
    match = re.search(r"([\d.]+)px", str(value or ""))
    return float(match.group(1)) if match else None


# Foreground on background pairs that must stay readable, with the
# minimum WCAG ratio for each. Accent as a graphic or large element
# needs 3 to 1; accent colored text uses the accent_text token at 4.5.
_CONTRAST_PAIRS = (
    ("text", "canvas", 4.5), ("muted", "canvas", 4.5),
    ("text", "surface", 4.5), ("muted", "surface", 4.5),
    ("on_accent", "accent", 4.5), ("accent_text", "surface", 4.5),
    ("accent_text", "canvas", 4.5), ("accent", "canvas", 3.0),
)


def check_tokens(tokens: dict) -> list:
    """Accessibility and scale checks over Designer tokens."""
    findings = []
    colors = (tokens or {}).get("color") or {}
    for fg_key, bg_key, minimum in _CONTRAST_PAIRS:
        fg, bg = colors.get(fg_key), colors.get(bg_key)
        if not fg or not bg:
            findings.append(_finding(
                "token_missing", "high",
                f"Token pair {fg_key} on {bg_key} is missing a color.",
                f"Define both {fg_key} and {bg_key} color tokens."))
            continue
        ratio = contrast_ratio(fg, bg)
        if ratio is None:
            findings.append(_finding(
                "contrast_unparsed", "medium",
                f"Could not parse {fg_key} {fg} or {bg_key} {bg}.",
                "Use hex color tokens so contrast can be verified."))
        elif ratio < minimum:
            findings.append(_finding(
                "contrast", "high",
                f"{fg_key} {fg} on {bg_key} {bg} has contrast "
                f"{ratio:.2f} to 1, below the {minimum} minimum.",
                f"Darken or lighten {fg_key} until it reaches "
                f"{minimum} to 1 on {bg_key}."))
    for key, value in colors.items():
        if str(value).lower() in ("#800080", "#a855f7", "#9333ea",
                                  "#7c3aed", "#8b5cf6"):
            findings.append(_finding(
                "no_purple", "high",
                f"Token {key} is purple ({value}), which the design "
                "system forbids.",
                "Replace it with the accent token family."))
    space = (tokens or {}).get("space") or {}
    sizes = [_px(space.get(k)) for k in ("xs", "sm", "md", "lg", "xl")]
    if any(s is None for s in sizes):
        findings.append(_finding(
            "spacing_scale", "medium",
            "Spacing scale is missing one of xs, sm, md, lg, xl in px.",
            "Define the full spacing scale in px."))
    else:
        if sizes != sorted(sizes) or len(set(sizes)) != len(sizes):
            findings.append(_finding(
                "spacing_scale", "medium",
                f"Spacing scale {sizes} is not strictly increasing.",
                "Make each spacing step larger than the previous one."))
        off_grid = [s for s in sizes if s % 4 != 0]
        if off_grid:
            findings.append(_finding(
                "spacing_grid", "low",
                f"Spacing values {off_grid} are off the 4px grid.",
                "Snap spacing values to multiples of 4px."))
    font = (tokens or {}).get("font") or {}
    small, base, title = (_px(font.get("size_small")),
                          _px(font.get("size_base")),
                          _px(font.get("size_title")))
    if None in (small, base, title):
        findings.append(_finding(
            "type_scale", "medium",
            "Type scale is missing small, base, or title size in px.",
            "Define size_small, size_base, and size_title in px."))
    elif not (small < base < title):
        findings.append(_finding(
            "type_scale", "medium",
            f"Type scale small {small}px, base {base}px, title "
            f"{title}px is not increasing.",
            "Make small smaller than base and title larger than base."))
    elif base < 16:
        findings.append(_finding(
            "type_base_size", "medium",
            f"Base font size {base}px is below the 16px readability floor.",
            "Raise size_base to at least 16px."))
    if not findings:
        findings.append(_finding(
            "tokens", "info",
            "Contrast, spacing scale, and type scale all pass.",
            "None."))
    return findings


class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.html_attrs = {}
        self.title = ""
        self._in_title = False
        self.has_viewport = False
        self.headings = []          # (level, text)
        self._heading = None
        self.images = []            # attrs dicts
        self.controls = []          # (tag, attrs, text)
        self._control = None
        self.text_parts = []
        self.style_text = ""
        self.sections = []
        self.testimonial_attrs = []

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "html":
            self.html_attrs = attr
        elif tag == "title":
            self._in_title = True
        elif tag == "meta" and attr.get("name") == "viewport":
            self.has_viewport = True
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._heading = [int(tag[1]), ""]
        elif tag == "img":
            self.images.append(attr)
        elif tag in ("button", "a"):
            self._control = [tag, attr, ""]
        if attr.get("data-section"):
            self.sections.append(attr["data-section"])
            if attr["data-section"] == "testimonial":
                self.testimonial_attrs.append(attr)

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6") \
                and self._heading is not None:
            self.headings.append((self._heading[0],
                                  self._heading[1].strip()))
            self._heading = None
        elif tag in ("button", "a") and self._control is not None:
            self.controls.append((self._control[0], self._control[1],
                                  self._control[2].strip()))
            self._control = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._heading is not None:
            self._heading[1] += data
        if self._control is not None:
            self._control[2] += data
        self.text_parts.append(data)


def _css_rule(style: str, selector: str) -> dict:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", style or "")
    declarations = {}
    if match:
        for part in match.group(1).split(";"):
            if ":" in part:
                key, value = part.split(":", 1)
                declarations[key.strip().lower()] = value.strip()
    return declarations


def check_landing_html(html_text: str, tokens: dict | None = None) -> list:
    """Concrete UI checks on a landing page. Specific findings only."""
    findings = []
    parser = _PageParser()
    try:
        parser.feed(html_text or "")
    except Exception:  # noqa: BLE001, malformed HTML is itself a finding
        return [_finding("html_parse", "high",
                         "Landing HTML could not be parsed.",
                         "Fix the markup so it parses as HTML.")]
    style_match = re.search(r"<style[^>]*>(.*?)</style>", html_text or "",
                            re.DOTALL | re.IGNORECASE)
    style = style_match.group(1) if style_match else ""
    visible_text = " ".join(parser.text_parts)
    for snippet in find_placeholders(visible_text + " " + parser.title):
        findings.append(_finding(
            "placeholder_copy", "high",
            f"Placeholder text is visible on the page: \"{snippet[:80]}\".",
            "Replace it with final copy. If the name is unknown, use a "
            "clear generic name from the goal, never a fill-in marker."))
    # Consumer copy must sell the product, not describe the job that
    # produced the page. FAQ as a section heading is fine; FAQ sold
    # as a benefit, or launch bundle wording in the hero, is not.
    hero_and_benefits = visible_text
    for snippet in find_meta_copy(hero_and_benefits):
        findings.append(_finding(
            "meta_copy_leakage", "high",
            f"Goal or process wording leaked into consumer copy: "
            f"\"{snippet[:80]}\".",
            "Rewrite as a product benefit from the design brief. "
            "Never sell the launch bundle, research, design system, "
            "or landing page to the customer."))
    if "testimonial" in parser.sections:
        sample_labels = ("نموذج توضيحي", "مثال توضيحي",
                         "sample testimonial", "illustrative example")
        labelled = any(
            attr.get("data-testimonial-source") in ("sample", "user")
            for attr in parser.testimonial_attrs) or any(
                label in visible_text.lower()
                for label in sample_labels)
        if not labelled:
            findings.append(_finding(
                "unlabelled_testimonial", "high",
                "A testimonial is presented without a sample label "
                "or a user supplied source marker.",
                "Label it clearly as a sample, or remove it until "
                "the owner supplies a real testimonial."))
    arabic = any("\u0600" <= ch <= "\u06ff" for ch in visible_text)
    lang = (parser.html_attrs.get("lang") or "").lower()
    direction = (parser.html_attrs.get("dir") or "").lower()
    if not lang:
        findings.append(_finding(
            "html_lang", "medium", "The html element has no lang attribute.",
            "Set lang to the page language, for example lang=\"ar\"."))
    if arabic and direction != "rtl":
        findings.append(_finding(
            "rtl_direction", "high",
            "Page text is Arabic but the html element is not dir=\"rtl\".",
            "Set dir=\"rtl\" and lang=\"ar\" for Arabic pages."))
    if arabic and lang and not lang.startswith("ar"):
        findings.append(_finding(
            "html_lang", "medium",
            f"Page text is Arabic but lang is \"{lang}\".",
            "Set lang=\"ar\" so screen readers use Arabic rules."))
    if not parser.title.strip():
        findings.append(_finding(
            "page_title", "medium", "The page has no title text.",
            "Add a descriptive title element."))
    if not parser.has_viewport:
        findings.append(_finding(
            "viewport", "medium",
            "No viewport meta tag, so mobile layout will be wrong.",
            "Add the viewport meta tag with width=device-width."))
    h1_count = sum(1 for level, _ in parser.headings if level == 1)
    if h1_count == 0:
        findings.append(_finding(
            "heading_h1", "high", "The page has no h1 heading.",
            "Add exactly one h1 with the main headline."))
    elif h1_count > 1:
        findings.append(_finding(
            "heading_h1", "medium",
            f"The page has {h1_count} h1 headings.",
            "Keep one h1 and demote the rest to h2."))
    previous = 0
    for level, text in parser.headings:
        if previous and level > previous + 1:
            findings.append(_finding(
                "heading_order", "medium",
                f"Heading jumps from h{previous} to h{level} "
                f"(\"{text[:60]}\").",
                "Do not skip heading levels; insert the missing level "
                "or demote this heading."))
        if not text:
            findings.append(_finding(
                "heading_empty", "medium",
                f"An h{level} heading has no text.",
                "Give every heading visible text or remove it."))
        previous = level
    for image in parser.images:
        if "alt" not in image:
            findings.append(_finding(
                "img_alt", "high",
                f"Image {image.get('src', '(no src)')[:80]} has no alt "
                "attribute.",
                "Add alt text describing the image, or alt=\"\" only "
                "when it is purely decorative."))
    for tag, attrs, text in parser.controls:
        label = text or attrs.get("aria-label") or attrs.get("title") or ""
        if not label.strip():
            findings.append(_finding(
                "control_label", "high",
                f"A {tag} element has no visible text or aria-label.",
                "Give every button and link a clear accessible label."))
    for section in ("hero", "benefits", "how", "price", "faq", "cta"):
        if f'data-section="{section}"' not in (html_text or ""):
            findings.append(_finding(
                "landing_section", "high",
                f"Landing page is missing the {section} section.",
                f"Add a {section} section so the page reads like a "
                "real product page."))
    body = _css_rule(style, "body")
    button = _css_rule(style, "button")
    colors = (tokens or {}).get("color") or {}
    pairs = (
        ("body text", body.get("color") or colors.get("text"),
         body.get("background") or body.get("background-color")
         or colors.get("canvas")),
        ("button text", button.get("color") or colors.get("on_accent"),
         button.get("background") or button.get("background-color")
         or colors.get("accent")),
    )
    for label, fg, bg in pairs:
        if not fg or not bg:
            continue
        ratio = contrast_ratio(fg, bg)
        if ratio is not None and ratio < 4.5:
            findings.append(_finding(
                "contrast", "high",
                f"{label} {fg} on {bg} has contrast {ratio:.2f} to 1, "
                "below the 4.5 minimum.",
                "Adjust the colors until text reaches 4.5 to 1."))
    if not findings:
        findings.append(_finding(
            "landing_ui", "info",
            "Headings, labels, alt text, direction, and contrast pass.",
            "None."))
    return findings


def blocking(findings: list) -> list:
    """Findings that should block approval: high or critical severity."""
    return [f for f in findings
            if f.get("severity") in ("high", "critical")]
