from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Enum


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def now() -> float:
    return time.time()


def payload_hash(payload) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def goal_language(text: str) -> str:
    """'ar' when the text contains Arabic script, else 'en'."""
    return "ar" if any("\u0600" <= ch <= "\u06ff" for ch in text or "") else "en"


def language_name(code: str) -> str:
    return "Arabic" if code == "ar" else "English"


def estimate_tokens(text: str) -> int:
    """Deterministic token estimate. Numbers come from code, never a model."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


class TaskStatus(str, Enum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


@dataclass
class Task:
    id: str
    title: str
    agent: str
    deps: list = field(default_factory=list)
    status: str = TaskStatus.PENDING.value
    attempts: int = 0
    max_retries: int = 1
    timeout_s: float = 120.0
    inputs: dict = field(default_factory=dict)
    output: dict = field(default_factory=dict)
    error: str = ""
    started_at: float = 0.0
    finished_at: float = 0.0

    def to_dict(self):
        return asdict(self)


@dataclass
class AgentContract:
    name: str
    role_ar: str
    role_en: str
    skills: list
    allowed_tools: list
    permission_scope: str
    input_schema: dict
    output_schema: dict
    budget_tokens: int
    failure_modes: list
    inspired_by: str

    def to_dict(self):
        return asdict(self)


class PermissionError_(Exception):
    pass


class BudgetExceeded(Exception):
    pass


class ApprovalRequired(Exception):
    pass
