from __future__ import annotations

import json
import re

from .content_studio import (content_skills_template, lint_content_pack,
                             repair_captions)
from .quality import (NO_PLACEHOLDER_RULE, find_meta_copy,
                      find_placeholders, sanitize_copy)

# AI features layer: brand kit, content pack, marketing intelligence,
# creative variants, quality score, next actions, localization.
# The model writes when connected; deterministic templates specific to
# the goal are the honest fallback and are labelled as template mode.
# Numbers, scores, and citations stay in code, never model invented.

COFFEE_AR = {
    "product": "قهوة دارنا المختصة",
    "names": ["دارنا", "دار القهوة", "مزاج دارنا"],
    "tagline": "طعم يصحيك على مزاجك",
    "voice": "دافئ، مصري، واثق من غير مبالغة",
    "audience": "عشاق القهوة في مصر من 25 ل 45 سنة، بيحبوا الجودة "
                "وبيطلبوا أونلاين ويدفعوا عند الاستلام",
    "price": "349 جنيه لعبوة 250 جرام",
}
COFFEE_EN = {
    "product": "Darna Specialty Coffee",
    "names": ["Darna", "Darna Coffee House", "Darna Mood"],
    "tagline": "A cup that wakes you up your way",
    "voice": "Warm, Egyptian, confident without hype",
    "audience": "Coffee lovers in Egypt aged 25 to 45 who value "
                "quality, order online, and pay on delivery",
    "price": "EGP 349 for a 250g bag",
}


def _is_coffee(goal: str) -> bool:
    return any(w in (goal or "").lower()
               for w in ("قهوة", "coffee", "دارنا", "darna"))


def _arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06ff" for ch in text or "")


def enhanced_brief(goal: str) -> dict:
    """Smart intake: rewrite a vague goal into a clear brief."""
    arabic = _arabic(goal)
    coffee = _is_coffee(goal)
    missing = []
    if not re.search(r"\d", goal or ""):
        missing.append("السعر أو الميزانية" if arabic
                       else "price or budget")
    if not any(w in (goal or "").lower() for w in
               ("مصر", "egypt", "جمهور", "audience", "عملاء", "customers")):
        missing.append("الجمهور المستهدف" if arabic else "target audience")
    if coffee and arabic:
        brief = ("إطلاق قهوة دارنا المختصة في مصر: بن عربي فاخر "
                 "250 جرام بسعر 349 جنيه، لعشاق القهوة اللي بيطلبوا "
                 "أونلاين. المطلوب بحث بمصادر، هوية وتصميم، صفحة "
                 "هبوط بسعر وأسئلة شائعة، فيديو عمودي بمشاهد، "
                 "محتوى سوشيال، ومراجعة جودة قبل أي نشر.")
    elif coffee:
        brief = ("Launch Darna Specialty Coffee in Egypt: premium "
                 "Arabica, 250g at EGP 349, for coffee lovers who "
                 "order online. Deliver cited research, brand and "
                 "design, a landing page with price and FAQ, a scene "
                 "based vertical video, social content, and a quality "
                 "review before any publishing.")
    else:
        brief = (f"هدف واضح قابل للتنفيذ: {goal.strip()} "
                 "مع بحث بمصادر، تصميم، صفحة هبوط، فيديو، محتوى، "
                 "ومراجعة جودة قبل أي نشر."
                 if arabic else
                 f"A clear executable brief: {goal.strip()} with cited "
                 "research, design, landing page, video, content, and "
                 "a quality review before any publishing.")
    questions = []
    if missing:
        questions = [
            (f"إيه {item}؟" if arabic else f"What is the {item}?")
            for item in missing]
    improvements = (["حدد السعر والجمهور في الهدف عشان النتيجة تبقى أدق",
                     "اذكر قناة البيع: موقع، واتساب، أو متجر"]
                    if arabic else
                    ["State price and audience in the goal for sharper "
                     "output",
                     "Name the sales channel: site, WhatsApp, or store"])
    return {"brief": brief, "clarifying_questions": questions,
            "suggested_improvements": improvements,
            "missing_info": missing}


def _template_pack(goal: str, sources: list, tokens: dict | None,
                   localize_to: str = "") -> dict:
    arabic = _arabic(goal)
    coffee = _is_coffee(goal)
    base = COFFEE_AR if (coffee and arabic) else COFFEE_EN if coffee else None
    product = base["product"] if base else (
        "منتجنا" if arabic else "Our product")
    tagline = base["tagline"] if base else (
        "جودة واضحة من أول مرة" if arabic
        else "Clear quality from day one")
    colors = (tokens or {}).get("color") or {}
    palette = {k: colors.get(k) for k in
               ("canvas", "surface", "accent", "accent_text", "text")
               if colors.get(k)} or {"canvas": "#0a1628",
                                     "accent": "#0e7c7b",
                                     "text": "#f2f6fb"}
    citations = [f"[S{i}] {s.get('title', '')} {s.get('url', '')}"
                 for i, s in enumerate(sources or [], start=1)]
    if arabic:
        brand = {
            "name_options": base["names"] if base else [product],
            "recommended_name": product,
            "tagline": tagline,
            "voice": base["voice"] if base else "واضح، واثق، قريب من العميل",
            "palette": palette,
            "palette_rationale": "خلفية غامقة هادية ولون عامل واحد "
                                 "بيبرز السعر وزرار الطلب من غير زحمة.",
            "typography": "عناوين عريضة واضحة ونص أساسي 16px على الأقل "
                          "لقراءة مريحة على الموبايل.",
            "logo_direction": "حرف أول كبير داخل شكل عبوة بسيط، "
                              "من غير تفاصيل صغيرة تضيع في الحجم الصغير.",
        }
        captions = {
            "instagram": f"{product} وصلت. {tagline}. اطلب دلوقتي "
                         "وادفع عند الاستلام.",
            "facebook": f"لو بتحب القهوة بجد، جرب {product}. "
                        "تحميص طازج وتوصيل لباب بيتك في مصر.",
            "linkedin": f"إطلاق {product}: جودة مختصة بسعر واضح "
                        "وتجربة طلب بسيطة للعميل المصري.",
            "x": f"{product}. {tagline}. اطلب دلوقتي.",
        }
        hashtags = ["#قهوة_مختصة", "#قهوة", "#مصر", "#دارنا",
                    "#specialtycoffee"]
        hooks = ["أول رشفة هتقولك الفرق", "قهوتك وصلت لحد بابك",
                 "تحميص طازج مش مخزون قديم"]
        calendar = [
            {"day": day, "post": post} for day, post in enumerate([
                "إعلان الإطلاق مع صورة العبوة والسعر",
                "فيديو المشاهد القصير مع سؤال للجمهور",
                "طريقة تحضير تركي في البيت خطوة بخطوة",
                "رأي أول عميل وتجربته",
                "الفرق بين البن المختص والتجاري",
                "عرض نهاية الأسبوع وتذكير بالدفع عند الاستلام",
                "أسئلة شائعة وإجابات سريعة",
            ], start=1)]
        marketing = {
            "positioning": f"{product} هي الاختيار المصري الواضح "
                           "لقهوة مختصة بسعر معلن وتوصيل سهل.",
            "personas": [
                {"name": "محب القهوة الصباحية",
                 "need": "طعم ثابت كل يوم من غير ما يخرج من البيت"},
                {"name": "اللي بيشتغل من البيت",
                 "need": "قهوة جودة تساعده يركز، طلب سريع ودفع عند الاستلام"},
            ],
            "competitor_angles": [
                "منافسين بيبيعوا من غير سعر واضح، إحنا سعرنا معلن",
                "منافسين بيركزوا على الاستيراد، إحنا بنركز على الطزاجة "
                "والتحميص في دفعات صغيرة",
            ],
            "pricing_suggestion": "اقتراح: خلي 349 جنيه سعر الإطلاق، "
                                  "وجرب عبوتين بسعر خاص لرفع قيمة الطلب. "
                                  "ده اقتراح مش قرار.",
            "seo_title": f"{product} | بن عربي فاخر 250 جرام في مصر",
            "seo_meta": f"اطلب {product}، بن عربي فاخر محمص طازج، "
                        "عبوة 250 جرام بسعر 349 جنيه وتوصيل داخل مصر "
                        "والدفع عند الاستلام.",
            "keywords": ["قهوة مختصة", "بن عربي", "قهوة مصر",
                         "شراء قهوة أونلاين", "دارنا"],
            "citations": citations,
        }
        variants = {
            "headlines": [f"{product}، طعم يصحيك على مزاجك",
                          "قهوة مختصة توصل لباب بيتك",
                          "أول رشفة هتقولك الفرق"],
            "video_hooks": hooks,
            "ctas": ["اطلب دلوقتي", "جربها النهاردة", "ادفع عند الاستلام"],
            "recommended": "العنوان الأول، لأنه بيجمع اسم المنتج "
                           "والفايدة في سطر واحد.",
        }
        next_actions = ["راجع الصفحة والفيديو بعينك قبل أي نشر",
                        "أكد سعر التوصيل لكل محافظة",
                        "جهز رقم واتساب لاستقبال الطلبات",
                        "انشر أول بوست من خطة المحتوى بعد موافقتك"]
        risks = ["السعر والتوصيل محتاجين تأكيد منك قبل البيع الفعلي",
                 "مفيش نشر أو إرسال لأي عميل من غير موافقتك الصريحة"]
    else:
        brand = {
            "name_options": base["names"] if base else [product],
            "recommended_name": product,
            "tagline": tagline,
            "voice": base["voice"] if base else "Clear, confident, close",
            "palette": palette,
            "palette_rationale": "A calm dark canvas with one working "
                                 "accent so price and order actions stand "
                                 "out without clutter.",
            "typography": "Bold clear headings with at least 16px body "
                          "text for comfortable mobile reading.",
            "logo_direction": "A large initial inside a simple pack "
                              "shape, no small detail that vanishes at "
                              "small sizes.",
        }
        captions = {
            "instagram": f"{product} is here. {tagline}. Order now, "
                         "cash on delivery.",
            "facebook": f"If you love real coffee, try {product}. "
                        "Fresh roast delivered across Egypt.",
            "linkedin": f"Launching {product}: specialty quality, a "
                        "clear price, and a simple ordering experience "
                        "for Egyptian customers.",
            "x": f"{product}. {tagline}. Order now.",
        }
        hashtags = ["#specialtycoffee", "#coffee", "#egypt", "#darna"]
        hooks = ["The first sip tells the difference",
                 "Your coffee, delivered to your door",
                 "Fresh roast, never stale stock"]
        calendar = [
            {"day": day, "post": post} for day, post in enumerate([
                "Launch announcement with pack photo and price",
                "Short scene video with a question for the audience",
                "Turkish brewing at home, step by step",
                "First customer story",
                "Specialty versus commercial beans",
                "Weekend offer and cash on delivery reminder",
                "FAQ answers in one post",
            ], start=1)]
        marketing = {
            "positioning": f"{product} is the clear Egyptian choice "
                           "for specialty coffee with an announced "
                           "price and easy delivery.",
            "personas": [
                {"name": "Morning coffee lover",
                 "need": "A consistent cup every day without leaving home"},
                {"name": "Remote worker",
                 "need": "Quality coffee for focus, fast ordering, "
                         "cash on delivery"},
            ],
            "competitor_angles": [
                "Competitors hide prices, ours is announced",
                "Competitors push imports, we push freshness and "
                "small batch roasting",
            ],
            "pricing_suggestion": "Suggestion: keep EGP 349 as the "
                                  "launch price and test a two bag "
                                  "bundle. This is a suggestion, not "
                                  "a decision.",
            "seo_title": f"{product} | Premium Arabica 250g in Egypt",
            "seo_meta": f"Order {product}, fresh roasted premium "
                        "Arabica, 250g for EGP 349 with delivery "
                        "across Egypt and cash on delivery.",
            "keywords": ["specialty coffee", "arabica beans",
                         "coffee egypt", "buy coffee online", "darna"],
            "citations": citations,
        }
        variants = {
            "headlines": [f"{product}, roasted for your morning",
                          "Specialty coffee delivered to your door",
                          "The first sip tells the difference"],
            "video_hooks": hooks,
            "ctas": ["Order now", "Try it today", "Cash on delivery"],
            "recommended": "The first headline, because it carries "
                           "the product name and the benefit in one line.",
        }
        next_actions = ["Review the page and video yourself before "
                        "any publishing",
                        "Confirm delivery fees per governorate",
                        "Prepare a WhatsApp number for orders",
                        "Publish the first content post after your approval"]
        risks = ["Price and delivery need your confirmation before "
                 "real selling",
                 "Nothing publishes or sends without your explicit "
                 "approval"]
    pack = {
        "product": product,
        "intake": enhanced_brief(goal),
        "brand_kit": brand,
        "content_pack": {"captions": captions, "hashtags": hashtags,
                         "hooks": hooks, "calendar_7_days": calendar},
        "marketing_intelligence": marketing,
        "variants": variants,
        "next_actions": next_actions,
        "risks": risks,
    }
    pack["content_skills"] = content_skills_template(
        goal, product, tagline, hooks, marketing)
    pack["caption_lint"] = lint_content_pack(captions, hashtags)
    if localize_to in ("ar", "en"):
        pack["localized_content_pack"] = _localized(pack, localize_to)
    return pack


def _localized(pack: dict, target: str) -> dict:
    """Deterministic localization of the content pack structure.

    With a model connected the caller replaces this with model
    translation. Template localization keeps the same fields and
    labels the language honestly.
    """
    captions = pack["content_pack"]["captions"]
    if target == "en":
        return {"language": "en",
                "captions": {k: sanitize_copy(v) for k, v in captions.items()},
                "note": "Template localization. Connect a model for "
                        "full translation."}
    return {"language": "ar",
            "captions": {k: sanitize_copy(v) for k, v in captions.items()},
            "note": "تعريب قالب. وصل موديل لترجمة كاملة."}


def quality_score(checks: dict) -> dict:
    """Rubric score in code. Each item is earned, never invented.

    Blocking defects deduct from the earned total and cap the score
    below 100, so a run with failing caption lint, a reviewer block,
    duplicate variants, meta copy leakage, or video captions in the
    wrong language can never present as a perfect score.
    """
    checks = checks or {}
    rubric = {
        "research_citations": 20,
        "landing_sections": 20,
        "no_placeholders": 15,
        "video_scenes": 15,
        "specific_copy": 15,
        "brand_and_content": 15,
    }
    deductions = {
        "caption_lint_pass": 20,
        "reviewer_approved": 20,
        "variants_distinct": 10,
        "meta_copy_free": 15,
        "video_caption_language": 15,
    }
    breakdown = {}
    total = 0
    for key, points in rubric.items():
        earned = points if checks.get(key) else 0
        breakdown[key] = {"earned": earned, "max": points}
        total += earned
    blocking_failures = []
    deducted = 0
    for key, points in deductions.items():
        if key in checks and not checks.get(key):
            blocking_failures.append(key)
            deducted += points
            breakdown[key] = {"earned": -points, "max": 0,
                              "deduction": points}
    score = max(0, total - deducted)
    if blocking_failures:
        score = min(score, 99)
    return {"score": score, "max": sum(rubric.values()),
            "breakdown": breakdown,
            "blocking_failures": blocking_failures}


def _distinct_variants(values: list, fallback: list,
                       minimum: int = 3) -> list:
    """Deduplicate variants and repair from template fallbacks."""
    out = []
    seen = set()
    for value in list(values or []) + list(fallback or []):
        text = sanitize_copy(str(value or "")).strip()
        key = re.sub(r"\s+", " ", text.lower())
        if text and key not in seen and not find_meta_copy(text):
            seen.add(key)
            out.append(text)
        if len(out) >= minimum:
            break
    return out


def build_ai_features(ctx, agent_name: str, goal: str, sources: list,
                      tokens: dict | None, localize_to: str = "",
                      quality_checks: dict | None = None) -> dict:
    """Model written when connected, template pack otherwise."""
    pack = _template_pack(goal, sources, tokens, localize_to)
    template_variants = {
        key: list(pack["variants"].get(key) or [])
        for key in ("headlines", "video_hooks", "ctas")}
    mode = "template"
    model_name = ""
    if ctx is not None:
        generated = ctx.generate(
            agent_name,
            f"Goal: {goal}\n"
            f"Research sources: {json.dumps([s.get('title') for s in sources or []], ensure_ascii=False)}\n\n"
            "Write a brand and content pack in the goal language. "
            "Reply with JSON only, exactly this shape: "
            '{"tagline": "short tagline", '
            '"instagram": "caption", "facebook": "caption", '
            '"linkedin": "caption", "x": "short post", '
            '"headlines": ["three headline variants"], '
            '"recommended": "which headline and why", '
            '"skill_script": ["five short script beats"], '
            '"skill_hook": "one hook", "skill_title": "video title", '
            '"skill_retention": ["three retention notes"], '
            '"skill_audit": ["three audit notes"], '
            '"skill_comment_reply": "one comment reply draft"}. '
            "Specific to this product and price if stated. "
            + NO_PLACEHOLDER_RULE,
            system="You are the brand and content writer of a ten "
                   "agent team. JSON only, final copy.",
            fallback="")
        if generated["mode"] == "model":
            match = re.search(r"\{.*\}", generated["text"], re.DOTALL)
            try:
                data = json.loads(match.group(0)) if match else {}
            except ValueError:
                data = {}
            clean = {}
            for key in ("tagline", "instagram", "facebook", "linkedin",
                        "x", "recommended"):
                value = sanitize_copy(str(data.get(key) or ""))
                if value and not find_placeholders(value):
                    clean[key] = value[:400]
            headlines = [sanitize_copy(str(h)) for h in
                         (data.get("headlines") or [])
                         if sanitize_copy(str(h))
                         and not find_placeholders(str(h))][:3]
            if clean or headlines:
                mode = "model"
                model_name = generated["model"]
                if clean.get("tagline"):
                    pack["brand_kit"]["tagline"] = clean["tagline"]
                for platform in ("instagram", "facebook", "linkedin", "x"):
                    if clean.get(platform):
                        pack["content_pack"]["captions"][platform] = \
                            clean[platform]
                if headlines:
                    pack["variants"]["headlines"] = headlines
                if clean.get("recommended"):
                    pack["variants"]["recommended"] = clean["recommended"]
                skills = pack["content_skills"]
                for key, field in (("skill_hook", "hook"),
                                   ("skill_title", "title"),
                                   ("skill_comment_reply",
                                    "comment_reply_draft")):
                    value = sanitize_copy(str(data.get(key) or ""))
                    if value and not find_placeholders(value):
                        skills[field] = value[:400]
                script = [sanitize_copy(str(item)) for item in
                          (data.get("skill_script") or [])
                          if sanitize_copy(str(item))
                          and not find_placeholders(str(item))][:5]
                if script:
                    beats = ["hook", "problem", "solution", "proof", "cta"]
                    skills["script"] = [
                        {"beat": beats[i] if i < len(beats) else "beat",
                         "line": line[:240]}
                        for i, line in enumerate(script)]
                for key, field in (("skill_retention", "retention_plan"),
                                   ("skill_audit", "audit")):
                    values = [sanitize_copy(str(item)) for item in
                              (data.get(key) or [])
                              if sanitize_copy(str(item))
                              and not find_placeholders(str(item))][:5]
                    if values:
                        skills[field] = values
                if localize_to in ("ar", "en"):
                    pack["localized_content_pack"] = _localized(
                        pack, localize_to)
    # Captions pass lint by construction: model copy that fails,
    # duplicates another platform, or misses a platform is repaired
    # deterministically, then linted again. The final verdict and
    # repaired platforms stay in the pack for the reviewer.
    captions, lint, repaired = repair_captions(
        pack["content_pack"]["captions"],
        pack["content_pack"]["hashtags"],
        pack["product"], pack["brand_kit"]["tagline"],
        _arabic(goal), coffee=_is_coffee(goal))
    pack["content_pack"]["captions"] = captions
    pack["caption_lint"] = lint
    pack["caption_repairs"] = repaired
    for key in ("headlines", "video_hooks", "ctas"):
        pack["variants"][key] = _distinct_variants(
            pack["variants"].get(key), template_variants[key])
    pack["mode"] = mode
    pack["model"] = model_name
    checks = dict(quality_checks or {})
    checks.setdefault("caption_lint_pass", lint["verdict"] == "pass")
    checks.setdefault("variants_distinct", all(
        len({re.sub(r"\s+", " ", str(v).lower())
             for v in pack["variants"][key]}) >= 3
        for key in ("headlines", "video_hooks", "ctas")))
    consumer_text = " ".join(
        list(captions.values()) + pack["variants"]["headlines"])
    checks.setdefault("meta_copy_free",
                      not find_meta_copy(consumer_text))
    pack["quality"] = quality_score(checks)
    pack["quality_checks"] = checks
    if localize_to in ("ar", "en"):
        pack["localized_content_pack"] = _localized(pack, localize_to)
    return pack


def pack_markdown(pack: dict) -> str:
    brand = pack["brand_kit"]
    content = pack["content_pack"]
    marketing = pack["marketing_intelligence"]
    lines = [
        f"# {pack['product']}",
        "",
        f"Mode: {pack.get('mode', 'template')}"
        + (f" ({pack['model']})" if pack.get("model") else ""),
        "",
        "## Brand kit",
        f"- Names: {', '.join(brand['name_options'])}",
        f"- Tagline: {brand['tagline']}",
        f"- Voice: {brand['voice']}",
        f"- Palette: {json.dumps(brand['palette'])}",
        f"- Palette rationale: {brand['palette_rationale']}",
        f"- Typography: {brand['typography']}",
        f"- Logo direction: {brand['logo_direction']}",
        "",
        "## Content pack",
    ]
    for platform, caption in content["captions"].items():
        lines.append(f"- {platform}: {caption}")
    lines.append(f"- Hashtags: {' '.join(content['hashtags'])}")
    lines.append("- Hooks: " + " | ".join(content["hooks"]))
    lines.append("")
    lines.append("### 7 day calendar")
    for item in content["calendar_7_days"]:
        lines.append(f"- Day {item['day']}: {item['post']}")
    skills = pack.get("content_skills") or {}
    if skills:
        lines += ["", "### Named content skills",
                  f"- Hook: {skills.get('hook', '')}",
                  f"- Title: {skills.get('title', '')}",
                  "- Script:"]
        lines += [f"  - {item.get('beat')}: {item.get('line')}"
                  for item in skills.get("script") or []]
        seo = skills.get("seo") or {}
        lines += [f"- SEO title: {seo.get('title', '')}",
                  f"- SEO meta: {seo.get('meta', '')}",
                  "- Chapters:"]
        lines += [f"  - {item.get('time')} {item.get('title')}"
                  for item in skills.get("chapters") or []]
        lines.append("- Retention plan:")
        lines += [f"  - {item}" for item in
                  skills.get("retention_plan") or []]
        lines.append("- Audit:")
        lines += [f"  - {item}" for item in skills.get("audit") or []]
        lines.append("- Comment reply draft: "
                     f"{skills.get('comment_reply_draft', '')}")
    lint = pack.get("caption_lint") or {}
    if lint:
        lines += ["", "### Caption lint",
                  f"- Overall verdict: {lint.get('verdict', '')}"]
        for platform, report in (lint.get("platforms") or {}).items():
            lines.append(f"- {platform}: {report.get('verdict')} "
                         f"({report.get('chars')} chars)")
            for finding in report.get("findings") or []:
                lines.append(f"  - {finding.get('rule')}: "
                             f"{finding.get('status')}, "
                             f"{finding.get('evidence')}")
    lines += [
        "",
        "## Marketing intelligence",
        f"- Positioning: {marketing['positioning']}",
        f"- Pricing suggestion: {marketing['pricing_suggestion']}",
        f"- SEO title: {marketing['seo_title']}",
        f"- SEO meta: {marketing['seo_meta']}",
        f"- Keywords: {', '.join(marketing['keywords'])}",
        "- Competitor angles:",
    ]
    lines += [f"  - {angle}" for angle in marketing["competitor_angles"]]
    lines.append("- Personas:")
    lines += [f"  - {p['name']}: {p['need']}"
              for p in marketing["personas"]]
    if marketing["citations"]:
        lines.append("- Citations:")
        lines += [f"  - {c}" for c in marketing["citations"]]
    lines += [
        "",
        "## Variants",
        "- Headlines: " + " | ".join(pack["variants"]["headlines"]),
        "- Video hooks: " + " | ".join(pack["variants"]["video_hooks"]),
        "- CTAs: " + " | ".join(pack["variants"]["ctas"]),
        f"- Recommended: {pack['variants']['recommended']}",
        "",
        "## Quality score",
        f"- {pack['quality']['score']} of {pack['quality']['max']}",
        "",
        "## Next actions",
    ]
    lines += [f"- {action}" for action in pack["next_actions"]]
    lines += ["", "## Risks and missing info"]
    lines += [f"- {risk}" for risk in pack["risks"]]
    lines += [f"- {item}" for item in pack["intake"]["missing_info"]]
    return "\n".join(lines) + "\n"
