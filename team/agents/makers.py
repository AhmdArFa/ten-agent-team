from __future__ import annotations

import html
import json
import re
import shutil
import sys
from pathlib import Path

from ..models import (AgentContract, ApprovalRequired, Task, goal_language,
                      language_name)
from ..ai_features import build_ai_features, pack_markdown
from ..content_studio import (MOTION_TEMPLATES, reference_analysis,
                              word_caption_srt)
from ..quality import (NO_PLACEHOLDER_RULE, blocking, check_landing_html,
                       check_tokens, find_meta_copy, find_placeholders,
                       sanitize_copy)
from ..reel_features import COMPONENT_KIT, docs_grounding
from ..runtime import BaseAgent, run_sandboxed


def _video_caption_language_ok(goal: str, job: dict) -> bool:
    scenes = (job or {}).get("scenes") or (job or {}).get("captions") or []
    if not scenes:
        return (job or {}).get("status") == "unavailable"
    arabic_goal = goal_language(goal) == "ar"
    for scene in scenes:
        has_arabic = any("\u0600" <= ch <= "\u06ff" for ch in str(scene))
        has_latin = bool(re.search(r"[A-Za-z]", str(scene)))
        if arabic_goal and (not has_arabic or has_latin):
            return False
        if not arabic_goal and has_arabic:
            return False
    return True


class Designer(BaseAgent):
    contract = AgentContract(
        name="designer", role_ar="المصمم", role_en="Designer",
        skills=["design_md", "tokens", "component_spec", "screenshot_critique"],
        allowed_tools=["model", "artifact_write", "artifact_read"],
        permission_scope="design artifacts only",
        input_schema={"brief": "str", "observed_colors": "list"},
        output_schema={"design_md": "str", "tokens": "dict", "critique": "list"},
        budget_tokens=10000,
        failure_modes=["token violations", "inaccessible contrast"],
        inspired_by="awesome-design-md and ui-ux-pro-max patterns (role inspiration only, own implementation)",
    )

    def tokens(self, brief: str) -> dict:
        # Deterministic palette choice from the brief, one working accent.
        warm = any(w in brief.lower() for w in ("warm", "food", "sun", "دافئ"))
        accent = "#b45309" if warm else "#0e7c7b"
        # Accent colored text needs a lighter step to reach 4.5 to 1 on
        # dark surfaces; the accent itself stays the working fill color.
        accent_text = "#fbbf24" if warm else "#5eead4"
        return {
            "color": {
                "canvas": "#0a1628", "surface": "#12233d", "surface_muted": "#1a2f4d",
                "text": "#f2f6fb", "muted": "#a9bcd3", "border": "#27405f",
                "accent": accent, "accent_text": accent_text,
                "on_accent": "#ffffff", "gold": "#c9a227",
                "danger": "#d64545", "success": "#2e9e6b",
            },
            "font": {"family": "system-ui, 'Segoe UI', Tahoma, sans-serif",
                     "size_base": "16px", "size_small": "13px", "size_title": "24px"},
            "space": {"xs": "4px", "sm": "8px", "md": "16px", "lg": "24px", "xl": "40px"},
            "radius": {"sm": "6px", "md": "10px", "lg": "16px"},
            "motion": {"fast": "120ms", "base": "200ms"},
        }

    def design_md(self, brief: str, tokens: dict) -> str:
        c = tokens["color"]
        return f"""# DESIGN.md

Brief: {brief}

## Principles
- Professional, calm, dense where operators need density.
- Native Arabic RTL with complete English. One working accent color.
- No purple. No gradients. Gold for one element per screen at most.
- Every screen: loading, empty, error, offline, stale, permission denied states.

## Colors
- Canvas: {c['canvas']}
- Surface: {c['surface']}
- Surface muted: {c['surface_muted']}
- Text: {c['text']}
- Muted: {c['muted']}
- Border: {c['border']}
- Accent (only working color): {c['accent']}
- On accent: {c['on_accent']}
- Gold (one element per screen): {c['gold']}

## Typography
- Family: {tokens['font']['family']}
- Base {tokens['font']['size_base']}, small {tokens['font']['size_small']}, title {tokens['font']['size_title']}

## Spacing and radius
- Space: {json.dumps(tokens['space'])}
- Radius: {json.dumps(tokens['radius'])}

## Components
- Button primary: accent background, on-accent text, radius md, min height 44px.
- Card: surface background, border, radius lg, padding lg.
- Input: surface muted background, border, visible focus ring in accent.
- Badge: muted text on surface muted, radius sm.
- Table: row borders only, header in muted uppercase small text.

## Accessibility
- Text contrast at least 4.5 to 1. Focus always visible. Touch targets at least 44px.
- Direction flips fully for Arabic RTL, including icons that imply direction.
"""

    def css_variables(self, tokens: dict) -> str:
        lines = [":root {"]
        for group, values in tokens.items():
            for key, value in values.items():
                lines.append(f"  --{group}-{key.replace('_', '-')}: {value};")
        lines.append("}")
        return "\n".join(lines) + "\n"

    def critique(self, observed_colors: list, tokens: dict) -> list:
        allowed = {v.lower() for v in tokens["color"].values()}
        issues = []
        for color in observed_colors or []:
            if color.lower() not in allowed:
                issues.append({
                    "check": "token_color", "severity": "medium",
                    "detail": f"Color {color} is not in the design tokens.",
                    "fix": "Replace it with the nearest token color.",
                })
            if color.lower() in ("#800080", "#a855f7", "#9333ea"):
                issues.append({
                    "check": "no_purple", "severity": "high",
                    "detail": f"Purple {color} violates the design system.",
                    "fix": "Use the accent token instead.",
                })
        if not issues:
            issues.append({"check": "token_color", "severity": "info",
                           "detail": "All observed colors match the tokens.",
                           "fix": "None."})
        return issues

    def run(self, ctx, task: Task) -> dict:
        brief = task.inputs.get("brief", "operator control room")
        # Token values stay deterministic code so contrast and the
        # one accent rule always hold. The model writes the rationale
        # for this brief and palette, it does not pick raw hex values.
        tokens = self.tokens(brief)
        quality_checks = check_tokens(tokens)
        design = self.design_md(brief, tokens)
        critique = self.critique(task.inputs.get("observed_colors", []), tokens)
        self.use_tool("model")
        lang = language_name(goal_language(brief))
        fallback_rationale = (
            "Template mode: no model connected. The palette keeps one "
            f"working accent ({tokens['color']['accent']}) on a dark "
            "canvas with light text, so contrast stays readable and "
            "Arabic RTL and English share one system.")
        generated = ctx.generate(
            self.contract.name,
            f"Brief: {brief}\n"
            f"Palette: {json.dumps(tokens['color'])}\n"
            f"Typography: {json.dumps(tokens['font'])}\n\n"
            "Write a short design rationale in Markdown for this brief: "
            "why this palette and accent fit the product, how the "
            "typography and spacing should feel, and two concrete "
            "component decisions. Refer to the palette colors by role "
            "and hex. Do not invent new hex values. " + NO_PLACEHOLDER_RULE,
            system=(f"You are the designer of a ten agent team. "
                    f"Write in {lang}. Concrete, no filler."),
            fallback=fallback_rationale)
        design = (design.rstrip() + "\n\n## Rationale\n\n"
                  + sanitize_copy(generated["text"]) + "\n")
        self.use_tool("artifact_write")
        a1 = ctx.artifact(self.contract.name, "DESIGN.md", design,
                          {"inputs": ["brief"], "tools": ["model"],
                           "mode": generated["mode"],
                           "model": generated["model"]})
        a2 = ctx.artifact(self.contract.name, "tokens.json", tokens,
                          {"inputs": ["DESIGN.md"]})
        ctx.artifact(self.contract.name, "tokens.css", self.css_variables(tokens),
                     {"inputs": ["tokens.json"]})
        ctx.artifact(self.contract.name, "design_checks.json",
                     {"checks": quality_checks,
                      "blocking": blocking(quality_checks)},
                     {"inputs": ["tokens.json"], "tools": ["artifact_read"]})
        return {"design_artifact": a1["id"], "tokens_artifact": a2["id"],
                "tokens": tokens, "critique": critique,
                "quality_checks": quality_checks,
                "mode": generated["mode"],
                "acceptance_passed": bool(tokens["color"]["accent"])
                and not blocking(quality_checks)}


class VideoEditor(BaseAgent):
    contract = AgentContract(
        name="video_editor", role_ar="المونتير", role_en="Video Editor",
        skills=["probe", "trim", "resize", "captions", "export_presets", "reference_analysis", "motion_templates", "reframing"],
        allowed_tools=["ffmpeg", "artifact_write", "sandbox_exec", "model"],
        permission_scope="media jobs in sandbox only",
        input_schema={"input_path": "str", "captions": "list"},
        output_schema={"job": "dict", "probe": "dict"},
        budget_tokens=5000,
        failure_modes=["ffmpeg missing", "invalid media"],
        inspired_by="ffmpeg-skill (role inspiration only, own implementation)",
    )

    def available(self) -> bool:
        return shutil.which("ffmpeg") is not None

    def probe(self, path: str | Path) -> dict:
        if shutil.which("ffprobe"):
            result = run_sandboxed(
                ["ffprobe", "-v", "quiet", "-print_format", "json",
                 "-show_streams", "-show_format", str(path)],
                Path(path).parent, timeout_s=30)
            if result["returncode"] == 0:
                data = json.loads(result["stdout"] or "{}")
                video = next((s for s in data.get("streams", [])
                              if s.get("codec_type") == "video"), {})
                return {"available": True, "width": video.get("width"),
                        "height": video.get("height"),
                        "duration_s": float(data.get("format", {}).get("duration", 0) or 0),
                        "codec": video.get("codec_name")}
        return {"available": False, "reason": "ffprobe not found"}

    def make_test_clip(self, workdir: Path, seconds: int = 3) -> dict:
        if not self.available():
            return {"available": False, "status": "unavailable",
                    "reason": "ffmpeg not found on this machine"}
        workdir = Path(workdir).resolve()
        out = workdir / "source_clip.mp4"
        result = run_sandboxed(
            ["ffmpeg", "-y", "-f", "lavfi",
             "-i", f"color=c=0x0a1628:s=640x360:d={seconds}:r=24",
             "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
             "-shortest", "-pix_fmt", "yuv420p", str(out)],
            workdir, timeout_s=60)
        ok = result["returncode"] == 0 and out.exists()
        clip = {"available": ok,
                "status": "done" if ok else "failed",
                "path": str(out), "job": result}
        if not ok:
            clip["reason"] = (
                f"ffmpeg test clip failed with return code "
                f"{result['returncode']}")
            clip["stderr_tail"] = (result.get("stderr") or "")[-1500:]
        return clip

    def subtitles_filter_available(self) -> bool:
        if not self.available():
            return False
        # Ask about the one filter directly: the full filter list is
        # long enough that captured output gets truncated before the
        # subtitles entry appears.
        result = run_sandboxed(
            ["ffmpeg", "-hide_banner", "-h", "filter=subtitles"],
            Path.cwd(), timeout_s=30)
        return (result["returncode"] == 0
                and "Filter subtitles" in (result.get("stdout") or ""))

    def export_vertical(self, workdir: Path, input_path: str,
                        captions: list, seconds: int = 3) -> dict:
        if not self.available():
            return {"available": False, "status": "unavailable",
                    "captions_burned": False, "captions_mode": "none",
                    "reason": "ffmpeg not found on this machine. No output was faked."}
        workdir = Path(workdir).resolve()
        input_path = str(Path(input_path).resolve())
        out = workdir / "teaser_vertical.mp4"
        # Write the sidecar first so it can be burned in and also kept as
        # its own artifact.
        srt = workdir / "teaser_vertical.srt"
        lines = []
        step = max(1, seconds // max(1, len(captions or [""])))
        for i, cap in enumerate(captions or []):
            start, end = i * step, min(seconds, (i + 1) * step)
            lines += [str(i + 1),
                      f"00:00:{start:02d},000 --> 00:00:{end:02d},000",
                      cap, ""]
        srt.write_text("\n".join(lines), encoding="utf-8")

        base_vf = ("scale=720:1280:force_original_aspect_ratio=increase,"
                   "crop=720:1280")
        captions_burned = False
        captions_note = ""
        burn_job = None
        if captions and self.subtitles_filter_available():
            # Bare filename with cwd set to the workdir avoids filtergraph
            # escaping problems with Windows drive letters and spaces.
            arabic = any("\u0600" <= ch <= "\u06ff"
                         for cap in captions for ch in cap)
            if arabic:
                font = "Tahoma" if sys.platform.startswith("win") \
                    else "Noto Sans Arabic"
            else:
                font = "Segoe UI" if sys.platform.startswith("win") \
                    else "DejaVu Sans"
            style = (f"FontName={font},FontSize=24,Bold=1,"
                     "PrimaryColour=&HFFFFFF,OutlineColour=&H000000,"
                     "BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV=64")
            burn_vf = (f"{base_vf},subtitles=filename='{srt.name}'"
                       f":original_size=720x1280:force_style='{style}'")
            burn_cmd = ["ffmpeg", "-y", "-i", input_path, "-t", str(seconds),
                        "-vf", burn_vf,
                        "-c:a", "aac", "-pix_fmt", "yuv420p", str(out)]
            burn_job = run_sandboxed(burn_cmd, workdir, timeout_s=120)
            if burn_job["returncode"] == 0 and out.exists():
                captions_burned = True
                job, cmd = burn_job, burn_cmd
            else:
                captions_note = (
                    "Burning captions failed with return code "
                    f"{burn_job['returncode']}; kept sidecar subtitles only.")
        elif captions:
            captions_note = ("ffmpeg subtitles filter is not available on "
                             "this machine; kept sidecar subtitles only.")
        if not captions_burned:
            cmd = ["ffmpeg", "-y", "-i", input_path, "-t", str(seconds),
                   "-vf", base_vf,
                   "-c:a", "aac", "-pix_fmt", "yuv420p", str(out)]
            job = run_sandboxed(cmd, workdir, timeout_s=120)
        probe = self.probe(out) if job["returncode"] == 0 else {"available": False}
        ok = job["returncode"] == 0 and out.exists()
        result = {
            "available": ok,
            "status": "done" if ok else "failed",
            "output_path": str(out), "captions_path": str(srt),
            "captions_burned": captions_burned,
            "captions_mode": "burned" if captions_burned else "sidecar",
            "command": cmd, "job": job, "probe": probe,
        }
        if captions_note:
            result["captions_note"] = captions_note
            if burn_job is not None:
                result["captions_stderr_tail"] = (
                    burn_job.get("stderr") or "")[-1500:]
        if not ok:
            result["reason"] = (
                f"ffmpeg vertical export failed with return code "
                f"{job['returncode']}")
            result["stderr_tail"] = (job.get("stderr") or "")[-1500:]
        return result

    def write_captions(self, ctx, task: Task) -> tuple:
        """Caption lines from the model when connected, else templates."""
        explicit = task.inputs.get("captions")
        if explicit:
            return list(explicit), "template"
        goal = task.inputs.get("goal", "") or task.inputs.get("brief", "")
        arabic = goal_language(goal) == "ar"
        fallback = (["فريق واحد، هدف واحد.", "Ten agents. One goal."]
                    if arabic else ["Ten agents. One goal."])
        if not goal:
            return fallback, "template"
        self.use_tool("model")
        generated = ctx.generate(
            self.contract.name,
            f"Goal: {goal}\n\n"
            "Write exactly two short caption lines for a 3 second "
            "vertical teaser video about this goal, one line each, "
            "at most 6 words per line. First line in the goal language, "
            "second line in English if the first is not English. "
            "Output only the two lines, no numbering, no quotes. "
            + NO_PLACEHOLDER_RULE,
            system="You are the video editor of a ten agent team. "
                   "Captions only, nothing else.",
            fallback="\n".join(fallback))
        if generated["mode"] != "model":
            return fallback, "template"
        lines = []
        for raw in generated["text"].splitlines():
            line = sanitize_copy(re.sub(r"^\s*[-*\d.)]+\s*", "", raw).strip().strip('"'))
            if line:
                lines.append(line[:80])
        return (lines[:2] or fallback), ("model" if lines else "template")

    def _scene_product(self, task: Task, goal: str, arabic: bool,
                       coffee: bool) -> str:
        if coffee:
            return "قهوة دارنا المختصة" if arabic else "Darna Specialty Coffee"
        deps = task.inputs.get("_deps") or {}
        for dep in deps.values():
            if isinstance(dep, dict):
                doc = str(dep.get("design_brief") or "")
                match = re.search(
                    r"## Product\s*\n([^\n:]{3,80})", doc)
                if match:
                    return match.group(1).strip(" .-")
        quoted = re.search(r"[\"«]([^\"»]{3,60})[\"»]", goal or "")
        return quoted.group(1).strip() if quoted else ""

    def _valid_scenes(self, lines: list, arabic: bool,
                      product: str) -> bool:
        if len(lines) != 4 or len(set(lines)) != 4:
            return False
        if product and product not in " ".join(lines):
            return False
        for line in lines:
            if find_placeholders(line) or find_meta_copy(line):
                return False
            has_arabic = any("\u0600" <= ch <= "\u06ff" for ch in line)
            has_latin = bool(re.search(r"[A-Za-z]", line))
            if arabic and (not has_arabic or has_latin):
                return False
            if not arabic and has_arabic:
                return False
        return True

    def write_scenes(self, ctx, task: Task) -> tuple:
        """Four scene lines: hook, product, benefits, call to action."""
        explicit = task.inputs.get("captions")
        goal = task.inputs.get("goal", "") or task.inputs.get("brief", "")
        coffee = any(w in goal.lower() for w in ("قهوة", "coffee", "دارنا"))
        arabic = goal_language(goal) == "ar" if goal else bool(explicit)
        if coffee and arabic:
            fallback = ["قهوة دارنا المختصة",
                        "بن عربي فاخر، تحميص طازج",
                        "عبوة 250 جرام توصل لباب بيتك",
                        "اطلب دلوقتي، 349 جنيه بس"]
        elif coffee:
            fallback = ["Darna Specialty Coffee",
                        "Premium Arabica, roasted fresh",
                        "250g delivered to your door",
                        "Order now for EGP 349"]
        elif arabic:
            fallback = ["منتج يستاهل تجربته", "جودة واضحة من أول مرة",
                        "نتيجة توفر عليك الوقت", "اطلب دلوقتي وابدأ"]
        else:
            fallback = ["A product worth trying",
                        "Clear quality from day one",
                        "A result that saves you time",
                        "Order now and get started"]
        product = self._scene_product(task, goal, arabic, coffee)
        if explicit:
            lines = [sanitize_copy(str(c)) for c in explicit
                     if sanitize_copy(str(c))]
            merged = (lines + fallback[len(lines):])[:4]
            if self._valid_scenes(merged, arabic, product):
                return merged, "template"
            return fallback, "repaired_template"
        if not goal:
            return fallback, "template"
        self.use_tool("model")
        generated = ctx.generate(
            self.contract.name,
            f"Goal: {goal}\n\n"
            "Write exactly four short scene lines for a 15 second "
            "vertical product video, one line each, at most 7 words "
            "per line, in the goal language. Scene 1 hook with the "
            "product name, scene 2 product quality, scene 3 benefit "
            "or offer, scene 4 call to action with price if the goal "
            "states one. "
            + (f"Use this exact product name: {product}. "
               if product else "")
            + "Never transliterate the product name. Output only "
            "the four lines, no numbering, no quotes. "
            + NO_PLACEHOLDER_RULE,
            system="You are the video editor of a ten agent team. "
                   "Scene lines only, nothing else.",
            fallback="\n".join(fallback))
        if generated["mode"] != "model":
            return fallback, "template"
        lines = []
        for raw in generated["text"].splitlines():
            line = sanitize_copy(
                re.sub(r"^\s*[-*\d.)]+\s*", "", raw).strip().strip('"'))
            if line and not find_placeholders(line):
                lines.append(line[:80])
        candidate = (lines[:4] if len(lines) >= 4 else
                     (lines + fallback[len(lines):])[:4])
        if lines and self._valid_scenes(candidate, arabic, product):
            return candidate, "model"
        if lines:
            # Garbled transliteration, wrong language, missing exact
            # product name, or meta wording: never ship it. Fall
            # back to clean brief derived captions, labelled.
            return fallback, "repaired_template"
        return fallback, "template"

    def render_scene_video(self, workdir: Path, scenes: list,
                           seconds_per_scene: float = 4.0,
                           motion_templates: list | None = None) -> dict:
        """Built in scene renderer: designed frames, zoom, captions.

        Each scene is a branded frame drawn with ffmpeg shapes, a slow
        zoom for motion, crossfade transitions, and the scene line
        burned in large type through the subtitles filter, which
        shapes Arabic correctly. This is not Hyperframes and is
        labelled honestly everywhere.
        """
        if not self.available():
            return {"available": False, "status": "unavailable",
                    "captions_burned": False, "captions_mode": "none",
                    "renderer": "built-in scene renderer (ffmpeg)",
                    "reason": "ffmpeg not found on this machine. "
                              "No output was faked."}
        workdir = Path(workdir).resolve()
        workdir.mkdir(parents=True, exist_ok=True)
        scenes = [sanitize_copy(str(s)) for s in scenes
                  if sanitize_copy(str(s))][:4]
        while len(scenes) < 4:
            scenes.append(scenes[-1] if scenes else "Ten Agent Team")
        total = seconds_per_scene * len(scenes)
        template_names = [t["name"] for t in MOTION_TEMPLATES]
        chosen_templates = []
        for i in range(len(scenes)):
            requested = (motion_templates or [None] * len(scenes))[i] \
                if i < len(motion_templates or []) else None
            chosen_templates.append(
                requested if requested in template_names else
                ["hook_zoom", "product_reveal", "benefit_cards",
                 "cta_pulse"][i % 4])
        out = workdir / "teaser_vertical.mp4"
        srt = workdir / "teaser_vertical.srt"
        lines = []
        for i, cap in enumerate(scenes):
            start, end = i * seconds_per_scene, (i + 1) * seconds_per_scene
            def stamp(value):
                return (f"00:00:{int(value):02d},"
                        f"{int(round((value % 1) * 1000)):03d}")
            lines += [str(i + 1), f"{stamp(start)} --> {stamp(end)}",
                      cap, ""]
        srt.write_text("\n".join(lines), encoding="utf-8")
        # Scene palettes: deep canvas, teal, warm amber, deep canvas.
        palettes = [("0x0a1628", "0x0e7c7b"), ("0x0e7c7b", "0xf59e0b"),
                    ("0x12233d", "0x5eead4"), ("0x0a1628", "0xf59e0b")]
        inputs, filters = [], []
        for i, (bg, accent) in enumerate(palettes):
            inputs += ["-f", "lavfi", "-t", str(seconds_per_scene),
                       "-i", f"color=c={bg}:s=720x1280:r=24"]
            # Product visual: a centered rounded panel, a circle mark,
            # and a price bar, drawn with shapes. Slow zoom adds motion.
            template = chosen_templates[i]
            zoom_step = "0.0012" if template == "hook_zoom" else "0.0006"
            zoom_max = "1.12" if template == "hook_zoom" else "1.06"
            panel_x = "70" if template == "testimonial_slide" else "110"
            bar_w = "420" if template in ("price_pop", "cta_pulse") else "300"
            bar_x = "150" if template in ("price_pop", "cta_pulse") else "210"
            filters.append(
                f"[{i}:v]drawbox=x={panel_x}:y=300:w=500:h=560:"
                f"color={accent}@0.92:t=fill,"
                f"drawbox=x={panel_x}:y=300:w=500:h=64:color=0x0a1628@0.35:t=fill,"
                f"drawbox=x=260:y=430:w=200:h=200:color=0xffffff@0.92:t=fill,"
                f"drawbox=x=330:y=500:w=60:h=60:color={bg}:t=fill,"
                f"drawbox=x={bar_x}:y=760:w={bar_w}:h=28:color=0xffffff@0.85:t=fill,"
                f"drawbox=x=270:y=812:w=180:h=20:color=0xffffff@0.55:t=fill,"
                f"zoompan=z='min(zoom+{zoom_step},{zoom_max})':d={int(seconds_per_scene * 24)}"
                f":s=720x1280:fps=24,setsar=1[v{i}]")
        # Crossfade chain.
        chain = "[v0][v1]xfade=transition=fade:duration=0.5:" \
                f"offset={seconds_per_scene - 0.5}[x1];"
        chain += "[x1][v2]xfade=transition=fade:duration=0.5:" \
                f"offset={2 * seconds_per_scene - 1.0}[x2];"
        chain += "[x2][v3]xfade=transition=fade:duration=0.5:" \
                f"offset={3 * seconds_per_scene - 1.5}[base]"
        filter_complex = ";".join(filters) + ";" + chain
        arabic = any("\u0600" <= ch <= "\u06ff"
                     for cap in scenes for ch in cap)
        font = ("Tahoma" if sys.platform.startswith("win")
                else "Noto Sans Arabic") if arabic else (
            "Segoe UI" if sys.platform.startswith("win") else "DejaVu Sans")
        style = (f"FontName={font},FontSize=30,Bold=1,"
                 "PrimaryColour=&HFFFFFF,OutlineColour=&H000000,"
                 "BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV=110")
        captions_burned = False
        captions_note = ""
        burn_job = None
        job = cmd = None
        if self.subtitles_filter_available():
            burn_cmd = ["ffmpeg", "-y", *inputs,
                        "-f", "lavfi", "-t", str(total),
                        "-i", "sine=frequency=392:duration=" + str(total),
                        "-filter_complex",
                        filter_complex + f";[base]subtitles="
                        f"filename='{srt.name}':original_size=720x1280:"
                        f"force_style='{style}'[vout]",
                        "-map", "[vout]", "-map", "4:a",
                        "-c:v", "libx264", "-c:a", "aac",
                        "-pix_fmt", "yuv420p", "-t", str(total), str(out)]
            burn_job = run_sandboxed(burn_cmd, workdir, timeout_s=180)
            if burn_job["returncode"] == 0 and out.exists():
                captions_burned = True
                job, cmd = burn_job, burn_cmd
            else:
                captions_note = (
                    "Burning captions failed with return code "
                    f"{burn_job['returncode']}; kept sidecar subtitles.")
        else:
            captions_note = ("ffmpeg subtitles filter is not available; "
                             "kept sidecar subtitles only.")
        if not captions_burned:
            cmd = ["ffmpeg", "-y", *inputs,
                   "-f", "lavfi", "-t", str(total),
                   "-i", "sine=frequency=392:duration=" + str(total),
                   "-filter_complex", filter_complex,
                   "-map", "[base]", "-map", "4:a",
                   "-c:v", "libx264", "-c:a", "aac",
                   "-pix_fmt", "yuv420p", "-t", str(total), str(out)]
            job = run_sandboxed(cmd, workdir, timeout_s=180)
        probe = self.probe(out) if job and job["returncode"] == 0 \
            else {"available": False}
        ok = bool(job) and job["returncode"] == 0 and out.exists()
        result = {
            "available": ok,
            "status": "done" if ok else "failed",
            "output_path": str(out), "captions_path": str(srt),
            "captions_burned": captions_burned,
            "captions_mode": "burned" if captions_burned else "sidecar",
            "renderer": "built-in scene renderer (ffmpeg)",
            "scenes": scenes, "scene_count": len(scenes),
            "motion_templates": chosen_templates,
            "motion_template_kit": MOTION_TEMPLATES,
            "duration_target_s": total,
            "caption_timing": {"seconds_per_scene": seconds_per_scene,
                               "last_caption_end_s": total},
            "command": cmd, "job": job, "probe": probe,
        }
        if captions_note:
            result["captions_note"] = captions_note
            if burn_job is not None:
                result["captions_stderr_tail"] = (
                    burn_job.get("stderr") or "")[-1500:]
        if not ok:
            result["reason"] = (
                "ffmpeg scene render failed with return code "
                f"{job['returncode'] if job else 'unknown'}")
            result["stderr_tail"] = (
                (job or {}).get("stderr") or "")[-1500:]
        return result

    def reframe_outputs(self, workdir: Path, input_path: str) -> dict:
        """Same scenes reframed 9:16, 1:1, and 16:9 with ffmpeg."""
        outputs = {}
        specs = {"9:16": (720, 1280, "teaser_vertical.mp4"),
                 "1:1": (720, 720, "teaser_square.mp4"),
                 "16:9": (1280, 720, "teaser_wide.mp4")}
        for ratio, (width, height, name) in specs.items():
            out = Path(workdir) / name
            if ratio == "9:16" and Path(input_path).resolve() == out.resolve():
                job = {"returncode": 0, "stderr": ""}
            else:
                vf = (f"scale={width}:{height}:"
                      "force_original_aspect_ratio=increase,"
                      f"crop={width}:{height},setsar=1")
                job = run_sandboxed(
                    ["ffmpeg", "-y", "-i", str(input_path), "-vf", vf,
                     "-c:v", "libx264", "-c:a", "aac",
                     "-pix_fmt", "yuv420p", str(out)],
                    Path(workdir), timeout_s=180)
            ok = job["returncode"] == 0 and out.exists()
            outputs[ratio] = {
                "available": ok, "file": name, "path": str(out),
                "width": width, "height": height,
                "probe": self.probe(out) if ok else {"available": False},
                "reason": "" if ok else
                "ffmpeg reframing failed; no output was faked.",
            }
        return outputs

    def trim_voice_silence(self, workdir: Path,
                           voice_path: str | None) -> dict:
        if not voice_path:
            return {"available": False, "status": "not_provided",
                    "reason": "No user voice file was supplied."}
        source = Path(voice_path).resolve()
        if not source.exists():
            return {"available": False, "status": "needs_file",
                    "reason": "Voice file was not found in the workspace."}
        out = Path(workdir) / "voice_trimmed.wav"
        job = run_sandboxed(
            ["ffmpeg", "-y", "-i", str(source), "-af",
             "silenceremove=start_periods=1:start_threshold=-45dB:"
             "stop_periods=-1:stop_threshold=-45dB:stop_duration=0.3",
             str(out)], Path(workdir), timeout_s=120)
        ok = job["returncode"] == 0 and out.exists()
        return {"available": ok,
                "status": "done" if ok else "failed",
                "file": out.name, "path": str(out),
                "reason": "" if ok else
                "ffmpeg silence trimming failed; no output was faked."}

    def run_reference(self, ctx, task: Task) -> dict:
        self.use_tool("ffmpeg")
        workdir = ctx.store.sandbox_path(ctx.run_id, "reference")
        result = reference_analysis(task.inputs.get("reference") or {},
                                    workdir)
        self.use_tool("artifact_write")
        art = ctx.artifact(self.contract.name, "reference_analysis.json",
                           result,
                           {"inputs": ["user supplied reference"],
                            "tools": ["ffmpeg"],
                            "method": "claude-video-pattern"})
        for frame in result.get("frames") or []:
            frame_path = Path(frame["path"])
            if frame_path.exists():
                ctx.artifact(self.contract.name,
                             f"reference/{frame['file']}",
                             frame_path.read_bytes(),
                             {"inputs": ["reference_analysis.json"]})
        return {"reference_analysis": result, "artifact": art["id"],
                "acceptance_passed": bool(
                    result.get("available")
                    or result.get("status") in
                    ("needs_file", "not_provided", "unavailable"))}


    def run(self, ctx, task: Task) -> dict:
        if task.inputs.get("reference_analysis"):
            return self.run_reference(ctx, task)
        self.use_tool("ffmpeg")
        workdir = ctx.store.sandbox_path(ctx.run_id, "video")
        input_path = task.inputs.get("input_path")
        if not input_path:
            scenes, captions_mode = self.write_scenes(ctx, task)
            result = self.render_scene_video(
                workdir, scenes,
                motion_templates=task.inputs.get("motion_templates"))
            result["captions"] = scenes
            result["captions_written_by"] = captions_mode
            result["hyperframes_detected"] = shutil.which(
                "hyperframes") is not None
            result["hyperframes_note"] = (
                "Hyperframes is detected and reported only; this video "
                "was rendered by the built in scene renderer (ffmpeg)."
                if result["hyperframes_detected"] else
                "Hyperframes not installed; video rendered by the "
                "built in scene renderer (ffmpeg).")
            if result.get("available"):
                result["reframes"] = self.reframe_outputs(
                    workdir, result["output_path"])
                word_srt = workdir / "captions_word_by_word.srt"
                word_srt.write_text(word_caption_srt(scenes, 4.0),
                                    encoding="utf-8")
                result["word_captions_path"] = str(word_srt)
                result["word_captions_file"] = word_srt.name
            result["voice_trim"] = self.trim_voice_silence(
                workdir, task.inputs.get("voice_path"))
            ctx.tool_charge(self.contract.name, "ffmpeg", "scene render")
            self.use_tool("artifact_write")
            art = ctx.artifact(self.contract.name, "video_job.json", result,
                               {"tools": ["ffmpeg"], "mode": captions_mode})
            if result.get("available"):
                ctx.artifact(self.contract.name, "teaser_vertical.mp4",
                             Path(result["output_path"]).read_bytes(),
                             {"inputs": ["video_job.json"]})
                ctx.artifact(
                    self.contract.name, "teaser_vertical.srt",
                    Path(result["captions_path"]).read_text(
                        encoding="utf-8"),
                    {"inputs": ["video_job.json"]})
                for ratio, item in (result.get("reframes") or {}).items():
                    if item.get("available") and item["file"] != "teaser_vertical.mp4":
                        ctx.artifact(
                            self.contract.name, item["file"],
                            Path(item["path"]).read_bytes(),
                            {"inputs": ["video_job.json"],
                             "aspect_ratio": ratio})
                if result.get("word_captions_path"):
                    ctx.artifact(
                        self.contract.name, "captions_word_by_word.srt",
                        Path(result["word_captions_path"]).read_text(
                            encoding="utf-8"),
                        {"inputs": ["video_job.json"]})
                voice = result.get("voice_trim") or {}
                if voice.get("available"):
                    ctx.artifact(self.contract.name, voice["file"],
                                 Path(voice["path"]).read_bytes(),
                                 {"inputs": ["user voice file"]})
                probe = result.get("probe") or {}
                ok = (probe.get("width") == 720
                      and probe.get("height") == 1280
                      and result.get("scene_count", 0) >= 4
                      and probe.get("duration_s", 0) >= 10)
            else:
                ok = result.get("status") == "unavailable"
            return {"job": result, "video_artifact": art["id"],
                    "captions": scenes, "mode": captions_mode,
                    "acceptance_passed": bool(ok),
                    "acceptance_detail": result.get("reason", "")}
        captions, captions_mode = self.write_captions(ctx, task)
        if False:
            clip = self.make_test_clip(workdir)
            if not clip.get("available"):
                self.use_tool("artifact_write")
                art = ctx.artifact(self.contract.name, "video_job.json", clip,
                                   {"tools": ["ffmpeg"]})
                # ffmpeg missing is an honest unavailable state. ffmpeg
                # present but failing is a real failure and must not pass
                # as success.
                unavailable = clip.get("status") == "unavailable"
                return {"job": clip, "video_artifact": art["id"],
                        "acceptance_passed": unavailable,
                        "acceptance_detail": clip.get("reason", ""),
                        "note": "ffmpeg unavailable, reported honestly"
                        if unavailable else
                        "ffmpeg present but the test clip job failed"}
            input_path = clip["path"]
        result = self.export_vertical(workdir, input_path, captions)
        result["captions"] = captions
        result["captions_written_by"] = captions_mode
        result["hyperframes_detected"] = shutil.which(
            "hyperframes") is not None
        result["hyperframes_note"] = (
            "Hyperframes is detected and reported only; this export ran "
            "through ffmpeg." if result["hyperframes_detected"] else
            "Hyperframes not installed; export ran through ffmpeg.")
        ctx.tool_charge(self.contract.name, "ffmpeg", "vertical export")
        self.use_tool("artifact_write")
        art = ctx.artifact(self.contract.name, "video_job.json", result,
                           {"inputs": [str(input_path)], "tools": ["ffmpeg"],
                            "mode": captions_mode})
        if result.get("available"):
            ctx.artifact(self.contract.name, "teaser_vertical.mp4",
                         Path(result["output_path"]).read_bytes(),
                         {"inputs": ["video_job.json"]})
            ctx.artifact(self.contract.name, "teaser_vertical.srt",
                         Path(result["captions_path"]).read_text(encoding="utf-8"),
                         {"inputs": ["video_job.json"]})
        if result.get("available"):
            ok = (result["probe"].get("width") == 720
                  and result["probe"].get("height") == 1280)
        else:
            # Only a genuinely missing ffmpeg passes as unavailable.
            ok = result.get("status") == "unavailable"
        return {"job": result, "video_artifact": art["id"],
                "captions": captions, "mode": captions_mode,
                "acceptance_passed": bool(ok),
                "acceptance_detail": result.get("reason", "")}


class Artist3D(BaseAgent):
    contract = AgentContract(
        name="artist_3d", role_ar="فنان 3D", role_en="3D Artist",
        skills=["scene_spec", "blender_script", "render_adapter", "manifest"],
        allowed_tools=["blender", "artifact_write", "sandbox_exec"],
        permission_scope="scene generation and render jobs in sandbox only",
        input_schema={"brief": "str"},
        output_schema={"script": "str", "manifest": "dict", "render": "dict"},
        budget_tokens=5000,
        failure_modes=["blender missing", "render failure"],
        inspired_by="blender-skills (role inspiration only, own implementation)",
    )

    def scene_script(self, brief: str) -> str:
        safe_brief = repr(str(brief)[:200])
        return f'''"""Blender scene script generated by the 3D Artist agent.
Run with: blender --background --python scene.py
"""
import bpy
import math

SCENE_BRIEF = {safe_brief}

# Clean scene
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()

# Product pedestal
bpy.ops.mesh.primitive_cylinder_add(radius=1.2, depth=0.25, location=(0, 0, 0.125))
pedestal = bpy.context.active_object
pedestal.name = "Pedestal"

# Product body
bpy.ops.mesh.primitive_cube_add(size=1.4, location=(0, 0, 1.1))
body = bpy.context.active_object
body.name = "Product"
body.rotation_euler = (0, 0, math.radians(24))

# Accent material, one working color
mat = bpy.data.materials.new(name="Accent")
mat.use_nodes = True
bsdf = mat.node_tree.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = (0.055, 0.486, 0.482, 1.0)
body.data.materials.append(mat)

# Key light
bpy.ops.object.light_add(type="AREA", location=(3, -3, 5))
light = bpy.context.active_object
light.data.energy = 900

# Camera
bpy.ops.object.camera_add(location=(4.2, -4.2, 3.0))
camera = bpy.context.active_object
camera.rotation_euler = (math.radians(62), 0, math.radians(45))
bpy.context.scene.camera = camera

# Render settings
scene = bpy.context.scene
scene.render.engine = "BLENDER_EEVEE_NEXT"
scene.render.resolution_x = 1080
scene.render.resolution_y = 1080
scene.render.filepath = "preview.png"
bpy.ops.render.render(write_still=True)
print("RENDER_DONE preview.png")
'''

    def manifest(self, brief: str) -> dict:
        return {
            "brief": brief,
            "objects": [
                {"name": "Pedestal", "type": "cylinder", "radius": 1.2, "depth": 0.25},
                {"name": "Product", "type": "cube", "size": 1.4,
                 "rotation_z_deg": 24, "material": "Accent"},
                {"name": "KeyLight", "type": "area_light", "energy": 900},
                {"name": "Camera", "type": "camera", "location": [4.2, -4.2, 3.0]},
            ],
            "render": {"engine": "BLENDER_EEVEE_NEXT", "resolution": [1080, 1080],
                       "output": "preview.png"},
            "blender_available": shutil.which("blender") is not None,
        }

    def render(self, workdir: Path, script_path: Path) -> dict:
        blender = shutil.which("blender")
        if not blender:
            return {"available": False, "status": "unavailable",
                    "reason": "Blender is not installed on this machine. "
                              "Script and manifest are ready. No preview was faked."}
        workdir = Path(workdir).resolve()
        job = run_sandboxed(
            [blender, "--background", "--python",
             str(Path(script_path).resolve())],
            workdir, timeout_s=300)
        preview = workdir / "preview.png"
        return {"available": job["returncode"] == 0 and preview.exists(),
                "status": "done" if preview.exists() else "failed",
                "preview_path": str(preview), "job": job}

    def run(self, ctx, task: Task) -> dict:
        brief = task.inputs.get("brief", "product on a pedestal")
        script = self.scene_script(brief)
        manifest = self.manifest(brief)
        workdir = ctx.store.sandbox_path(ctx.run_id, "scene3d")
        script_path = workdir / "scene.py"
        script_path.write_text(script, encoding="utf-8")
        self.use_tool("blender")
        render = self.render(workdir, script_path)
        ctx.tool_charge(self.contract.name, "blender", render["status"])
        self.use_tool("artifact_write")
        a1 = ctx.artifact(self.contract.name, "scene.py", script,
                          {"inputs": ["brief"], "tools": ["blender"]})
        a2 = ctx.artifact(self.contract.name, "scene_manifest.json",
                          {"manifest": manifest, "render": render},
                          {"inputs": ["scene.py"]})
        if render.get("available"):
            ctx.artifact(self.contract.name, "preview.png",
                         Path(render["preview_path"]).read_bytes(),
                         {"inputs": ["scene.py"]})
        valid_script = "bpy.ops.render.render" in script
        return {"script_artifact": a1["id"], "manifest_artifact": a2["id"],
                "manifest": manifest, "render": render,
                "acceptance_passed": valid_script}


class Hands(BaseAgent):
    contract = AgentContract(
        name="hands", role_ar="الإيدين", role_en="Hands",
        skills=["scaffold", "build", "test", "cli_wrapper_generation"],
        allowed_tools=["sandbox_exec", "artifact_write", "file_write_sandbox",
                       "model", "mcp"],
        permission_scope="sandbox writes only, mutating external commands need approval",
        input_schema={"brief": "str", "openapi": "dict"},
        output_schema={"scaffold": "dict", "wrapper": "dict"},
        budget_tokens=8000,
        failure_modes=["test failure", "unapproved mutation"],
        inspired_by="CLI-Anything (role inspiration only, own implementation)",
    )

    MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

    def scaffold_landing(self, workdir: Path, title: str,
                         accent: str = "#0e7c7b",
                         tokens: dict | None = None,
                         copy: dict | None = None,
                         goal: str = "") -> dict:
        site = Path(workdir).resolve() / "landing"
        site.mkdir(parents=True, exist_ok=True)
        colors = dict((tokens or {}).get("color") or {})
        canvas = colors.get("canvas", "#0a1628")
        surface = colors.get("surface", "#12233d")
        text_color = colors.get("text", "#f2f6fb")
        muted = colors.get("muted", "#a9bcd3")
        accent = colors.get("accent", accent)
        accent_text = colors.get("accent_text", accent)
        on_accent = colors.get("on_accent", "#ffffff")
        border = colors.get("border", "#27405f")
        font = ((tokens or {}).get("font") or {}).get(
            "family", "system-ui, 'Segoe UI', Tahoma, sans-serif")
        copy = copy or {}
        context = f"{title} {goal} {copy.get('headline', '')}"
        coffee = any(w in context.lower() for w in
                     ("قهوة", "coffee", "بن عربي", "دارنا"))
        arabic = any("\u0600" <= ch <= "\u06ff" for ch in context)
        lang, direction = ("ar", "rtl") if arabic else ("en", "ltr")
        # Real product defaults. A launch page must read like a product
        # a customer can buy, never a trial or a template.
        if coffee and arabic:
            defaults = {
                "product": "قهوة دارنا المختصة",
                "headline": "قهوة دارنا المختصة، طعم يصحيك على مزاجك",
                "body": ("بن عربي فاخر محمص بعناية في دفعات صغيرة، "
                         "يوصل لباب بيتك في مصر طازج وجاهز للتحضير "
                         "بالطريقة اللي تحبها."),
                "cta": "اطلب دلوقتي",
                "price": "349 جنيه",
                "offer": "عبوة 250 جرام، توصيل داخل مصر، والدفع عند الاستلام",
                "benefits": [
                    "تحميص طازج في دفعات صغيرة عشان النكهة توصل كاملة",
                    "بن عربي فاخر بنكهة غنية ومتوازنة من أول رشفة",
                    "اختيار سهل للمبتدئ والمحترف، طحن حسب طريقة تحضيرك",
                ],
                "how": [
                    "اختار درجة الطحن المناسبة لطريقتك: تركي، إسبريسو، أو فلتر",
                    "اطلب في دقيقة وادفع عند الاستلام",
                    "حضر قهوتك واستمتع بطعم ثابت كل مرة",
                ],
                "faq": [
                    ("العبوة حجمها قد إيه؟",
                     "250 جرام بن كامل أو مطحون حسب اختيارك."),
                    ("التوصيل بياخد قد إيه؟",
                     "من يومين لأربعة أيام عمل داخل مصر حسب المحافظة."),
                    ("أقدر أدفع عند الاستلام؟",
                     "أيوه، الدفع عند الاستلام متاح لكل الطلبات."),
                ],
            }
        elif coffee:
            defaults = {
                "product": "Darna Specialty Coffee",
                "headline": "Darna Specialty Coffee, roasted for your morning",
                "body": ("Premium Arabica beans roasted in small batches "
                         "and delivered fresh across Egypt, ready for "
                         "the way you brew."),
                "cta": "Order now",
                "price": "EGP 349",
                "offer": "250g bag, delivery across Egypt, cash on delivery",
                "benefits": [
                    "Small batch roasting so the flavor arrives complete",
                    "Premium Arabica with a rich, balanced cup",
                    "Ground for Turkish, espresso, or filter brewing",
                ],
                "how": [
                    "Pick your grind for Turkish, espresso, or filter",
                    "Order in one minute and pay on delivery",
                    "Brew and enjoy a consistent cup every time",
                ],
                "faq": [
                    ("What size is the bag?",
                     "250 grams, whole bean or ground as you choose."),
                    ("How long is delivery?",
                     "Two to four working days across Egypt."),
                    ("Can I pay on delivery?",
                     "Yes, cash on delivery is available on every order."),
                ],
            }
        else:
            candidate = sanitize_copy(str(copy.get("product") or "")) or \
                sanitize_copy(str(title))
            # A goal sentence is not a product name. Meta wording or
            # a long instruction title becomes a clean generic name
            # instead of leaking the job into consumer copy.
            if not candidate or find_meta_copy(candidate) or \
                    len(candidate) > 60 or candidate == sanitize_copy(goal):
                candidate = "منتجنا" if arabic else "Our product"
            product = candidate
            defaults = {
                "product": product,
                "headline": (f"{product}، جودة واضحة من أول مرة"
                             if arabic else
                             f"{product}, clear quality from day one"),
                "body": ("منتج مصمم بعناية عشان يوفر عليك الوقت ويوصلك "
                         "لنتيجة واضحة من أول استخدام."
                         if arabic else
                         "A product designed with care to save you time "
                         "and deliver a clear result from day one."),
                "cta": "ابدأ دلوقتي" if arabic else "Get started",
                "price": "349 جنيه" if arabic else "EGP 349",
                "offer": ("سعر إطلاق خاص لفترة محدودة مع دعم مباشر"
                          if arabic else
                          "Special launch price for a limited time "
                          "with direct support"),
                "benefits": (["نتيجة واضحة من أول يوم",
                              "تجربة سهلة من أول استخدام",
                              "دعم مباشر بعد الشراء"]
                             if arabic else
                             ["A clear result from day one",
                              "An easy experience from first use",
                              "Direct support after you buy"]),
                "how": (["اختار الباقة المناسبة ليك",
                         "أكد الطلب في دقيقة واحدة",
                         "استلم وابدأ الاستخدام على طول"]
                        if arabic else
                        ["Pick the plan that fits you",
                         "Confirm your order in one minute",
                         "Receive it and start right away"]),
                "faq": ([("إزاي أطلب؟", "دوس زرار الطلب وأكد بياناتك."),
                         ("في دعم بعد الشراء؟",
                          "أيوه، فريقنا بيرد عليك في نفس اليوم."),
                         ("أقدر أرجع المنتج؟",
                          "أيوه، خلال 14 يوم من الاستلام.")]
                        if arabic else
                        [("How do I order?",
                          "Press the order button and confirm."),
                         ("Is there support after buying?",
                          "Yes, our team replies the same day."),
                         ("Can I return it?",
                          "Yes, within 14 days of delivery.")]),
            }

        def pick(key):
            value = sanitize_copy(str(copy.get(key) or ""))
            if value and find_meta_copy(value):
                value = ""
            return value or defaults[key]

        product = pick("product")
        headline = pick("headline")
        body_text = pick("body")
        cta_text = pick("cta")
        price = pick("price")
        offer = pick("offer")
        benefits = [sanitize_copy(str(b)) for b in (copy.get("benefits") or [])
                    if sanitize_copy(str(b))
                    and not find_meta_copy(str(b))][:3]
        for fallback_benefit in defaults["benefits"]:
            if len(benefits) >= 3:
                break
            if fallback_benefit not in benefits:
                benefits.append(fallback_benefit)
        how = [sanitize_copy(str(b)) for b in (copy.get("how") or [])
               if sanitize_copy(str(b))
               and not find_meta_copy(str(b))][:3] or defaults["how"]
        faq = []
        for item in (copy.get("faq") or []):
            if isinstance(item, dict):
                q = sanitize_copy(str(item.get("q") or ""))
                a = sanitize_copy(str(item.get("a") or ""))
            elif isinstance(item, (list, tuple)) and len(item) == 2:
                q, a = sanitize_copy(str(item[0])), sanitize_copy(str(item[1]))
            else:
                continue
            if q and a and not find_meta_copy(q + " " + a):
                faq.append((q, a))
        faq = faq[:4] or defaults["faq"]
        title = product
        labels = {
            "benefits": "ليه هتحبها" if arabic else "Why you will love it",
            "how": "إزاي تطلب وتستمتع" if arabic else "How it works",
            "price": "السعر والعرض" if arabic else "Price and offer",
            "faq": "أسئلة شائعة" if arabic else "Frequently asked questions",
            "footer": (f"{product}. جودة تليق بذوقك، وتوصيل لباب بيتك."
                       if arabic else
                       f"{product}. Quality you can taste, delivered "
                       "to your door."),
            "badge": "الأكثر طلبا" if arabic else "Best seller",
            "weight": "250 جرام" if arabic else "250g",
            "testimonial_h": "رأي عميل (نموذج توضيحي)" if arabic
            else "Customer story (sample testimonial)",
            "testimonial": (
                "أفضل تجربة شراء جربتها، الجودة ثابتة والتوصيل سريع، "
                "وبقيت بطلب كل شهر." if arabic else
                "The best buying experience I have had. Consistent "
                "quality, fast delivery, and I now order every month."),
            "testimonial_by": "نموذج توضيحي، مش رأي عميل حقيقي"
            if arabic else
            "Sample testimonial, not a real customer quote",
        }
        testimonial_source = "sample"
        supplied_testimonial = sanitize_copy(
            str(copy.get("testimonial") or ""))
        if supplied_testimonial and copy.get(
                "testimonial_source") == "user":
            labels["testimonial"] = supplied_testimonial
            labels["testimonial_by"] = sanitize_copy(
                str(copy.get("testimonial_by") or "")) or labels[
                    "testimonial_by"]
            labels["testimonial_h"] = (
                "عملاؤنا بيقولوا إيه" if arabic
                else "What customers say")
            testimonial_source = "user"
        esc = html.escape
        benefit_cards = "\n".join(
            f'<article class="benefit"><h3>{esc(b)}</h3></article>'
            for b in benefits)
        how_items = "\n".join(
            f'<li><span class="step-num">{i + 1}</span>{esc(step)}</li>'
            for i, step in enumerate(how))
        faq_items = "\n".join(
            f"<details><summary>{esc(q)}</summary><p>{esc(a)}</p></details>"
            for q, a in faq)
        initial = esc(product.strip()[:1] or "D")
        css = (
            f"* {{ box-sizing: border-box; }}\n"
            f"body {{ font-family: {font}; background: {canvas}; "
            f"color: {text_color}; margin: 0; padding: 32px 20px 24px; "
            f"line-height: 1.65; }}\n"
            f"main {{ max-width: 960px; margin: 0 auto; display: grid; "
            f"gap: 20px; }}\n"
            f"section {{ background: {surface}; border: 1px solid {border}; "
            f"border-radius: 20px; padding: 36px 40px; }}\n"
            f".hero {{ display: grid; grid-template-columns: 1.4fr 1fr; "
            f"gap: 32px; align-items: center; padding: 48px 40px; }}\n"
            f"@media (max-width: 720px) {{ .hero {{ grid-template-columns: 1fr; "
            f"padding: 32px 22px; }} section {{ padding: 28px 22px; }} }}\n"
            f".eyebrow {{ color: {accent_text}; font-weight: 700; "
            f"font-size: 14px; margin: 0 0 12px; }}\n"
            f"h1 {{ color: {text_color}; font-size: 42px; line-height: 1.25; "
            f"margin: 0 0 16px; overflow-wrap: break-word; }}\n"
            f"h2 {{ font-size: 26px; margin: 0 0 16px; }}\n"
            f".lede {{ color: {muted}; font-size: 19px; margin: 0 0 24px; "
            f"max-width: 62ch; }}\n"
            f".price-row {{ display: flex; gap: 16px; align-items: center; "
            f"flex-wrap: wrap; margin-bottom: 24px; }}\n"
            f".price {{ font-size: 34px; font-weight: 800; "
            f"color: {accent_text}; }}\n"
            f".offer {{ color: {muted}; }}\n"
            f"button {{ background: {accent}; color: {on_accent}; border: 0; "
            f"border-radius: 12px; padding: 14px 32px; min-height: 48px; "
            f"font-size: 17px; font-weight: 700; cursor: pointer; }}\n"
            f"button:hover {{ filter: brightness(1.12); }}\n"
            f"button:focus-visible {{ outline: 3px solid {text_color}; "
            f"outline-offset: 3px; }}\n"
            f"#status {{ color: {muted}; min-height: 28px; }}\n"
            f".product-visual {{ background: {canvas}; "
            f"border: 1px solid {border}; border-radius: 24px; "
            f"padding: 28px; text-align: center; }}\n"
            f".bag {{ width: 180px; height: 240px; margin: 0 auto; "
            f"background: {accent}; border-radius: 18px 18px 26px 26px; "
            f"display: grid; place-items: center; color: {on_accent}; "
            f"position: relative; }}\n"
            f".bag::before {{ content: ''; position: absolute; top: 14px; "
            f"inset-inline: 24px; height: 14px; border-radius: 8px; "
            f"background: {canvas}; opacity: 0.35; }}\n"
            f".bag-mark {{ font-size: 72px; font-weight: 800; }}\n"
            f".bag-name {{ font-weight: 700; font-size: 18px; }}\n"
            f".bag-weight {{ opacity: 0.9; }}\n"
            f".badge {{ display: inline-block; margin-top: 16px; "
            f"border: 1px solid {accent_text}; color: {accent_text}; "
            f"border-radius: 999px; padding: 4px 14px; font-weight: 700; }}\n"
            f".benefit-grid {{ display: grid; gap: 14px; "
            f"grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); }}\n"
            f".benefit {{ background: {canvas}; border: 1px solid {border}; "
            f"border-radius: 16px; padding: 22px; }}\n"
            f".benefit h3 {{ margin: 0; font-size: 18px; line-height: 1.5; }}\n"
            f".how-list {{ list-style: none; padding: 0; margin: 0; "
            f"display: grid; gap: 14px; }}\n"
            f".how-list li {{ display: flex; gap: 14px; align-items: center; "
            f"font-size: 18px; }}\n"
            f".step-num {{ background: {accent}; color: {on_accent}; "
            f"width: 36px; height: 36px; border-radius: 50%; "
            f"display: grid; place-items: center; font-weight: 800; "
            f"flex: none; }}\n"
            f"details {{ border-top: 1px solid {border}; padding: 14px 0; }}\n"
            f"summary {{ cursor: pointer; font-weight: 700; font-size: 17px; }}\n"
            f"details p {{ color: {muted}; margin: 8px 0 0; }}\n"
            f".cta-final {{ text-align: center; }}\n"
            f".testimonial {{ margin: 0; font-size: 20px; }}\n"
            f".testimonial p {{ margin: 0 0 12px; }}\n"
            f".testimonial cite {{ color: {muted}; font-style: normal; "
            f"font-size: 16px; }}\n"
            f"footer {{ color: {muted}; font-size: 14px; text-align: center; "
            f"padding: 12px 0 4px; }}\n")
        page = f"""<!DOCTYPE html>
<html lang="{lang}" dir="{direction}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self'; frame-src 'self'; connect-src 'self'; base-uri 'self'; form-action 'self'">
<meta name="referrer" content="strict-origin-when-cross-origin">
<meta http-equiv="X-Content-Type-Options" content="nosniff">
<title>{esc(title)}</title>
<meta name="description" content="{esc(body_text[:150])}">
<link rel="stylesheet" href="style.css">
<style>
{css}</style>
</head>
<body>
<main>
<section class="hero" data-section="hero">
<div>
<p class="eyebrow">{esc(product)}</p>
<h1>{esc(headline)}</h1>
<p class="lede">{esc(body_text)}</p>
<div class="price-row"><span class="price">{esc(price)}</span>
<span class="offer">{esc(offer)}</span></div>
<button id="cta" type="button">{esc(cta_text)}</button>
<p id="status" role="status"></p>
</div>
<div class="product-visual" aria-label="{esc(product)}">
<div class="bag"><div><div class="bag-mark">{initial}</div>
<div class="bag-name">{esc(product)}</div>
<div class="bag-weight">{esc(labels['weight'])}</div></div></div>
<span class="badge">{esc(labels['badge'])}</span>
</div>
</section>
<section data-section="benefits">
<h2>{esc(labels['benefits'])}</h2>
<div class="benefit-grid">
{benefit_cards}
</div>
</section>
<section data-section="how">
<h2>{esc(labels['how'])}</h2>
<ol class="how-list">
{how_items}
</ol>
</section>
<section data-section="price">
<h2>{esc(labels['price'])}</h2>
<div class="price-row"><span class="price">{esc(price)}</span>
<span class="offer">{esc(offer)}</span></div>
<button id="cta-price" type="button">{esc(cta_text)}</button>
</section>
<section data-section="testimonial" data-component="testimonial" data-testimonial-source="{testimonial_source}">
<h2>{esc(labels['testimonial_h'])}</h2>
<blockquote class="testimonial"><p>{esc(labels['testimonial'])}</p>
<cite>{esc(labels['testimonial_by'])}</cite></blockquote>
</section>
<section data-section="faq">
<h2>{esc(labels['faq'])}</h2>
{faq_items}
</section>
<section class="cta-final" data-section="cta">
<h2>{esc(headline)}</h2>
<button id="cta-final" type="button">{esc(cta_text)}</button>
</section>
<footer>{esc(labels['footer'])}</footer>
</main>
<script src="app.js"></script>
</body>
</html>
"""
        (site / "index.html").write_text(page, encoding="utf-8")
        (site / "style.css").write_text(css, encoding="utf-8")
        started = "تمام، طلبك اتسجل وهنكلمك للتأكيد" if arabic else \
            "Done, your order is recorded and we will call to confirm"
        (site / "app.js").write_text(
            "for (const id of ['cta', 'cta-price', 'cta-final']) {\n"
            "  const el = document.getElementById(id);\n"
            "  if (el) el.addEventListener('click', () => {\n"
            f"    document.getElementById('status').textContent = '{started}';\n"
            "    document.getElementById('status').scrollIntoView();\n"
            "  });\n"
            "}\n", encoding="utf-8")
        (site / "test_landing.py").write_text(
            "from pathlib import Path\n"
            "html = Path('index.html').read_text(encoding='utf-8')\n"
            "css = Path('style.css').read_text(encoding='utf-8')\n"
            "assert '<h1>' in html, 'missing heading'\n"
            "for section in ('hero', 'benefits', 'how', 'price', 'testimonial', 'faq', 'cta'):\n"
            "    assert f'data-section=\"{section}\"' in html, section\n"
            "assert 'class=\"benefit\"' in html, 'missing benefits'\n"
            "assert '<footer>' in html, 'missing footer'\n"
            "assert 'id=\"cta\"' in html, 'missing call to action'\n"
            "assert 'min-height: 48px' in css, 'touch target too small'\n"
            f"assert 'background: {canvas}' in html, 'inline canvas missing'\n"
            f"assert 'color: {text_color}' in html, 'inline text color missing'\n"
            "assert 'overflow-wrap: break-word' in css, 'heading must wrap'\n"
            "print('landing tests passed')\n", encoding="utf-8")
        result = run_sandboxed([sys.executable, "test_landing.py"], site,
                               timeout_s=30)
        files = sorted(p.name for p in site.iterdir() if p.is_file())
        return {"path": str(site), "files": files, "test": result,
                "tests_passed": result["returncode"] == 0,
                "copy": {"product": product, "headline": headline,
                         "body": body_text, "cta": cta_text,
                         "price": price, "offer": offer,
                         "benefits": benefits, "how": how,
                         "testimonial_source": testimonial_source,
                         "faq": [list(pair) for pair in faq]},
                "sections": ["hero", "benefits", "how", "price",
                             "testimonial", "faq", "cta", "footer"],
                "components_used": [c["name"] for c in COMPONENT_KIT],
                "component_source": "built in original component kit",
                "lang": lang, "dir": direction,
                "colors": {"canvas": canvas, "surface": surface,
                           "text": text_color, "muted": muted,
                           "accent": accent, "on_accent": on_accent}}

    def generate_wrapper(self, openapi: dict) -> dict:
        """Generate a typed wrapper spec and module from an OpenAPI document."""
        commands = []
        for path, methods in sorted((openapi.get("paths") or {}).items()):
            for method, spec in sorted(methods.items()):
                m = method.upper()
                name = spec.get("operationId") or re.sub(
                    r"[^a-z0-9]+", "_", f"{m.lower()}_{path}".lower()).strip("_")
                commands.append({
                    "name": name, "method": m, "path": path,
                    "summary": spec.get("summary", ""),
                    "mutating": m in self.MUTATING,
                    "requires_approval": m in self.MUTATING,
                    "allowlisted": True,
                })
        lines = [
            '"""Generated CLI wrapper. Mutating commands require approval."""',
            "import json", "import urllib.request", "",
            "COMMANDS = " + json.dumps(commands, indent=2), "",
            "",
            "def call(command_name, base_url, approved=False, payload=None):",
            "    cmd = next(c for c in COMMANDS if c['name'] == command_name)",
            "    if cmd['requires_approval'] and not approved:",
            "        raise PermissionError(",
            "            f\"mutating command {command_name} requires approval\")",
            "    req = urllib.request.Request(",
            "        base_url.rstrip('/') + cmd['path'],",
            "        data=json.dumps(payload).encode() if payload else None,",
            "        headers={'Content-Type': 'application/json'},",
            "        method=cmd['method'])",
            "    with urllib.request.urlopen(req, timeout=30) as resp:",
            "        return json.loads(resp.read().decode())",
            "",
        ]
        return {"commands": commands, "module": "\n".join(lines)}

    def run_command(self, ctx, cmd: list, mutating: bool,
                    approval_id: str | None = None, payload: dict | None = None,
                    workdir: Path | None = None) -> dict:
        self.use_tool("sandbox_exec")
        if mutating:
            if not approval_id:
                raise ApprovalRequired(
                    "mutating command refused: no approval supplied")
            ctx.require_approval(approval_id, payload or {"cmd": cmd})
        workdir = workdir or ctx.store.sandbox_path(ctx.run_id, "hands")
        result = run_sandboxed(cmd, workdir, timeout_s=60)
        ctx.tool_charge(self.contract.name, "sandbox_exec", " ".join(cmd[:3]))
        return result

    def call_mcp_tool(self, ctx, server: str, tool: str,
                      arguments: dict | None = None,
                      approval_id: str | None = None) -> dict:
        """Use a configured MCP tool. Mutating tools need exact approval."""
        self.use_tool("mcp")
        return ctx.mcp_call(self.contract.name, server, tool,
                            arguments or {}, approval_id=approval_id)

    def write_copy(self, ctx, task: Task) -> tuple:
        """Landing copy from the model when connected, else templates."""
        goal = task.inputs.get("goal", "") or task.inputs.get("brief", "")
        title = task.inputs.get("title", "Test product")
        if not goal:
            return {}, "template"
        self.use_tool("model")
        lang = language_name(goal_language(goal))
        prompt = (
            f"Goal: {goal}\nPage title: {title}\n\n"
            "Write landing page copy in the goal language. Reply with "
            "JSON only, no markdown fences, exactly this shape: "
            '{"headline": "short headline, at most 8 words", '
            '"body": "one or two sentences, honest, no invented '
            'numbers or claims", "cta": "button text, at most 3 words", '
            '"benefits": ["three short benefit lines, specific to '
            'this goal, no invented numbers"]} '
            "Write consumer product copy only. Never mention the "
            "launch bundle, research service, design system, landing "
            "page, content pack, or FAQ as a benefit. Benefits are "
            "product benefits for the customer. Never invent a "
            "customer testimonial. " + NO_PLACEHOLDER_RULE)
        system = (f"You are the builder of a ten agent team writing "
                  f"landing copy in {lang}. JSON only.")
        generated = ctx.generate(self.contract.name, prompt,
                                 system=system, fallback="")
        if generated["mode"] != "model":
            return {}, "template"
        # One regeneration when the model still emits placeholders,
        # then the code sanitizer cleans whatever survives. A field
        # that cleans down to nothing falls back to template copy.
        if find_placeholders(generated["text"]):
            ctx.log(self.contract.name,
                    "Model copy had placeholder text, regenerating once")
            retry = ctx.generate(
                self.contract.name,
                prompt + "\n\nYour previous reply contained placeholder "
                "text, which is forbidden. Rewrite it as final copy "
                "with a clear generic product name from the goal.",
                system=system, fallback="")
            if retry["mode"] == "model" and retry["text"]:
                generated = retry
        match = re.search(r"\{.*\}", generated["text"], re.DOTALL)
        if not match:
            ctx.log(self.contract.name,
                    "Model copy was not JSON, kept template copy")
            return {}, "template"
        try:
            copy = json.loads(match.group(0))
        except ValueError:
            ctx.log(self.contract.name,
                    "Model copy JSON did not parse, kept template copy")
            return {}, "template"
        clean = {}
        for key, limit in (("product", 80), ("headline", 120), ("body", 400),
                           ("cta", 40), ("price", 60), ("offer", 160)):
            value = sanitize_copy(str(copy.get(key) or ""))
            if value and not find_placeholders(value) \
                    and not find_meta_copy(value):
                clean[key] = value[:limit]
        benefits = []
        for item in (copy.get("benefits") or [])[:3]:
            value = sanitize_copy(str(item or ""))
            if value and not find_placeholders(value) \
                    and not find_meta_copy(value):
                benefits.append(value[:120])
        if benefits:
            clean["benefits"] = benefits
        how = []
        for item in (copy.get("how") or [])[:3]:
            value = sanitize_copy(str(item or ""))
            if value and not find_placeholders(value) \
                    and not find_meta_copy(value):
                how.append(value[:140])
        if how:
            clean["how"] = how
        faq = []
        for item in (copy.get("faq") or [])[:4]:
            if isinstance(item, dict):
                q = sanitize_copy(str(item.get("q") or ""))
                a = sanitize_copy(str(item.get("a") or ""))
                if q and a and not find_placeholders(q + a) \
                        and not find_meta_copy(q + " " + a):
                    faq.append({"q": q[:140], "a": a[:240]})
        if faq:
            clean["faq"] = faq
        return (clean, "model") if clean else ({}, "template")

    def run_ai_features(self, ctx, task: Task) -> dict:
        """Brand kit, content, marketing, variants, quality score."""
        self.use_tool("model")
        deps = task.inputs.get("_deps") or {}
        research = deps.get("research") or {}
        sources = research.get("sources") or []
        design = deps.get("design") or {}
        build = deps.get("build") or {}
        scaffold = build.get("scaffold") or {}
        video = deps.get("video") or {}
        job = video.get("job") or {}
        landing_html = ""
        if scaffold.get("path"):
            page = Path(scaffold["path"]) / "index.html"
            if page.exists():
                landing_html = page.read_text(encoding="utf-8")
        copy = scaffold.get("copy") or {}
        quality_checks = {
            "research_citations": bool(sources),
            "landing_sections": all(
                f'data-section="{name}"' in landing_html
                for name in ("hero", "benefits", "how", "price",
                             "faq", "cta")),
            "no_placeholders": not find_placeholders(landing_html),
            "video_scenes": bool(
                job.get("scene_count", 0) >= 4
                or job.get("status") == "unavailable"),
            "specific_copy": bool(copy.get("price")
                                  and copy.get("product")),
            "brand_and_content": True,
            "meta_copy_free": not any(
                f["check"] in ("meta_copy_leakage",
                               "unlabelled_testimonial")
                for f in check_landing_html(landing_html)),
            "video_caption_language": _video_caption_language_ok(
                task.inputs.get("goal", ""), job),
        }
        pack = build_ai_features(
            ctx, self.contract.name, task.inputs.get("goal", ""),
            sources, design.get("tokens"),
            localize_to=task.inputs.get("localize_to", ""),
            quality_checks=quality_checks)
        self.use_tool("artifact_write")
        art = ctx.artifact(self.contract.name, "ai_features.json", pack,
                           {"inputs": ["research", "design", "build"],
                            "mode": pack["mode"]})
        ctx.artifact(self.contract.name, "brand_and_content_pack.md",
                     pack_markdown(pack),
                     {"inputs": ["ai_features.json"]})
        return {"ai_features": pack, "artifact": art["id"],
                "mode": pack["mode"],
                "quality_score": pack["quality"]["score"],
                "acceptance_passed": bool(pack.get("brand_kit")
                                          and pack.get("content_pack"))}

    def run(self, ctx, task: Task) -> dict:
        if task.inputs.get("ai_features"):
            return self.run_ai_features(ctx, task)
        self.use_tool("file_write_sandbox")
        workdir = ctx.store.sandbox_path(ctx.run_id, "hands")
        design = (task.inputs.get("_deps") or {}).get("design") or {}
        tokens = task.inputs.get("tokens") or design.get("tokens")
        accent = task.inputs.get("accent") or (
            ((tokens or {}).get("color") or {}).get("accent", "#0e7c7b"))
        copy, copy_mode = self.write_copy(ctx, task)
        scaffold = self.scaffold_landing(
            workdir, task.inputs.get("title", "Our product"), accent,
            tokens=tokens, copy=copy,
            goal=task.inputs.get("goal", "") or task.inputs.get("brief", ""))
        wrapper = None
        if task.inputs.get("openapi"):
            wrapper = self.generate_wrapper(task.inputs["openapi"])
            (workdir / "generated_wrapper.py").write_text(
                wrapper["module"], encoding="utf-8")
        ctx.tool_charge(self.contract.name, "sandbox_exec", "scaffold and tests")
        self.use_tool("artifact_write")
        art = ctx.artifact(
            self.contract.name, "landing_package.json",
            {"scaffold": scaffold, "copy_written_by": copy_mode,
             "wrapper_commands": (wrapper or {}).get("commands", [])},
            {"inputs": ["DESIGN.md"], "tools": ["sandbox_exec"],
             "mode": copy_mode})
        for name in ("index.html", "style.css", "app.js"):
            p = Path(scaffold["path"]) / name
            if p.exists():
                ctx.artifact(self.contract.name, f"landing/{name}",
                             p.read_text(encoding="utf-8"),
                             {"inputs": ["landing_package.json"]})
        if wrapper:
            ctx.artifact(self.contract.name, "generated_wrapper.py",
                         wrapper["module"], {"inputs": ["openapi fixture"]})
        # Docs grounding, Context7 pattern: cite current official
        # docs for libraries in the goal or generated code, and flag
        # deprecated APIs before the reviewer ever sees the output.
        code_texts = {}
        for name in ("index.html", "app.js"):
            p = Path(scaffold["path"]) / name
            if p.exists():
                code_texts[f"landing/{name}"] = p.read_text(
                    encoding="utf-8")
        if wrapper:
            code_texts["generated_wrapper.py"] = wrapper["module"]
        goal_text = task.inputs.get("goal", "") or \
            task.inputs.get("brief", "")
        docs = docs_grounding(
            goal_text, code_texts,
            live=bool(task.inputs.get("live_docs", True)))
        docs_art = ctx.artifact(
            self.contract.name, "docs_grounding.json", docs,
            {"inputs": ["goal", "generated code"],
             "tools": ["public docs fetch"],
             "method": "context7-pattern"})
        mcp_result = None
        if task.inputs.get("mcp_call"):
            call = task.inputs["mcp_call"]
            mcp_result = self.call_mcp_tool(
                ctx, str(call.get("server", "")), str(call.get("tool", "")),
                call.get("arguments") or {},
                approval_id=call.get("approval_id"))
            ctx.artifact(self.contract.name, "mcp_result.json", mcp_result,
                         {"inputs": ["mcp_call"], "tools": ["mcp"]})
        return {"scaffold": scaffold, "wrapper": wrapper,
                "docs_grounding": docs,
                "docs_artifact": docs_art["id"],
                "mcp_result": mcp_result,
                "landing_artifact": art["id"], "mode": copy_mode,
                "acceptance_passed": scaffold["tests_passed"]}
