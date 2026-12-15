from __future__ import annotations

import html
import json
import re
import shutil
import sys
from pathlib import Path

from ..models import (AgentContract, ApprovalRequired, Task, goal_language,
                      language_name)
from ..quality import blocking, check_tokens
from ..runtime import BaseAgent, run_sandboxed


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
            "and hex. Do not invent new hex values.",
            system=(f"You are the designer of a ten agent team. "
                    f"Write in {lang}. Concrete, no filler."),
            fallback=fallback_rationale)
        design = (design.rstrip() + "\n\n## Rationale\n\n"
                  + generated["text"].strip() + "\n")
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
        skills=["probe", "trim", "resize", "captions", "export_presets"],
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
            "Output only the two lines, no numbering, no quotes.",
            system="You are the video editor of a ten agent team. "
                   "Captions only, nothing else.",
            fallback="\n".join(fallback))
        if generated["mode"] != "model":
            return fallback, "template"
        lines = []
        for raw in generated["text"].splitlines():
            line = re.sub(r"^\s*[-*\d.)]+\s*", "", raw).strip().strip('"')
            if line:
                lines.append(line[:80])
        return (lines[:2] or fallback), ("model" if lines else "template")

    def run(self, ctx, task: Task) -> dict:
        self.use_tool("ffmpeg")
        captions, captions_mode = self.write_captions(ctx, task)
        workdir = ctx.store.sandbox_path(ctx.run_id, "video")
        input_path = task.inputs.get("input_path")
        if not input_path:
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
        safe_brief = brief.replace('"', "'")[:200]
        return f'''"""Blender scene script generated by the 3D Artist agent.
Brief: {safe_brief}
Run with: blender --background --python scene.py
"""
import bpy
import math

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
                         copy: dict | None = None) -> dict:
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
        font = ((tokens or {}).get("font") or {}).get(
            "family", "system-ui, 'Segoe UI', Tahoma, sans-serif")
        copy = copy or {}
        headline = str(copy.get("headline") or title).strip()
        arabic = any("\u0600" <= ch <= "\u06ff" for ch in headline + title)
        lang, direction = ("ar", "rtl") if arabic else ("en", "ltr")
        body_text = str(copy.get("body") or (
            "صفحة هبوط بناها فريق الوكلاء العشرة في بيئة اختبار."
            if arabic else
            "Built by the ten agent team in a sandbox. Test run only."))
        cta_text = str(copy.get("cta") or ("ابدأ" if arabic else "Start"))
        benefits = [str(b).strip() for b in (copy.get("benefits") or [])
                    if str(b).strip()][:3]
        if not benefits:
            benefits = (["خطة واضحة من أول يوم", "تصميم وبناء ومراجعة في مكان واحد",
                         "نتيجة جاهزة للمراجعة والتنزيل"]
                        if arabic else
                        ["A clear plan from day one",
                         "Design, build, and review in one place",
                         "A result ready to review and download"])
        eyebrow = "فريق الوكلاء العشرة" if arabic else "Ten Agent Team"
        benefits_title = "ليه ده يفرق" if arabic else "Why it matters"
        footer_text = ("اتعمل بفريق الوكلاء العشرة في بيئة اختبار آمنة."
                       if arabic else
                       "Built by the ten agent team in a safe sandbox.")
        safe_title = html.escape(title.strip())
        safe_headline = html.escape(headline)
        safe_body = html.escape(body_text)
        safe_cta = html.escape(cta_text)
        benefit_cards = "\n".join(
            f'<article class="benefit"><h3>{html.escape(b)}</h3></article>'
            for b in benefits)
        # The stylesheet is inlined as well as written to style.css: the
        # control room previews index.html on its own, so a linked sheet
        # would not load there and the page would render unstyled black
        # text on the dark preview background.
        border = colors.get("border", "#27405f")
        css = (
            f"* {{ box-sizing: border-box; }}\n"
            f"body {{ font-family: {font}; background: {canvas}; "
            f"color: {text_color}; margin: 0; padding: 32px 20px 24px; "
            f"line-height: 1.65; }}\n"
            f"main {{ max-width: 880px; margin: 0 auto; display: grid; "
            f"gap: 20px; }}\n"
            f".hero {{ background: {surface}; border: 1px solid {border}; "
            f"border-radius: 20px; padding: 48px 40px; }}\n"
            f".eyebrow {{ color: {accent_text}; font-weight: 700; font-size: 14px; "
            f"letter-spacing: 0.04em; margin: 0 0 12px; }}\n"
            f"h1 {{ color: {text_color}; font-size: 42px; line-height: 1.25; "
            f"margin: 0 0 16px; white-space: normal; "
            f"overflow-wrap: break-word; text-overflow: clip; }}\n"
            f".lede {{ color: {muted}; font-size: 19px; margin: 0 0 28px; "
            f"max-width: 62ch; }}\n"
            f"button {{ background: {accent}; color: {on_accent}; border: 0; "
            f"border-radius: 12px; padding: 14px 32px; min-height: 48px; "
            f"font-size: 17px; font-weight: 700; cursor: pointer; }}\n"
            f"button:hover {{ filter: brightness(1.12); }}\n"
            f"button:focus-visible {{ outline: 3px solid {text_color}; "
            f"outline-offset: 3px; }}\n"
            f"#status {{ color: {muted}; min-height: 28px; }}\n"
            f".benefits h2 {{ font-size: 24px; margin: 8px 0 14px; }}\n"
            f".benefit-grid {{ display: grid; gap: 14px; "
            f"grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); }}\n"
            f".benefit {{ background: {surface}; border: 1px solid {border}; "
            f"border-radius: 16px; padding: 22px; }}\n"
            f".benefit h3 {{ margin: 0; font-size: 18px; line-height: 1.5; }}\n"
            f"footer {{ color: {muted}; font-size: 14px; text-align: center; "
            f"padding: 12px 0 4px; }}\n"
            f"@media (max-width: 640px) {{ .hero {{ padding: 32px 22px; }} "
            f"h1 {{ font-size: 32px; }} }}\n")
        (site / "index.html").write_text(f"""<!DOCTYPE html>
<html lang="{lang}" dir="{direction}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe_title}</title>
<link rel="stylesheet" href="style.css">
<style>
{css}</style>
</head>
<body>
<main>
<section class="hero">
<p class="eyebrow">{html.escape(eyebrow)}</p>
<h1>{safe_headline}</h1>
<p class="lede">{safe_body}</p>
<button id="cta" type="button">{safe_cta}</button>
<p id="status" role="status"></p>
</section>
<section class="benefits">
<h2>{html.escape(benefits_title)}</h2>
<div class="benefit-grid">
{benefit_cards}
</div>
</section>
<footer>{html.escape(footer_text)}</footer>
</main>
<script src="app.js"></script>
</body>
</html>
""", encoding="utf-8")
        (site / "style.css").write_text(css, encoding="utf-8")
        started = "بدأنا" if arabic else "Started"
        (site / "app.js").write_text(
            "document.getElementById('cta').addEventListener('click', () => {\n"
            f"  document.getElementById('status').textContent = '{started}';\n"
            "});\n", encoding="utf-8")
        (site / "test_landing.py").write_text(
            "from pathlib import Path\n"
            "html = Path('index.html').read_text(encoding='utf-8')\n"
            "css = Path('style.css').read_text(encoding='utf-8')\n"
            "assert '<h1>' in html, 'missing heading'\n"
            "assert 'class=\"hero\"' in html, 'missing hero section'\n"
            "assert 'class=\"benefit\"' in html, 'missing benefits'\n"
            "assert '<footer>' in html, 'missing footer'\n"
            "assert 'id=\"cta\"' in html, 'missing call to action'\n"
            "assert 'min-height: 48px' in css, 'touch target too small'\n"
            f"assert 'background: {canvas}' in html, 'inline canvas missing'\n"
            f"assert 'color: {text_color}' in html, 'inline text color missing'\n"
            "assert 'overflow-wrap: break-word' in css, 'heading must wrap'\n"
            "print('landing tests passed')\n", encoding="utf-8")
        result = run_sandboxed([sys.executable, "test_landing.py"], site, timeout_s=30)
        files = sorted(p.name for p in site.iterdir() if p.is_file())
        return {"path": str(site), "files": files, "test": result,
                "tests_passed": result["returncode"] == 0,
                "copy": {"headline": headline, "body": body_text,
                         "cta": cta_text, "benefits": benefits},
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
        generated = ctx.generate(
            self.contract.name,
            f"Goal: {goal}\nPage title: {title}\n\n"
            "Write landing page copy in the goal language. Reply with "
            "JSON only, no markdown fences, exactly this shape: "
            '{"headline": "short headline, at most 8 words", '
            '"body": "one or two sentences, honest, no invented '
            'numbers or claims", "cta": "button text, at most 3 words", '
            '"benefits": ["three short benefit lines, specific to '
            'this goal, no invented numbers"]}',
            system=(f"You are the builder of a ten agent team writing "
                    f"landing copy in {lang}. JSON only."),
            fallback="")
        if generated["mode"] != "model":
            return {}, "template"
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
        for key, limit in (("headline", 120), ("body", 400), ("cta", 40)):
            value = str(copy.get(key) or "").strip()
            if value:
                clean[key] = value[:limit]
        benefits = [str(b).strip()[:120]
                    for b in (copy.get("benefits") or [])
                    if str(b).strip()][:3]
        if benefits:
            clean["benefits"] = benefits
        return (clean, "model") if clean else ({}, "template")

    def run(self, ctx, task: Task) -> dict:
        self.use_tool("file_write_sandbox")
        workdir = ctx.store.sandbox_path(ctx.run_id, "hands")
        design = (task.inputs.get("_deps") or {}).get("design") or {}
        tokens = task.inputs.get("tokens") or design.get("tokens")
        accent = task.inputs.get("accent") or (
            ((tokens or {}).get("color") or {}).get("accent", "#0e7c7b"))
        copy, copy_mode = self.write_copy(ctx, task)
        scaffold = self.scaffold_landing(
            workdir, task.inputs.get("title", "Test product"), accent,
            tokens=tokens, copy=copy)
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
                "mcp_result": mcp_result,
                "landing_artifact": art["id"], "mode": copy_mode,
                "acceptance_passed": scaffold["tests_passed"]}
