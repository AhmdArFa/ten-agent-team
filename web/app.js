"use strict";

const STRINGS = {
  ar: {
    title: "فريق الوكلاء العشرة",
    subtitle: "غرفة تحكم واحدة لهدف واحد وفريق كامل",
    goalH: "هدف جديد", goalLabel: "اكتب الهدف", budgetLabel: "ميزانية التوكن",
    start: "ابدأ الهدف", acceptance: "شغل اختبار القبول الكامل",
    agentsH: "الوكلاء", runH: "التشغيل الحالي",
    pause: "إيقاف مؤقت", resume: "استئناف", cancel: "إلغاء",
    output: "النتيجة", tasks: "المهام", approvals: "الموافقات",
    artifacts: "المخرجات", ledger: "التكلفة والسياق", events: "السجل المباشر",
    noRun: "لا يوجد تشغيل بعد.", running: "التشغيل شغال دلوقتي.",
    paused: "التشغيل واقف مؤقتا.", done: "التشغيل خلص. النتيجة تحت.",
    failed: "التشغيل وقع. شوف السجل تحت.",
    cancelled: "التشغيل اتلغى.", cancelling: "جاري الإلغاء.",
    needGoal: "اكتب الهدف الأول.", approve: "موافقة", reject: "رفض",
    langBtn: "English", stale: "آخر تحديث",
    outputEmpty: "لسه مفيش نتيجة. شغل هدف وهتظهر النتيجة هنا.",
    outputFolder: "مجلد النتيجة على الجهاز",
    producedBy: "من", open: "فتح", download: "تنزيل",
    preview: "معاينة", landingPreview: "معاينة صفحة الهبوط",
    videoPreview: "معاينة الفيديو", idle: "جاهز",
    summaryLine: (done, total, agents) =>
      `خلص ${done} من ${total} مهمة، والوكلاء اللي اشتغلوا: ${agents}`,
  },
  en: {
    title: "Ten Agent Team",
    subtitle: "One control room for one goal and a full team",
    goalH: "New goal", goalLabel: "Write the goal", budgetLabel: "Token budget",
    start: "Start goal", acceptance: "Run full acceptance scenario",
    agentsH: "Agents", runH: "Current run",
    pause: "Pause", resume: "Resume", cancel: "Cancel",
    output: "Output", tasks: "Tasks", approvals: "Approvals",
    artifacts: "Artifacts", ledger: "Cost and context", events: "Live log",
    noRun: "No run yet.", running: "Run in progress.",
    paused: "Run paused.", done: "Run finished. Output is below.",
    failed: "Run failed. See the log below.",
    cancelled: "Run cancelled.", cancelling: "Cancelling.",
    needGoal: "Write the goal first.", approve: "Approve", reject: "Reject",
    langBtn: "العربية", stale: "Last updated",
    outputEmpty: "No output yet. Start a goal and the result appears here.",
    outputFolder: "Output folder on this machine",
    producedBy: "by", open: "Open", download: "Download",
    preview: "Preview", landingPreview: "Landing page preview",
    videoPreview: "Video preview", idle: "ready",
    summaryLine: (done, total, agents) =>
      `${done} of ${total} tasks done. Agents that ran: ${agents}`,
  },
};

let lang = "ar";
let currentRun = null;
let pollTimer = null;
let agentsCache = [];
let previewCache = {};

const $ = (id) => document.getElementById(id);

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;");
}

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
  $("t-output").textContent = s.output;
  $("t-tasks").textContent = s.tasks;
  $("t-approvals").textContent = s.approvals;
  $("t-artifacts").textContent = s.artifacts;
  $("t-ledger").textContent = s.ledger;
  $("t-events").textContent = s.events;
  $("lang-btn").textContent = s.langBtn;
  renderAgents({});
  refreshRun();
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

function renderAgents(statusByAgent) {
  const s = STRINGS[lang];
  $("agents").innerHTML = agentsCache.map((a) => `
    <div class="agent">
      <strong>${esc(lang === "ar" ? a.role_ar : a.role_en)}</strong>
      <span>${esc(a.name)}</span>
      <span class="badge ${esc(statusByAgent[a.name] || "idle")}">${esc(statusByAgent[a.name] || s.idle)}</span><br>
      <span>${esc(a.skills.join(", "))}</span>
    </div>`).join("");
}

async function loadAgents() {
  try {
    agentsCache = await api("/api/agents");
    renderAgents({});
  } catch (e) {
    $("agents").textContent = String(e.message || e);
  }
}

function badge(status) {
  return `<span class="badge ${esc(status)}">${esc(status)}</span>`;
}

function isTextArtifact(name) {
  return /\.(md|json|txt|srt|py|css|js|html)$/i.test(name);
}

async function artifactPreview(art) {
  if (previewCache[art.id]) return previewCache[art.id];
  try {
    const data = await api(`/api/artifacts/${art.id}`);
    const text = String(data.content || "").slice(0, 6000);
    previewCache[art.id] = text;
    return text;
  } catch (e) {
    return "";
  }
}

async function renderOutput(data) {
  const s = STRINGS[lang];
  const box = $("output");
  const artifacts = data.artifacts || [];
  if (!artifacts.length) {
    box.innerHTML = `<p class="muted">${esc(s.outputEmpty)}</p>`;
    return;
  }
  const output = data.output || {};
  const agentsRan = (output.agents_ran || []).join(", ");
  let html = `<p><strong>${esc(s.summaryLine(
    output.tasks_done ?? 0, output.tasks_total ?? 0, agentsRan))}</strong></p>`;
  if (output.folder) {
    html += `<p class="muted">${esc(s.outputFolder)}: <span dir="ltr">${esc(output.folder)}</span></p>`;
  }
  html += `<ul class="list">` + artifacts.map((a) => `
    <li>
      <span>${esc(a.name)} v${esc(a.version)}
        <small>${esc(s.producedBy)} ${esc(a.agent)} (${esc(a.size ?? 0)} B)</small>
      </span>
      <span class="row tight">
        ${badge(a.agent)}
        <a class="btnlink" href="${esc(a.view_url)}" target="_blank" rel="noopener">${esc(s.open)}</a>
        <a class="btnlink" href="${esc(a.download_url)}">${esc(s.download)}</a>
      </span>
    </li>`).join("") + `</ul>`;

  const landing = artifacts.find((a) => a.name === "landing/index.html");
  if (landing) {
    html += `<h4>${esc(s.landingPreview)}</h4>
      <iframe class="preview-frame" sandbox src="${esc(landing.view_url)}"
        title="${esc(s.landingPreview)}"></iframe>`;
  }
  const video = artifacts.find((a) => a.name.endsWith(".mp4"));
  if (video) {
    html += `<h4>${esc(s.videoPreview)}</h4>
      <video class="preview-video" controls src="${esc(video.view_url)}"></video>`;
  }
  box.innerHTML = html;

  const previewNames = [
    "spec.md", "DESIGN.md", "research_brief.md", "review_record.json",
    "ledger_report.json", "scene.py", "scene_manifest.json",
    "video_job.json", "supervisor_report.json", "remote_control.json",
    "landing_package.json", "retrospective.md", "package_manifest.json",
  ];
  for (const name of previewNames) {
    const art = artifacts.find((a) => a.name === name);
    if (!art || !isTextArtifact(art.name)) continue;
    const text = await artifactPreview(art);
    if (!text.trim()) continue;
    const section = document.createElement("div");
    const heading = document.createElement("h4");
    heading.textContent = `${s.preview}: ${art.name} (${s.producedBy} ${art.agent})`;
    const pre = document.createElement("pre");
    pre.className = "box";
    pre.dir = "auto";
    pre.textContent = text;
    section.append(heading, pre);
    box.append(section);
  }
}

function setControls(status) {
  $("pause-btn").disabled = status !== "running";
  $("resume-btn").disabled = status !== "paused";
  $("cancel-btn").disabled = !["running", "paused"].includes(status);
}

async function refreshRun() {
  if (!currentRun) return;
  try {
    const data = await api(`/api/runs/${currentRun}`);
    const s = STRINGS[lang];
    const status = data.run.status;
    $("status").textContent = s[status] || status;
    setControls(status);
    $("run-meta").textContent =
      `${data.run.id} | ${status} | ${data.run.goal} | ` +
      `${s.stale}: ${new Date().toLocaleTimeString()}`;
    const statusByAgent = {};
    for (const t of data.tasks) statusByAgent[t.agent] = t.status;
    renderAgents(statusByAgent);
    $("tasks").innerHTML = data.tasks.map((t) =>
      `<li><span>${esc(t.title)} (${esc(t.agent)})</span>${badge(t.status)}</li>`).join("");
    $("approvals").innerHTML = data.approvals.map((a) => `
      <li><span>${esc(a.action)}<br><small>${esc(JSON.stringify(a.payload))}</small></span>
      <span>${badge(a.status)}
      ${a.status === "pending" ? `
        <button type="button" data-approve="${esc(a.id)}">${esc(s.approve)}</button>
        <button type="button" data-reject="${esc(a.id)}">${esc(s.reject)}</button>` : ""}
      </span></li>`).join("");
    $("artifacts").innerHTML = data.artifacts.map((a) => `
      <li><span>${esc(a.name)} v${esc(a.version)}</span>
      <span class="row tight">${badge(a.agent)}
        <a class="btnlink" href="${esc(a.view_url)}" target="_blank" rel="noopener">${esc(s.open)}</a>
        <a class="btnlink" href="${esc(a.download_url)}">${esc(s.download)}</a>
      </span></li>`).join("");
    $("ledger").textContent = JSON.stringify(data.ledger, null, 2);
    $("events").textContent = data.events
      .map((e) => `[${e.kind}] ${e.message}`).join("\n");
    document.querySelectorAll("[data-approve]").forEach((b) =>
      b.addEventListener("click", () => decide(b.dataset.approve, "approve")));
    document.querySelectorAll("[data-reject]").forEach((b) =>
      b.addEventListener("click", () => decide(b.dataset.reject, "reject")));
    await renderOutput(data);
    if (["done", "failed", "cancelled"].includes(status) && pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  } catch (e) {
    $("run-meta").textContent = String(e.message || e);
  }
}

function watch(runId) {
  currentRun = runId;
  previewCache = {};
  $("status").textContent = STRINGS[lang].running;
  setControls("running");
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
});

applyLang();
loadAgents();
