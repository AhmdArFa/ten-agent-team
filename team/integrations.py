from __future__ import annotations

import os
import shutil

from .mcp import MCPRegistry
from .providers import model_status
from .reel_features import component_kit_status
from .research import research_status
from .websearch import enabled as web_research_enabled

# Operator facing integration status for the admin panel. Detection is
# honest: available means installed or configured and reachable where a
# probe is cheap, unavailable always carries a setup hint. Optional
# external tools are never bundled or vendored; the operator installs
# and configures them.


def _tool_entry(name: str, label: str, command: str, hint: str,
                detected_only: bool = False,
                detected_detail: str = "") -> dict:
    path = shutil.which(command) if command else None
    available = path is not None
    if available and detected_only:
        detail = detected_detail
    elif available:
        detail = f"{label} found on this machine."
    else:
        detail = f"{label} is not installed on this machine."
    return {"name": name, "label": label, "available": available,
            "status": "available" if available else "unavailable",
            "detail": detail, "hint": "" if available else hint,
            "detected_only": detected_only}


def integrations_status(probe_mcp: bool = True) -> dict:
    registry = MCPRegistry.from_env()
    mcp = registry.status(probe=probe_mcp)
    research = research_status(registry) if probe_mcp else {
        "available": False, "source": "",
        "detail": "Research status not probed.",
        "hint": ""}
    model = model_status()
    hyperframes_cmd = os.environ.get("TEAM_HYPERFRAMES_CMD", "hyperframes")
    entries = [
        {"name": "model", "label": "Real model",
         "available": model.get("mode") == "model",
         "status": "available" if model.get("mode") == "model"
         else "unavailable",
         "detail": model.get("detail", ""),
         "hint": "" if model.get("mode") == "model" else
         "Start Ollama locally, or set TEAM_MODEL_BASE_URL and "
         "TEAM_MODEL_NAME.",
         "detected_only": False},
        {"name": "mcp", "label": "MCP tool servers",
         "available": mcp["available"],
         "status": "available" if mcp["available"] else "unavailable",
         "detail": mcp["detail"], "hint": mcp["hint"],
         "detected_only": False, "servers": mcp["servers"]},
        {"name": "research", "label": "Live research",
         "available": research["available"],
         "status": "available" if research["available"]
         else "unavailable",
         "detail": research["detail"], "hint": research["hint"],
         "detected_only": False, "source": research.get("source", "")},
        {"name": "docs_grounding", "label": "Docs grounding",
         "available": web_research_enabled(),
         "status": "available" if web_research_enabled()
         else "unavailable",
         "detail": "Official library docs cited at build time from "
                   "a built in registry with live public fetch, "
                   "deprecated APIs flagged. Context7 MCP is an "
                   "optional upgrade, never required."
                   if web_research_enabled() else
                   "Live docs fetch disabled by the operator; "
                   "registry URLs are still cited.",
         "hint": "" if web_research_enabled() else
         "Remove TEAM_WEB_RESEARCH_DISABLE to fetch official docs live.",
         "detected_only": False},
        {"name": "component_kit", "label": "Component kit",
         "available": True, "status": "available",
         "detail": component_kit_status()["detail"],
         "hint": "", "detected_only": False},
        {"name": "security_check", "label": "Safe security check",
         "available": True, "status": "available",
         "detail": "Bounded scan of our own generated artifacts "
                   "only, findings proven with evidence lines, "
                   "critical findings block approval. No external "
                   "site is scanned or probed.",
         "hint": "", "detected_only": False},
        _tool_entry("ffmpeg", "Built in scene renderer (ffmpeg)",
                    "ffmpeg",
                    "Install ffmpeg and restart the server from a fresh "
                    "shell so PATH is current."),
        {"name": "scene_renderer",
         "label": "Built in scene renderer",
         "available": shutil.which("ffmpeg") is not None,
         "status": "available" if shutil.which("ffmpeg")
         else "unavailable",
         "detail": "Multi scene vertical video rendered locally with "
                   "ffmpeg: designed frames, transitions, burned "
                   "captions. This is not Hyperframes."
                   if shutil.which("ffmpeg") else
                   "ffmpeg is not installed, so the built in scene "
                   "renderer cannot run.",
         "hint": "" if shutil.which("ffmpeg") else
         "Install ffmpeg and restart from a fresh shell.",
         "detected_only": False},
        _tool_entry("blender", "Blender 3D render", "blender",
                    "Install Blender to render the generated 3D scene. "
                    "Without it the script and manifest are still produced."),
        {"name": "content_studio", "label": "Content studio",
         "available": True, "status": "available",
         "detail": "Named pipelines and content skills, measurable "
                   "caption lint, original motion templates, aspect "
                   "reframing, word captions, and local reference "
                   "video analysis are built in.",
         "hint": "", "detected_only": False},
        {"name": "apify_mcp", "label": "Apify MCP (optional)",
         "available": False, "status": "unavailable",
         "detail": "Optional user key integration. Not connected by "
                   "default. No account scraping and no cookies.",
         "hint": "Configure your own Apify MCP server through "
                 "TEAM_MCP_SERVERS with your key and consent.",
         "detected_only": True},
        {"name": "youtube_mcp", "label": "YouTube MCP (optional)",
         "available": False, "status": "unavailable",
         "detail": "Optional user key integration. Not connected by "
                   "default. Public metadata only unless the user "
                   "configures their own access.",
         "hint": "Configure your own YouTube MCP server through "
                 "TEAM_MCP_SERVERS with your key and consent.",
         "detected_only": True},
        {"name": "notebooklm", "label": "NotebookLM (optional)",
         "available": False, "status": "unavailable",
         "detail": "Optional external research notebook. Not "
                   "connected by default and no account access.",
         "hint": "Use NotebookLM manually or configure an approved "
                 "MCP bridge with your own account consent.",
         "detected_only": True},
        _tool_entry(
            "stickman", "Stickman renderer (detected only)",
            os.environ.get("TEAM_STICKMAN_CMD", "stickman"),
            "Optional external renderer. Built in scene renderer "
            "stays the default.",
            detected_only=True,
            detected_detail="Stickman command found. It is reported "
                            "only; rendering stays on the built in "
                            "scene renderer."),
        _tool_entry(
            "remotion", "Remotion renderer (detected only)",
            os.environ.get("TEAM_REMOTION_CMD", "remotion"),
            "Optional external renderer. Built in scene renderer "
            "stays the default.",
            detected_only=True,
            detected_detail="Remotion command found. It is reported "
                            "only; rendering stays on the built in "
                            "scene renderer."),
        _tool_entry(
            "hyperframes", "Hyperframes video (detected only)",
            hyperframes_cmd,
            "Optional. Hyperframes needs a Node project scaffold and "
            "render dependencies, so it is detected and reported only; "
            "the ffmpeg pipeline stays the video path. See README roadmap.",
            detected_only=True,
            detected_detail="Hyperframes command found. It is reported "
                            "only; rendering still runs through ffmpeg "
                            "until a clean optional adapter lands."),
    ]
    return {"integrations": entries, "mcp": mcp, "research": research,
            "model": model}
