from __future__ import annotations

"""Subscription plans as data.

Pattern followed from AI SaaS products: central plan definitions,
server side enforcement at the API boundary, usage surfaced to the
user, and a clear upgrade prompt when a limit is hit. Prices are
editable placeholders in EGP. No payment is processed anywhere in
this system and no card data is ever collected.
"""

FEATURES = ("video", "scene3d", "voice", "research", "priority",
            "ai_features", "localization")

FEATURE_LABELS_AR = {
    "video": "الفيديو",
    "scene3d": "مشهد 3D",
    "voice": "الإدخال الصوتي",
    "research": "البحث بالمصادر",
    "priority": "أولوية التشغيل",
    "ai_features": "مزايا الذكاء الاصطناعي",
    "localization": "ترجمة المحتوى",
}

FEATURE_LABELS_EN = {
    "video": "Video", "scene3d": "3D scene", "voice": "Voice input",
    "research": "Cited research", "priority": "Priority runs",
    "ai_features": "AI features", "localization": "Localization",
}

# Which routed agent needs which plan feature.
AGENT_FEATURES = {"video_editor": "video", "artist_3d": "scene3d"}

DEFAULT_PLANS = [
    {
        "code": "free", "name_ar": "المجانية", "name_en": "Free",
        "price_egp": 0, "runs_per_month": 10,
        "token_budget_per_run": 20000, "retention_days": 7,
        "features": {"video": False, "scene3d": False, "voice": False,
                     "research": True, "priority": False,
                     "ai_features": False, "localization": False},
    },
    {
        "code": "silver", "name_ar": "الفضية", "name_en": "Silver",
        "price_egp": 299, "runs_per_month": 50,
        "token_budget_per_run": 60000, "retention_days": 30,
        "features": {"video": True, "scene3d": False, "voice": True,
                     "research": True, "priority": False,
                     "ai_features": True, "localization": False},
    },
    {
        "code": "gold", "name_ar": "الذهبية", "name_en": "Gold",
        "price_egp": 699, "runs_per_month": 200,
        "token_budget_per_run": 200000, "retention_days": 90,
        "features": {"video": True, "scene3d": True, "voice": True,
                     "research": True, "priority": True,
                     "ai_features": True, "localization": True},
    },
    {
        "code": "platinum", "name_ar": "البلاتينية", "name_en": "Platinum",
        "price_egp": 1499, "runs_per_month": -1,
        "token_budget_per_run": 500000, "retention_days": 365,
        "features": {"video": True, "scene3d": True, "voice": True,
                     "research": True, "priority": True,
                     "ai_features": True, "localization": True},
    },
]


def plan_allows(plan: dict, feature: str) -> bool:
    return bool((plan.get("features") or {}).get(feature))


def missing_features(plan: dict, routed_agents: list) -> list:
    missing = []
    for agent in routed_agents:
        feature = AGENT_FEATURES.get(agent)
        if feature and not plan_allows(plan, feature) \
                and feature not in missing:
            missing.append(feature)
    return missing


def cheapest_plan_with(plans: list, features: list) -> dict | None:
    for plan in sorted(plans, key=lambda p: p["price_egp"]):
        if all(plan_allows(plan, f) for f in features):
            return plan
    return None


def check_run_allowed(plan: dict, routed_agents: list,
                      runs_used: int, plans: list) -> dict:
    """Server side gate before a run starts.

    Returns {"allowed": True} or {"allowed": False, "reason_ar": ...,
    "upgrade_to": plan code or None}. The Arabic message is what the
    user sees in the chat.
    """
    quota = plan.get("runs_per_month", 0)
    if quota >= 0 and runs_used >= quota:
        nxt = None
        for candidate in sorted(plans, key=lambda p: p["price_egp"]):
            if candidate["price_egp"] > plan["price_egp"]:
                nxt = candidate
                break
        return {
            "allowed": False, "code": "quota",
            "reason_ar": (
                f"خلصت حصتك الشهرية في الباقة {plan['name_ar']} "
                f"({quota} تشغيل). رقى باقتك عشان تكمل."),
            "reason_en": (
                f"You used your monthly quota on the "
                f"{plan['name_en']} plan ({quota} runs). "
                "Upgrade your plan to continue."),
            "upgrade_to": nxt["code"] if nxt else None,
        }
    missing = missing_features(plan, routed_agents)
    if missing:
        labels = " و".join(FEATURE_LABELS_AR.get(f, f) for f in missing)
        nxt = cheapest_plan_with(plans, missing)
        hint = (f" الباقة {nxt['name_ar']} بتفتحها."
                if nxt else "")
        return {
            "allowed": False, "code": "feature",
            "reason_ar": (
                f"هدفك محتاج {labels}، وده مش متاح في الباقة "
                f"{plan['name_ar']}.{hint} رقى باقتك أو عدل الهدف."),
            "reason_en": (
                "Your goal needs "
                + " and ".join(FEATURE_LABELS_EN.get(f, f)
                               for f in missing)
                + f", which is not included in the {plan['name_en']} "
                "plan. Upgrade your plan or adjust the goal."),
            "upgrade_to": nxt["code"] if nxt else None,
            "missing_features": missing,
        }
    return {"allowed": True}
