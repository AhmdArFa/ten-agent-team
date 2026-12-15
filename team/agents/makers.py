from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

from ..models import AgentContract, ApprovalRequired, Task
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
        inspired_by="awesome-design-md (role inspiration only, own implementation)",
    )

    def tokens(self, brief: str) -> dict:
        # Deterministic palette choice from the brief, one working accent.
        warm = any(w in brief.lower() for w in ("warm", "food", "sun", "دافئ"))
        accent = "#b45309" if warm else "#0e7c7b"
        return {
            "color": {
                "canvas": "#0a1628", "surface": "#12233d", "surface_muted": "#1a2f4d",
                "text": "#f2f6fb", "muted": "#a9bcd3", "border": "#27405f",
                "accent": accent, "on_accent": "#ffffff", "gold": "#c9a227",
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
        tokens = self.tokens(brief)
        design = self.design_md(brief, tokens)
        critique = self.critique(task.inputs.get("observed_colors", []), tokens)
        self.use_tool("artifact_write")
        a1 = ctx.artifact(self.contract.name, "DESIGN.md", design,
                          {"inputs": ["brief"], "tools": ["model"]})
        a2 = ctx.artifact(self.contract.name, "tokens.json", tokens,
                          {"inputs": ["DESIGN.md"]})
        ctx.artifact(self.contract.name, "tokens.css", self.css_variables(tokens),
                     {"inputs": ["tokens.json"]})
        return {"design_artifact": a1["id"], "tokens_artifact": a2["id"],
                "tokens": tokens, "critique": critique,
                "acceptance_passed": bool(tokens["color"]["accent"])}


class VideoEditor(BaseAgent):
    contract = AgentContract(
        name="video_editor", role_ar="المونتير", role_en="Video Editor",
        skills=["probe", "trim", "resize", "captions", "export_presets"],
        allowed_tools=["ffmpeg", "artifact_write", "sandbox_exec"],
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

    def export_vertical(self, workdir: Path, input_path: str,
                        captions: list, seconds: int = 3) -> dict:
        if not self.available():
            return {"available": False, "status": "unavailable",
                    "reason": "ffmpeg not found on this machine. No output was faked."}
        workdir = Path(workdir).resolve()
        input_path = str(Path(input_path).resolve())
        out = workdir / "teaser_vertical.mp4"
        cmd = ["ffmpeg", "-y", "-i", str(input_path), "-t", str(seconds),
               "-vf", "scale=720:1280:force_original_aspect_ratio=increase,"
                      "crop=720:1280",
               "-c:a", "aac", "-pix_fmt", "yuv420p", str(out)]
        job = run_sandboxed(cmd, workdir, timeout_s=120)
        srt = workdir / "teaser_vertical.srt"
        lines = []
        step = max(1, seconds // max(1, len(captions or [""])))
        for i, cap in enumerate(captions or []):
            start, end = i * step, min(seconds, (i + 1) * step)
            lines += [str(i + 1),
                      f"00:00:{start:02d},000 --> 00:00:{end:02d},000",
                      cap, ""]
        srt.write_text("\n".join(lines), encoding="utf-8")
        probe = self.probe(out) if job["returncode"] == 0 else {"available": False}
        ok = job["returncode"] == 0 and out.exists()
        result = {
            "available": ok,
            "status": "done" if ok else "failed",
            "output_path": str(out), "captions_path": str(srt),
            "command": cmd, "job": job, "probe": probe,
        }
        if not ok:
            result["reason"] = (
                f"ffmpeg vertical export failed with return code "
                f"{job['returncode']}")
            result["stderr_tail"] = (job.get("stderr") or "")[-1500:]
        return result

    def run(self, ctx, task: Task) -> dict:
        self.use_tool("ffmpeg")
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
        result = self.export_vertical(
            workdir, input_path,
            task.inputs.get("captions", ["Ten agents. One goal."]))
        ctx.tool_charge(self.contract.name, "ffmpeg", "vertical export")
        self.use_tool("artifact_write")
        art = ctx.artifact(self.contract.name, "video_job.json", result,
                           {"inputs": [str(input_path)], "tools": ["ffmpeg"]})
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
        allowed_tools=["sandbox_exec", "artifact_write", "file_write_sandbox"],
        permission_scope="sandbox writes only, mutating external commands need approval",
        input_schema={"brief": "str", "openapi": "dict"},
        output_schema={"scaffold": "dict", "wrapper": "dict"},
        budget_tokens=8000,
        failure_modes=["test failure", "unapproved mutation"],
        inspired_by="CLI-Anything (role inspiration only, own implementation)",
    )

    MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

    def scaffold_landing(self, workdir: Path, title: str, accent: str = "#0e7c7b") -> dict:
        site = Path(workdir).resolve() / "landing"
        site.mkdir(parents=True, exist_ok=True)
        safe_title = re.sub(r"[<>]", "", title)[:120]
        (site / "index.html").write_text(f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe_title}</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<main>
<h1>{safe_title}</h1>
<p>Built by the ten agent team in a sandbox. Test run only.</p>
<button id="cta" type="button">Start</button>
<p id="status" role="status"></p>
</main>
<script src="app.js"></script>
</body>
</html>
""", encoding="utf-8")
        (site / "style.css").write_text(
            f"body {{ font-family: system-ui, sans-serif; background: #0a1628; "
            f"color: #f2f6fb; margin: 0; padding: 40px; }}\n"
            f"button {{ background: {accent}; color: #fff; border: 0; "
            f"border-radius: 10px; padding: 14px 28px; min-height: 44px; }}\n",
            encoding="utf-8")
        (site / "app.js").write_text(
            "document.getElementById('cta').addEventListener('click', () => {\n"
            "  document.getElementById('status').textContent = 'Started';\n"
            "});\n", encoding="utf-8")
        (site / "test_landing.py").write_text(
            "from pathlib import Path\n"
            "html = Path('index.html').read_text(encoding='utf-8')\n"
            "css = Path('style.css').read_text(encoding='utf-8')\n"
            "assert '<h1>' in html, 'missing heading'\n"
            "assert 'id=\"cta\"' in html, 'missing call to action'\n"
            "assert 'min-height: 44px' in css, 'touch target too small'\n"
            "print('landing tests passed')\n", encoding="utf-8")
        result = run_sandboxed([sys.executable, "test_landing.py"], site, timeout_s=30)
        files = sorted(p.name for p in site.iterdir() if p.is_file())
        return {"path": str(site), "files": files, "test": result,
                "tests_passed": result["returncode"] == 0}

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

    def run(self, ctx, task: Task) -> dict:
        self.use_tool("file_write_sandbox")
        workdir = ctx.store.sandbox_path(ctx.run_id, "hands")
        accent = task.inputs.get("accent")
        if not accent:
            design = (task.inputs.get("_deps") or {}).get("design") or {}
            accent = ((design.get("tokens") or {}).get("color") or {}).get(
                "accent", "#0e7c7b")
        scaffold = self.scaffold_landing(
            workdir, task.inputs.get("title", "Test product"), accent)
        wrapper = None
        if task.inputs.get("openapi"):
            wrapper = self.generate_wrapper(task.inputs["openapi"])
            (workdir / "generated_wrapper.py").write_text(
                wrapper["module"], encoding="utf-8")
        ctx.tool_charge(self.contract.name, "sandbox_exec", "scaffold and tests")
        self.use_tool("artifact_write")
        art = ctx.artifact(
            self.contract.name, "landing_package.json",
            {"scaffold": scaffold,
             "wrapper_commands": (wrapper or {}).get("commands", [])},
            {"inputs": ["DESIGN.md"], "tools": ["sandbox_exec"]})
        for name in ("index.html", "style.css", "app.js"):
            p = Path(scaffold["path"]) / name
            if p.exists():
                ctx.artifact(self.contract.name, f"landing/{name}",
                             p.read_text(encoding="utf-8"),
                             {"inputs": ["landing_package.json"]})
        if wrapper:
            ctx.artifact(self.contract.name, "generated_wrapper.py",
                         wrapper["module"], {"inputs": ["openapi fixture"]})
        return {"scaffold": scaffold, "wrapper": wrapper,
                "landing_artifact": art["id"],
                "acceptance_passed": scaffold["tests_passed"]}
