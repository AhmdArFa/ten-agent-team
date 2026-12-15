"use strict";

const STRINGS = {
  ar: {
    title: "فريق الوكلاء العشرة",
    subtitle: "غرفة تحكم واحدة لهدف واحد وفريق كامل",
    goalH: "هدف جديد", goalLabel: "اكتب الهدف", budgetLabel: "ميزانية التوكن",
    start: "ابدأ الهدف", acceptance: "شغل اختبار القبول الكامل",
    agentsH: "الوكلاء", runH: "التشغيل الحالي",
    pause: "إيقاف مؤقت", resume: "استئناف", cancel: "إلغاء",
    tasks: "المهام", approvals: "الموافقات", artifacts: "المخرجات",
    ledger: "التكلفة والسياق", events: "السجل المباشر",
    noRun: "لا يوجد تشغيل بعد.", running: "التشغيل بدأ.",
    needGoal: "اكتب الهدف الأول.", approve: "موافقة", reject: "رفض",
    langBtn: "English", stale: "آخر تحديث",
  },
  en: {
    title: "Ten Agent Team",
    subtitle: "One control room for one goal and a full team",
    goalH: "New goal", goalLabel: "Write the goal", budgetLabel: "Token budget",
    start: "Start goal", acceptance: "Run full acceptance scenario",
    agentsH: "Agents", runH: "Current run",
    pause: "Pause", resume: "Resume", cancel: "Cancel",
    tasks: "Tasks", approvals: "Approvals", artifacts: "Artifacts",
    ledger: "Cost and context", events: "Live log",
    noRun: "No run yet.", running: "Run started.",
    needGoal: "Write the goal first.", approve: "Approve", reject: "Reject",
    langBtn: "العربية", stale: "Last updated",
  },
};

let lang = "ar";
let currentRun = null;
let pollTimer = null;

const $ = (id) => document.getElementById(id);

function applyLang() {
  const s = STRINGS[lang];
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  $("t-title").textContent = s.title;
  $("t-subtitle").textContent = s.subtitle;
  $("goal-h").textContent = s.goalH;
  $("t-goal-label").textContent = s.goalLabel;
  $("t-budget-label").textContent = s.budgetLabel;
  $("start-btn").textContent = s.start;
  $("acceptance-btn").textContent = s.acceptance;
  $("agents-h").textContent = s.agentsH;
  $("run-h").textContent = s.runH;
  $("pause-btn").textContent = s.pause;
  $("resume-btn").textContent = s.resume;
  $("cancel-btn").textContent = s.cancel;
  $("t-tasks").textContent = s.tasks;
  $("t-approvals").textContent = s.approvals;
  $("t-artifacts").textContent = s.artifacts;
  $("t-ledger").textContent = s.ledger;
  $("t-events").textContent = s.events;
  $("lang-btn").textContent = s.langBtn;
  loadAgents();
}

async function api(path, options) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

async function loadAgents() {
  try {
    const agents = await api("/api/agents");
    $("agents").innerHTML = agents.map((a) => `
      <div class="agent">
        <strong>${lang === "ar" ? a.role_ar : a.role_en}</strong>
        <span>${a.name}</span><br>
        <span>${a.skills.join(", ")}</span>
      </div>`).join("");
  } catch (e) {
    $("agents").textContent = String(e.message || e);
  }
}

function badge(status) {
  return `<span class="badge ${status}">${status}</span>`;
}

async function refreshRun() {
  if (!currentRun) return;
  try {
    const data = await api(`/api/runs/${currentRun}`);
    const s = STRINGS[lang];
    $("run-meta").textContent =
      `${data.run.id} | ${data.run.status} | ${data.run.goal} | ` +
      `${s.stale}: ${new Date().toLocaleTimeString()}`;
    $("tasks").innerHTML = data.tasks.map((t) =>
      `<li><span>${t.title} (${t.agent})</span>${badge(t.status)}</li>`).join("");
    $("approvals").innerHTML = data.approvals.map((a) => `
      <li><span>${a.action}<br><small>${JSON.stringify(a.payload)}</small></span>
      <span>${badge(a.status)}
      ${a.status === "pending" ? `
        <button type="button" data-approve="${a.id}">${s.approve}</button>
        <button type="button" data-reject="${a.id}">${s.reject}</button>` : ""}
      </span></li>`).join("");
    $("artifacts").innerHTML = data.artifacts.map((a) =>
      `<li><span>${a.name} v${a.version}</span>${badge(a.agent)}</li>`).join("");
    $("ledger").textContent = JSON.stringify(data.ledger, null, 2);
    $("events").textContent = data.events
      .map((e) => `[${e.kind}] ${e.message}`).join("\n");
    document.querySelectorAll("[data-approve]").forEach((b) =>
      b.addEventListener("click", () => decide(b.dataset.approve, "approve")));
    document.querySelectorAll("[data-reject]").forEach((b) =>
      b.addEventListener("click", () => decide(b.dataset.reject, "reject")));
    if (["done", "failed", "cancelled"].includes(data.run.status) && pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  } catch (e) {
    $("run-meta").textContent = String(e.message || e);
  }
}

function watch(runId) {
  currentRun = runId;
  $("status").textContent = STRINGS[lang].running;
  if (pollTimer) clearInterval(pollTimer);
  refreshRun();
  pollTimer = setInterval(refreshRun, 1500);
}

async function decide(id, action) {
  await api(`/api/approvals/${id}/${action}`, {
    method: "POST", body: JSON.stringify({ decided_by: "owner" }),
  });
  refreshRun();
}

async function control(action) {
  if (!currentRun) return;
  await api(`/api/runs/${currentRun}/${action}`, {
    method: "POST", body: "{}",
  });
  refreshRun();
}

$("start-btn").addEventListener("click", async () => {
  const goal = $("goal").value.trim();
  if (!goal) { $("status").textContent = STRINGS[lang].needGoal; return; }
  const data = await api("/api/runs", {
    method: "POST",
    body: JSON.stringify({ goal, budget_tokens: Number($("budget").value) }),
  });
  if (data.run_id) watch(data.run_id);
});

$("acceptance-btn").addEventListener("click", async () => {
  const data = await api("/api/acceptance", {
    method: "POST",
    body: JSON.stringify({ budget_tokens: Number($("budget").value) }),
  });
  if (data.run_id) watch(data.run_id);
});

$("pause-btn").addEventListener("click", () => control("pause"));
$("resume-btn").addEventListener("click", () => control("resume"));
$("cancel-btn").addEventListener("click", () => control("cancel"));
$("lang-btn").addEventListener("click", () => {
  lang = lang === "ar" ? "en" : "ar";
  applyLang();
  refreshRun();
});

applyLang();
