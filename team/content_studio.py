from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

# Content studio layer, original implementation of patterns seen in
# public content team tooling: named pipelines, named content skills,
# measurable caption lint, original motion templates, and reference
# analysis of user supplied local video. No platform video is ever
# downloaded, no account is scraped, and no external asset is copied.

PIPELINES = {
    "product_launch": {
        "label_en": "Product launch",
        "label_ar": "إطلاق منتج",
        "goal_en": "Build a complete launch package for Darna specialty coffee: premium Arabica 250g at EGP 349 for coffee lovers in Egypt, cited research, design system, landing page with price and FAQ, scene based vertical video with captions, 3D coffee bag scene, content pack, review, and cost ledger",
        "goal_ar": "ابن حزمة إطلاق كاملة لقهوة دارنا المختصة: بن عربي فاخر 250 جرام بسعر 349 جنيه لعشاق القهوة في مصر، بحث بمصادر حقيقية، نظام تصميم، صفحة هبوط بسعر وأسئلة شائعة، فيديو عمودي بمشاهد وترجمة، مشهد ثلاثي الأبعاد لعبوة القهوة، حزمة محتوى، مراجعة، ودفتر تكلفة",
        "agents": ["project_manager", "researcher", "designer",
                   "video_editor", "artist_3d", "hands", "reviewer",
                   "supervisor", "remote", "accountant"],
        "outputs": ["research", "design", "landing", "video", "3d",
                    "content", "review", "ledger"],
        "quality_gates": ["blind_review", "placeholder_free",
                          "caption_lint", "security_check"],
    },
    "educational_reel": {
        "label_en": "Educational reel",
        "label_ar": "ريل تعليمي",
        "goal_en": "Make an educational vertical reel about choosing specialty coffee beans, with cited research, a script and hook, scene based video with captions, content skills, review, and cost ledger",
        "goal_ar": "اعمل ريل تعليمي عمودي عن اختيار بن القهوة المختصة، بحث بمصادر، سكربت وهوك، فيديو بمشاهد وترجمة، مهارات محتوى، مراجعة، ودفتر تكلفة",
        "agents": ["project_manager", "researcher", "designer",
                   "video_editor", "hands", "reviewer", "accountant"],
        "outputs": ["research", "script", "video", "content",
                    "review", "ledger"],
        "quality_gates": ["blind_review", "caption_lint"],
    },
    "product_ad": {
        "label_en": "Product ad",
        "label_ar": "إعلان منتج",
        "goal_en": "Make a product ad video for Darna specialty coffee, 250g at EGP 349, with hook zoom, product reveal, benefit cards, price pop, CTA pulse, captions, content pack, review, and cost ledger",
        "goal_ar": "اعمل فيديو إعلان منتج لقهوة دارنا المختصة، 250 جرام بسعر 349 جنيه، هوك مقرب وكشف منتج وبطاقات مزايا وسعر واضح ودعوة إجراء، ترجمة وحزمة محتوى ومراجعة ودفتر تكلفة",
        "agents": ["project_manager", "researcher", "designer",
                   "video_editor", "hands", "reviewer", "accountant"],
        "outputs": ["video", "content", "review", "ledger"],
        "quality_gates": ["blind_review", "caption_lint"],
    },
    "competitor_analysis": {
        "label_en": "Competitor analysis",
        "label_ar": "تحليل منافس",
        "goal_en": "Analyze competitors for specialty coffee in Egypt with cited public research, positioning angles, content audit, review, and cost ledger. Use public sources only and do not scrape accounts",
        "goal_ar": "حلل منافسين القهوة المختصة في مصر ببحث عام بمصادر، زوايا تموضع وتدقيق محتوى ومراجعة ودفتر تكلفة. مصادر عامة بس ومن غير سحب حسابات",
        "agents": ["project_manager", "researcher", "designer",
                   "hands", "reviewer", "accountant"],
        "outputs": ["research", "marketing", "content_audit",
                    "review", "ledger"],
        "quality_gates": ["blind_review", "citations_present"],
    },
    "landing_only": {
        "label_en": "Landing only",
        "label_ar": "صفحة هبوط بس",
        "goal_en": "Prepare a landing page for Darna specialty coffee with design, price EGP 349, FAQ, review, and cost ledger",
        "goal_ar": "جهز صفحة هبوط لقهوة دارنا المختصة مع تصميم وسعر 349 جنيه وأسئلة شائعة ومراجعة ودفتر تكلفة",
        "agents": ["project_manager", "researcher", "designer",
                   "hands", "reviewer", "supervisor", "remote",
                   "accountant"],
        "outputs": ["design", "landing", "review", "ledger"],
        "quality_gates": ["blind_review", "placeholder_free",
                          "security_check"],
    },
    "video_only": {
        "label_en": "Video only",
        "label_ar": "فيديو بس",
        "goal_en": "Make a scene based vertical captioned video for Darna specialty coffee in Egypt, with content skills, review, and cost ledger",
        "goal_ar": "اعمل فيديو عمودي بمشاهد وترجمة لقهوة دارنا المختصة في مصر، مع مهارات محتوى ومراجعة ودفتر تكلفة",
        "agents": ["project_manager", "researcher", "designer",
                   "video_editor", "hands", "reviewer", "accountant"],
        "outputs": ["video", "content", "review", "ledger"],
        "quality_gates": ["blind_review", "caption_lint"],
    },
}


def pipeline_presets() -> list:
    return [{"code": code, **preset} for code, preset in PIPELINES.items()]


def pipeline_preset(code: str | None) -> dict | None:
    if not code:
        return None
    preset = PIPELINES.get(str(code).strip().lower())
    if not preset:
        return None
    return {"code": str(code).strip().lower(), **preset}


MOTION_TEMPLATES = [
    {"name": "hook_zoom", "scene": 1,
     "description": "Slow push in on the hook frame."},
    {"name": "product_reveal", "scene": 2,
     "description": "Center product panel rises into view."},
    {"name": "benefit_cards", "scene": 3,
     "description": "Benefit bars slide across the frame."},
    {"name": "price_pop", "scene": 4,
     "description": "Price bar scales up before the call to action."},
    {"name": "testimonial_slide", "scene": 3,
     "description": "Quote style panel slides in from the side."},
    {"name": "cta_pulse", "scene": 4,
     "description": "Call to action bar pulses gently."},
]

PLATFORM_RULES = {
    "instagram": {"max_chars": 2200, "fold_chars": 125,
                  "hashtags_min": 3, "hashtags_max": 12},
    "facebook": {"max_chars": 5000, "fold_chars": 250,
                 "hashtags_min": 0, "hashtags_max": 6},
    "linkedin": {"max_chars": 3000, "fold_chars": 210,
                 "hashtags_min": 2, "hashtags_max": 6},
    "x": {"max_chars": 280, "fold_chars": 280,
          "hashtags_min": 0, "hashtags_max": 2},
    "youtube": {"max_chars": 5000, "fold_chars": 150,
                "hashtags_min": 2, "hashtags_max": 8},
}

CTA_WORDS = (
    "order", "buy", "try", "join", "follow", "comment", "share",
    "save", "click", "visit", "book", "اطلب", "اشتري", "جرب",
    "تابع", "علق", "شارك", "احفظ", "زور", "احجز", "كلمنا",
)
EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")


def _cta_hits(text: str) -> list:
    lowered = (text or "").lower()
    # تجربة contains جرب as a substring but is not an ask.
    lowered = lowered.replace("تجربة", " ").replace("التجربة", " ")
    hits = []
    for word in CTA_WORDS:
        if word.isascii():
            found = re.search(rf"\b{re.escape(word)}\b", lowered)
        else:
            found = word in lowered
        if found:
            hits.append(word)
    return hits


def _finding(rule, status, evidence, fix):
    return {"rule": rule, "status": status,
            "evidence": evidence, "fix": fix}


def lint_caption(text: str, platform: str,
                 hashtags: list | None = None) -> dict:
    """Measurable caption rules with evidence and a clear verdict."""
    platform = (platform or "instagram").lower()
    rules = PLATFORM_RULES.get(platform, PLATFORM_RULES["instagram"])
    caption = str(text or "").strip()
    tags = list(hashtags or re.findall(r"#[\w\u0600-\u06ff]+", caption))
    if hashtags:
        full = caption + " " + " ".join(tags)
    else:
        full = caption
    first_line = next((line.strip() for line in caption.splitlines()
                       if line.strip()), "")
    findings = []

    hook_ok = bool(8 <= len(first_line) <= rules["fold_chars"]
                   and not first_line.startswith("#"))
    findings.append(_finding(
        "hook_first_line", "pass" if hook_ok else "fail",
        f"first line is {len(first_line)} chars: {first_line[:90]}",
        "Put a clear benefit hook in the first line, before hashtags."))
    length_ok = len(full) <= rules["max_chars"]
    findings.append(_finding(
        "length_limit", "pass" if length_ok else "fail",
        f"{len(full)} of {rules['max_chars']} chars",
        f"Shorten the caption to {rules['max_chars']} chars or less."))
    fold = full[:rules["fold_chars"]].lower()
    cta_hits = _cta_hits(fold)
    findings.append(_finding(
        "cta_before_fold", "pass" if cta_hits else "fail",
        f"CTA words before fold: {cta_hits or 'none'}",
        "Move one clear ask into the visible first lines."))
    tag_count = len(tags)
    tags_ok = rules["hashtags_min"] <= tag_count <= rules["hashtags_max"]
    findings.append(_finding(
        "hashtag_count", "pass" if tags_ok else "review",
        f"{tag_count} hashtags, target {rules['hashtags_min']} to "
        f"{rules['hashtags_max']}",
        "Adjust hashtag count for this platform."))
    if tags and caption:
        first_tag = min([caption.find(tag) for tag in tags
                         if caption.find(tag) >= 0] or [len(caption)])
        placement_ok = first_tag >= min(len(caption) * 0.45,
                                        rules["fold_chars"])
    else:
        placement_ok = True
    findings.append(_finding(
        "hashtag_placement", "pass" if placement_ok else "review",
        "hashtags sit after the main copy" if placement_ok
        else "hashtags interrupt the opening copy",
        "Keep hashtags after the hook and main copy."))
    emoji_count = len(EMOJI_RE.findall(full))
    density = round(emoji_count * 100 / max(1, len(full)), 2)
    findings.append(_finding(
        "emoji_density", "pass" if density <= 2.0 else "review",
        f"{emoji_count} emoji, {density} per 100 chars",
        "Keep emoji density at 2 per 100 chars or less."))
    asks = _cta_hits(full)
    findings.append(_finding(
        "one_clear_ask", "pass" if len(asks) == 1 else "review",
        f"ask words found: {asks or 'none'}",
        "Use exactly one clear ask per caption."))
    statuses = {f["status"] for f in findings}
    verdict = ("fail" if "fail" in statuses else
               "review" if "review" in statuses else "pass")
    return {"platform": platform, "verdict": verdict,
            "chars": len(full), "hashtags": tags,
            "emoji_density_per_100": density, "findings": findings}


def lint_content_pack(captions: dict, hashtags: list | None = None) -> dict:
    reports = {}
    for platform, caption in (captions or {}).items():
        tags = hashtags if platform in ("instagram", "linkedin",
                                         "youtube") else None
        reports[platform] = lint_caption(caption, platform, tags)
    verdicts = [r["verdict"] for r in reports.values()]
    overall = ("fail" if "fail" in verdicts else
               "review" if "review" in verdicts else "pass")
    return {"verdict": overall, "platforms": reports,
            "method": "measurable caption lint rules in code"}


def repair_captions(captions: dict, hashtags: list, product: str,
                    tagline: str, arabic: bool,
                    coffee: bool = False) -> tuple:
    """Repair captions by construction until lint passes.

    Model captions that already pass and are distinct are kept.
    Failing, missing, or duplicated platform captions are replaced
    with distinct platform copy: hook first line, exactly one clear
    ask before the fold, and hashtag counts inside platform rules.
    Returns (captions, lint_report, repaired_platforms).
    """
    captions = dict(captions or {})
    if arabic and coffee:
        built = {
            "instagram": f"{product} وصلت، اطلب دلوقتي.\n"
                         f"{tagline}. عبوة 250 جرام بسعر 349 جنيه، "
                         "والدفع عند الاستلام.",
            "facebook": f"قهوتك الصباحية تستاهل طعم ثابت، اطلب "
                        f"{product} النهاردة.\nتحميص طازج، عبوة 250 "
                        "جرام بسعر 349 جنيه، وتوصيل داخل مصر والدفع "
                        "عند الاستلام. #قهوة_مختصة #مصر",
            "linkedin": f"إطلاق {product} في مصر، تابع رحلة بناء "
                        "علامة قهوة مختصة بسعر واضح.\nعبوة 250 جرام "
                        "بسعر 349 جنيه، تجربة طلب بسيطة ودفع عند "
                        "الاستلام.",
            "x": f"{product} وصلت، اطلب دلوقتي. 250 جرام بسعر 349 "
                 "جنيه والدفع عند الاستلام. #قهوة_مختصة #مصر",
        }
    elif arabic:
        built = {
            "instagram": f"{product} وصل، اطلب دلوقتي.\n{tagline}. "
                         "سعر واضح وتجربة بسيطة من أول مرة.",
            "facebook": f"لو بتدور على جودة ثابتة، اطلب {product} "
                        f"النهاردة.\n{tagline}. تفاصيل واضحة قبل ما "
                        "تدفع. #جودة #مصر",
            "linkedin": f"إطلاق {product}، تابع رحلة بناء منتج "
                        f"بسعر واضح.\n{tagline}. تجربة بسيطة للعميل "
                        "من أول خطوة.",
            "x": f"{product} وصل، اطلب دلوقتي. {tagline}. "
                 "#جودة #مصر",
        }
    elif coffee:
        built = {
            "instagram": f"{product} is here, order now.\n{tagline}. "
                         "250g for EGP 349, cash on delivery.",
            "facebook": f"If your morning cup matters, try {product} "
                        "today.\nFresh roast, 250g for EGP 349, "
                        "delivered across Egypt with cash on "
                        "delivery. #specialtycoffee #egypt",
            "linkedin": f"Launching {product} in Egypt, follow the "
                        "build of a specialty coffee brand with a "
                        "clear price.\n250g for EGP 349, simple "
                        "ordering, cash on delivery.",
            "x": f"{product} is here, order now. 250g for EGP 349, "
                 "cash on delivery. #coffee #egypt",
        }
    else:
        built = {
            "instagram": f"{product} is here, order now.\n{tagline}. "
                         "Clear price, simple first experience.",
            "facebook": f"If consistent quality matters, try "
                        f"{product} today.\n{tagline}. Clear details "
                        "before you pay. #quality #egypt",
            "linkedin": f"Launching {product}, follow the build of "
                        f"a product with a clear price.\n{tagline}. "
                        "A simple experience from the first step.",
            "x": f"{product} is here, order now. {tagline}. "
                 "#quality #egypt",
        }
    repaired = []
    seen = {}
    for platform in ("instagram", "facebook", "linkedin", "x"):
        caption = str(captions.get(platform) or "").strip()
        normalized = re.sub(r"\s+", " ", caption.lower())
        report = lint_content_pack({platform: caption}, hashtags)
        verdict = report["platforms"][platform]["verdict"]
        if not caption or verdict != "pass" or normalized in seen:
            captions[platform] = built[platform]
            repaired.append(platform)
            normalized = re.sub(
                r"\s+", " ", built[platform].lower())
        seen[normalized] = platform
    final = lint_content_pack(captions, hashtags)
    return captions, final, repaired


def content_skills_template(goal: str, product: str, tagline: str,
                            hooks: list, marketing: dict) -> dict:
    arabic = any("\u0600" <= ch <= "\u06ff" for ch in goal or "")
    hook = (hooks or [tagline])[0]
    if arabic:
        return {
            "script": [
                {"beat": "hook", "line": hook},
                {"beat": "problem",
                 "line": "القهوة العادية طعمها بيتغير كل مرة."},
                {"beat": "solution",
                 "line": f"{product} تحميص طازج وسعر واضح."},
                {"beat": "proof",
                 "line": "عبوة 250 جرام وتوصيل داخل مصر."},
                {"beat": "cta",
                 "line": "اطلب دلوقتي وادفع عند الاستلام."},
            ],
            "hook": hook,
            "title": f"{product}: {tagline}",
            "seo": {
                "title": marketing.get("seo_title", product),
                "meta": marketing.get("seo_meta", tagline),
                "keywords": marketing.get("keywords", []),
            },
            "chapters": [
                {"time": "00:00", "title": "الهوك"},
                {"time": "00:04", "title": "المشكلة"},
                {"time": "00:08", "title": "الحل"},
                {"time": "00:12", "title": "اطلب دلوقتي"},
            ],
            "retention_plan": [
                "افتح بالفايدة في أول ثانيتين.",
                "غير المشهد كل 3 ل 4 ثواني.",
                "خلي السعر والدعوة في آخر مشهد واضحين.",
            ],
            "audit": [
                "الهوك ظاهر في أول سطر.",
                "دعوة إجراء واحدة بس.",
                "السعر والمنتج مذكورين بوضوح.",
            ],
            "comment_reply_draft":
                "أهلا بيك، السعر 349 جنيه لعبوة 250 جرام، "
                "والدفع عند الاستلام داخل مصر.",
        }
    return {
        "script": [
            {"beat": "hook", "line": hook},
            {"beat": "problem",
             "line": "Ordinary coffee tastes different every time."},
            {"beat": "solution",
             "line": f"{product} is roasted fresh with a clear price."},
            {"beat": "proof",
             "line": "A 250g bag delivered across Egypt."},
            {"beat": "cta", "line": "Order now, cash on delivery."},
        ],
        "hook": hook,
        "title": f"{product}: {tagline}",
        "seo": {
            "title": marketing.get("seo_title", product),
            "meta": marketing.get("seo_meta", tagline),
            "keywords": marketing.get("keywords", []),
        },
        "chapters": [
            {"time": "00:00", "title": "Hook"},
            {"time": "00:04", "title": "Problem"},
            {"time": "00:08", "title": "Solution"},
            {"time": "00:12", "title": "Order now"},
        ],
        "retention_plan": [
            "Open with the benefit in the first two seconds.",
            "Change the scene every 3 to 4 seconds.",
            "End with a clear price and one call to action.",
        ],
        "audit": [
            "Hook visible in the first line.",
            "Exactly one call to action.",
            "Product and price stated clearly.",
        ],
        "comment_reply_draft":
            "Hello, the price is EGP 349 for a 250g bag, "
            "with cash on delivery across Egypt.",
    }


def _stamp(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    whole = int(seconds)
    millis = int(round((seconds - whole) * 1000))
    if millis == 1000:
        whole += 1
        millis = 0
    return (f"{whole // 3600:02d}:{(whole % 3600) // 60:02d}:"
            f"{whole % 60:02d},{millis:03d}")


def word_caption_srt(scenes: list, seconds_per_scene: float = 3.5) -> str:
    """Word by word caption timing, one word cue at a time."""
    lines = []
    cue = 1
    for scene_index, scene in enumerate(scenes or []):
        words = str(scene).split()
        if not words:
            continue
        start = scene_index * seconds_per_scene
        step = seconds_per_scene / len(words)
        for word_index, word in enumerate(words):
            lines += [str(cue),
                      f"{_stamp(start + word_index * step)} --> "
                      f"{_stamp(start + (word_index + 1) * step)}",
                      word, ""]
            cue += 1
    return "\n".join(lines)


def _run(cmd: list, cwd: Path, timeout: int = 120) -> dict:
    try:
        proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True,
                              text=True, timeout=timeout)
        return {"cmd": cmd, "returncode": proc.returncode,
                "stdout": (proc.stdout or "")[-8000:],
                "stderr": (proc.stderr or "")[-8000:]}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"cmd": cmd, "returncode": None, "stdout": "",
                "stderr": f"{type(exc).__name__}: {exc}"}


def probe_media(path: Path) -> dict:
    if not shutil.which("ffprobe"):
        return {"available": False, "reason": "ffprobe not found"}
    result = _run(["ffprobe", "-v", "quiet", "-print_format", "json",
                   "-show_streams", "-show_format", str(path)],
                  path.parent, timeout=30)
    if result["returncode"] != 0:
        return {"available": False,
                "reason": "ffprobe could not read the file",
                "stderr_tail": result["stderr"][-1000:]}
    data = json.loads(result["stdout"] or "{}")
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"),
                 {})
    subtitles = [s for s in streams if s.get("codec_type") == "subtitle"]
    return {
        "available": True,
        "width": video.get("width"), "height": video.get("height"),
        "codec": video.get("codec_name"),
        "duration_s": float((data.get("format") or {}).get(
            "duration", 0) or 0),
        "subtitle_streams": len(subtitles),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }


def analyze_reference_video(path: str | Path, outdir: str | Path,
                            max_frames: int = 8) -> dict:
    """Analyze a user supplied local reference video with ffmpeg.

    Frames are extracted for a shot list and pacing observations.
    Nothing is downloaded and no platform content is copied.
    """
    source = Path(path).resolve()
    outdir = Path(outdir).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    if not source.exists() or not source.is_file():
        return {"available": False, "status": "needs_file",
                "source_type": "local_file",
                "reason": "Reference video file was not found in the "
                          "run workspace. Upload or place the file "
                          "locally, then run analysis again."}
    if not shutil.which("ffmpeg"):
        return {"available": False, "status": "unavailable",
                "source_type": "local_file",
                "reason": "ffmpeg not found on this machine. "
                          "No analysis was faked."}
    probe = probe_media(source)
    duration = float(probe.get("duration_s") or 0)
    frame_count = max(1, min(max_frames, int(math.ceil(duration)) or 1))
    frames = []
    for index in range(frame_count):
        at = (duration * (index + 0.5) / frame_count
              if duration else index)
        frame_path = outdir / f"reference_frame_{index + 1:02d}.jpg"
        job = _run(["ffmpeg", "-y", "-ss", f"{at:.3f}", "-i",
                    str(source), "-frames:v", "1", "-vf",
                    "scale=360:-2", str(frame_path)], outdir)
        if job["returncode"] == 0 and frame_path.exists():
            frames.append({"index": index + 1,
                           "timestamp_s": round(at, 3),
                           "file": frame_path.name,
                           "path": str(frame_path),
                           "size": frame_path.stat().st_size})
    segment = duration / frame_count if duration else 0
    shots = []
    for index, frame in enumerate(frames):
        shots.append({
            "shot": index + 1,
            "start_s": round(index * segment, 3),
            "end_s": round((index + 1) * segment, 3),
            "thumbnail": frame["file"],
            "observation": "Sampled frame for visual pacing review.",
        })
    sidecar = next((source.with_suffix(ext) for ext in
                    (".srt", ".vtt") if source.with_suffix(ext).exists()),
                   None)
    caption_note = (
        f"Sidecar captions found: {sidecar.name}."
        if sidecar else
        f"Embedded subtitle streams: {probe.get('subtitle_streams', 0)}. "
        "Burned in captions cannot be read reliably from frames alone.")
    return {
        "available": bool(frames), "status": "done" if frames else "failed",
        "source_type": "local_file", "source_name": source.name,
        "probe": probe, "frames": frames, "shot_list": shots,
        "pacing": {
            "duration_s": round(duration, 3),
            "sampled_shots": len(shots),
            "average_shot_s": round(segment, 3) if segment else None,
            "shots_per_minute": round(60 / segment, 2)
            if segment else None,
            "note": "Pacing is sampled from evenly spaced frames, "
                    "not a claim about every editorial cut.",
        },
        "caption_observations": caption_note,
        "copyright_note": "User supplied local file only. Frames are "
                          "thumbnails for analysis, not reused assets.",
    }


def analyze_reference_url(url: str, fetcher=None) -> dict:
    """Public metadata only for a reference URL. Never downloads video."""
    parsed = urlparse(str(url or ""))
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return {"available": False, "status": "needs_file",
                "source_type": "url",
                "reason": "Give a public http or https page URL, or "
                          "place the video file in the workspace."}
    if fetcher is None:
        from .websearch import fetch_public_page
        fetcher = fetch_public_page
    try:
        page = fetcher(url, max_chars=4000)
    except Exception as exc:  # noqa: BLE001, honest metadata failure
        return {"available": False, "status": "needs_file",
                "source_type": "url", "url": url,
                "reason": "Public metadata could not be read "
                          f"({type(exc).__name__}). Place the video "
                          "file in the workspace for frame analysis."}
    text = str(page.get("text") or "")
    return {
        "available": True, "status": "metadata_only",
        "source_type": "url", "url": url,
        "title": page.get("title", ""),
        "metadata_excerpt": text[:1200],
        "caption_observations": "Only public page metadata was read. "
                                "Captions are reported only when the "
                                "public page exposes them as text.",
        "next_step": "Place the video file in the workspace for "
                     "frame by frame shot analysis.",
        "copyright_note": "No video was downloaded from the platform.",
    }


def reference_analysis(reference: dict | None, outdir: str | Path) -> dict:
    reference = reference or {}
    if reference.get("path"):
        return analyze_reference_video(reference["path"], outdir)
    if reference.get("url"):
        return analyze_reference_url(reference["url"])
    return {"available": False, "status": "not_provided",
            "source_type": "none",
            "reason": "No reference video was supplied. Add a local "
                      "file path in the run workspace or a public "
                      "page URL for metadata only."}
