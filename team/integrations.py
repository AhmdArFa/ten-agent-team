from __future__ import annotations

import os
import shutil

from .mcp import MCPRegistry
from .providers import model_status
from .research import research_status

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
