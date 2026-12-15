"use strict";

// Chat first control room. The main screen is a conversation: type or
// speak a goal, watch plain language progress, get result cards back.
// Technical detail lives in a collapsed section at the bottom.

const STAGES = {
  ar: {
    project_manager: "بنخطط ونكتب المواصفة",
    researcher: "بندور وبنجمع مصادر",
    designer: "بنصمم الشكل والألوان",
    video_editor: "بنجهز الفيديو",
    artist_3d: "بنجهز مشهد 3D",
    hands: "بنبني صفحة الهبوط وبنختبرها",
    reviewer: "بنراجع الشغل",
    supervisor: "بنشرف على الشغل المتوازي والدمج",
    remote: "بنسجل حالة التحكم",
    accountant: "بنحسب التكلفة",
  },
  en: {
    project_manager: "Planning and writing the specification",
    researcher: "Researching with sources",
    designer: "Designing the look and colors",
    video_editor: "Preparing the video",
    artist_3d: "Preparing the 3D scene",
    hands: "Building and testing the landing page",
    reviewer: "Reviewing the work",
    supervisor: "Supervising parallel work and the merge",
    remote: "Recording the control surface",
    accountant: "Counting the cost",
  },
};

const STRINGS = {
  ar: {
    title: "فريق الوكلاء العشرة",
    subtitle: "قولنا عايز إيه، والفريق يشتغل ويرجعلك بالنتيجة هنا",
    goalPlaceholder: "اكتب هدفك هنا، مثال: جهز حزمة إطلاق منتج تجريبي بصفحة هبوط وفيديو",
    send: "ابعت", voice: "اتكلم", listening: "بسمعك، اتكلم دلوقتي",
    voiceUnsupported: "المتصفح ده مش بيدعم الإدخال الصوتي. اكتب هدفك وهيمشي عادي.",
    voiceError: "الصوت ما اتسمعش كويس. جرب تاني أو اكتب الهدف.",
    welcome: "أهلا بيك. اكتب هدفك أو دوس اتكلم وقوله بصوتك، والفريق هيشتغل عليه ويرجعلك بالنتيجة هنا على طول.",
    needGoal: "اكتب الهدف الأول.",
    started: "تمام، بدأنا الشغل على هدفك.",
    working: (done, total, stages) =>
      `شغالين دلوقتي، خلصنا ${done} من ${total}. ${stages}`,
    pausedMsg: "الشغل واقف مؤقتا. تقدر تكمله من التفاصيل التقنية تحت.",
    doneMsg: "خلصنا. دي النتيجة:",
    failedMsg: "الشغل وقع في النص. دي التفاصيل واللي طلع لحد دلوقتي:",
    cancelledMsg: "التشغيل اتلغى.",
    summaryLine: (done, total) => `خلص ${done} من ${total} مهمة.`,
    outputFolder: "مجلد النتيجة على الجهاز",
    open: "فتح", download: "تنزيل", producedBy: "من",
    cardVideo: "الفيديو", cardLanding: "صفحة الهبوط",
    cardDesign: "التصميم", cardResearch: "البحث",
    cardPlan: "الخطة والمواصفة", cardReview: "المراجعة",
    cardLedger: "التكلفة", card3d: "مشهد 3D", cardFiles: "كل الملفات",
    videoUnavailable: "الفيديو ما طلعش. السبب:",
    reviewApproved: "المراجع وافق على الشغل.",
    reviewChanges: "المراجع طلب تعديلات.",
    ledgerLine: (tokens, cost) =>
      `استخدمنا ${tokens} توكن، والتكلفة ${cost}.`,
    sceneLine: (objects, render) =>
      `المشهد فيه ${objects} عنصر. حالة الرندر: ${render}`,
    accentLine: (accent) => `اللون الأساسي: ${accent}`,
    approvalNeeded: "محتاجين موافقتك قبل ما نكمل:",
    approve: "موافقة", reject: "رفض",
    tech: "تفاصيل تقنية", agentsH: "الوكلاء", runH: "التشغيل الحالي",
    pause: "إيقاف مؤقت", resume: "استئناف", cancel: "إلغاء",
    tasks: "المهام", approvals: "الموافقات", artifacts: "المخرجات",
    ledger: "التكلفة والسياق", events: "السجل المباشر",
    budgetLabel: "ميزانية التوكن",
    acceptance: "شغل اختبار القبول الكامل",
    langBtn: "English", idle: "جاهز", stale: "آخر تحديث",
    noRun: "لا يوجد تشغيل بعد.",
  },
  en: {
    title: "Ten Agent Team",
    subtitle: "Tell us what you want. The team works and brings the result back here",
    goalPlaceholder: "Write your goal, for example: prepare a launch package with a landing page and a video",
    send: "Send", voice: "Speak", listening: "Listening, speak now",
    voiceUnsupported: "This browser does not support voice input. Typing works fine.",
    voiceError: "We could not hear that clearly. Try again or type the goal.",
    welcome: "Welcome. Type your goal or press Speak and say it, and the team will work on it and bring the result right back here.",
    needGoal: "Write the goal first.",
    started: "Got it, we started working on your goal.",
    working: (done, total, stages) =>
      `Working now, ${done} of ${total} done. ${stages}`,
    pausedMsg: "Work is paused. You can resume it from the technical details below.",
    doneMsg: "Done. Here is the result:",
    failedMsg: "Something failed along the way. Here is what we have so far:",
    cancelledMsg: "The run was cancelled.",
    summaryLine: (done, total) => `${done} of ${total} tasks done.`,
    outputFolder: "Output folder on this machine",
    open: "Open", download: "Download", producedBy: "by",
    cardVideo: "Video", cardLanding: "Landing page",
    cardDesign: "Design", cardResearch: "Research",
    cardPlan: "Plan and specification", cardReview: "Review",
    cardLedger: "Cost", card3d: "3D scene", cardFiles: "All files",
    videoUnavailable: "No video was produced. Reason:",
    reviewApproved: "The reviewer approved the work.",
    reviewChanges: "The reviewer asked for changes.",
    ledgerLine: (tokens, cost) => `Used ${tokens} tokens, cost ${cost}.`,
    sceneLine: (objects, render) =>
      `The scene has ${objects} objects. Render status: ${render}`,
    accentLine: (accent) => `Main color: ${accent}`,
    approvalNeeded: "We need your approval before continuing:",
    approve: "Approve", reject: "Reject",
    tech: "Technical details", agentsH: "Agents", runH: "Current run",
    pause: "Pause", resume: "Resume", cancel: "Cancel",
    tasks: "Tasks", approvals: "Approvals", artifacts: "Artifacts",
    ledger: "Cost and context", events: "Live log",
    budgetLabel: "Token budget",
    acceptance: "Run full acceptance scenario",
    langBtn: "العربية", idle: "ready", stale: "Last updated",
    noRun: "No run yet.",
  },
};

let lang = "ar";
let currentRun = null;
let pollTimer = null;
let agentsCache = [];
let previewCache = {};
let progressBubble = null;
let approvalsBubble = null;
let resultRenderedFor = null;

const $ = (id) => document.getElementById(id);

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;");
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

// ---------- chat bubbles ----------

function addBubble(who, text) {
  const div = document.createElement("div");
  div.className = `bubble ${who}`;
  div.textContent = text;
  $("chat").append(div);
  div.scrollIntoView({ behavior: "smooth", block: "end" });
  return div;
}

function addHtmlBubble(who, html) {
  const div = document.createElement("div");
  div.className = `bubble ${who}`;
  div.innerHTML = html;
  $("chat").append(div);
  div.scrollIntoView({ behavior: "smooth", block: "end" });
  return div;
}

// ---------- artifacts ----------

async function artifactText(art) {
  if (!art) return "";
  if (previewCache[art.id]) return previewCache[art.id];
  try {
    const data = await api(`/api/artifacts/${art.id}`);
    const text = String(data.content || "");
    previewCache[art.id] = text;
    return text;
  } catch (e) {
    return "";
  }
}

function plainExcerpt(text, limit = 600) {
  const cleaned = String(text || "")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/[*_`>]/g, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  return cleaned.length > limit ? cleaned.slice(0, limit) + "…" : cleaned;
}

function fileLinks(art) {
  const s = STRINGS[lang];
  return `<span class="row tight">
    <a class="btnlink" href="${esc(art.view_url)}" target="_blank" rel="noopener">${esc(s.open)}</a>
    <a class="btnlink" href="${esc(art.download_url)}">${esc(s.download)}</a>
  </span>`;
}

function resultCard(title, bodyHtml) {
  return `<section class="result-card"><h4>${esc(title)}</h4>${bodyHtml}</section>`;
}

async function renderResultCards(data) {
  const s = STRINGS[lang];
  const artifacts = data.artifacts || [];
  const byName = (name) => artifacts.find((a) => a.name === name);
  const cards = [];

  const output = data.output || {};
  let summary = `<p><strong>${esc(s.summaryLine(
    output.tasks_done ?? 0, output.tasks_total ?? 0))}</strong></p>`;
  if (output.folder) {
    summary += `<p class="muted">${esc(s.outputFolder)}: ` +
      `<span dir="ltr">${esc(output.folder)}</span></p>`;
  }
  cards.push(resultCard(s.doneMsg.replace(/:$/, ""), summary));

  // Video card: player, or the honest reason there is none.
  const video = artifacts.find((a) => a.name.endsWith(".mp4"));
  const videoJob = byName("video_job.json");
  if (video) {
    cards.push(resultCard(s.cardVideo,
      `<video class="preview-video" controls src="${esc(video.view_url)}"></video>` +
      fileLinks(video)));
  } else if (videoJob) {
    let reason = "";
    let stderr = "";
    try {
      const job = JSON.parse(await artifactText(videoJob));
      reason = job.reason || job.status || "";
      stderr = job.stderr_tail || "";
    } catch (e) { /* fall through with empty reason */ }
    cards.push(resultCard(s.cardVideo,
      `<p>${esc(s.videoUnavailable)} ${esc(reason)}</p>` +
      (stderr ? `<pre class="box" dir="ltr">${esc(stderr)}</pre>` : "") +
      fileLinks(videoJob)));
  }

  const landing = byName("landing/index.html");
  if (landing) {
    cards.push(resultCard(s.cardLanding,
      `<iframe class="preview-frame" sandbox src="${esc(landing.view_url)}" ` +
      `title="${esc(s.cardLanding)}"></iframe>` + fileLinks(landing)));
  }

  const design = byName("DESIGN.md");
  if (design) {
    let body = `<p class="excerpt">${esc(plainExcerpt(await artifactText(design)))}</p>`;
    const tokens = byName("tokens.json");
    if (tokens) {
      try {
        const parsed = JSON.parse(await artifactText(tokens));
        const accent = parsed && parsed.color && parsed.color.accent;
        if (accent) {
          body += `<p><span class="swatch" style="background:${esc(accent)}"></span> ` +
            `${esc(s.accentLine(accent))}</p>`;
        }
      } catch (e) { /* excerpt above is enough */ }
    }
    cards.push(resultCard(s.cardDesign, body + fileLinks(design)));
  }

  const research = byName("research_brief.md");
  if (research) {
    cards.push(resultCard(s.cardResearch,
      `<p class="excerpt">${esc(plainExcerpt(await artifactText(research)))}</p>` +
      fileLinks(research)));
  }

  const spec = byName("spec.md");
  if (spec) {
    cards.push(resultCard(s.cardPlan,
      `<p class="excerpt">${esc(plainExcerpt(await artifactText(spec)))}</p>` +
      fileLinks(spec)));
  }

  const sceneManifest = byName("scene_manifest.json");
  if (sceneManifest) {
    let line = "";
    try {
      const parsed = JSON.parse(await artifactText(sceneManifest));
      const objects = (parsed.manifest && parsed.manifest.objects) || [];
      const render = parsed.render || {};
      line = s.sceneLine(objects.length,
        render.status || (render.available ? "done" : "unavailable"));
      if (render.reason) line += `. ${render.reason}`;
    } catch (e) { /* card still links the files */ }
    const scene = byName("scene.py");
    cards.push(resultCard(s.card3d,
      (line ? `<p>${esc(line)}</p>` : "") +
      fileLinks(sceneManifest) + (scene ? fileLinks(scene) : "")));
  }

  const review = byName("review_record.json");
  if (review) {
    let line = "";
    try {
      const parsed = JSON.parse(await artifactText(review));
      line = parsed.decision === "approved"
        ? s.reviewApproved : s.reviewChanges;
      if (parsed.reason) line += ` ${parsed.reason}`;
    } catch (e) { /* card still links the file */ }
    cards.push(resultCard(s.cardReview,
      (line ? `<p>${esc(line)}</p>` : "") + fileLinks(review)));
  }

  const ledger = data.ledger || {};
  if (ledger.total_tokens !== undefined) {
    const ledgerArt = byName("ledger_report.json");
    cards.push(resultCard(s.cardLedger,
      `<p>${esc(s.ledgerLine(ledger.total_tokens, ledger.cost))}</p>` +
      (ledgerArt ? fileLinks(ledgerArt) : "")));
  }

  if (artifacts.length) {
    const items = artifacts.map((a) => `
      <li><span>${esc(a.name)} <small>${esc(s.producedBy)} ${esc(a.agent)} (${esc(a.size ?? 0)} B)</small></span>
      ${fileLinks(a)}</li>`).join("");
    cards.push(resultCard(s.cardFiles, `<ul class="list">${items}</ul>`));
  }

  $("output").innerHTML = cards.join("");
  $("output").scrollIntoView({ behavior: "smooth", block: "start" });
}

// ---------- approvals in chat ----------

function renderChatApprovals(data) {
  const s = STRINGS[lang];
  const pending = (data.approvals || []).filter((a) => a.status === "pending");
  if (!pending.length) {
    if (approvalsBubble) { approvalsBubble.remove(); approvalsBubble = null; }
    return;
  }
  const html = `<p><strong>${esc(s.approvalNeeded)}</strong></p>` +
    pending.map((a) => `
      <div class="approval-row">
        <span>${esc(a.action)}</span>
        <span class="row tight">
          <button type="button" class="primary" data-chat-approve="${esc(a.id)}">${esc(s.approve)}</button>
          <button type="button" data-chat-reject="${esc(a.id)}">${esc(s.reject)}</button>
        </span>
      </div>`).join("");
  if (!approvalsBubble) approvalsBubble = addHtmlBubble("team", html);
  else approvalsBubble.innerHTML = html;
  approvalsBubble.querySelectorAll("[data-chat-approve]").forEach((b) =>
    b.addEventListener("click", () => decide(b.dataset.chatApprove, "approve")));
  approvalsBubble.querySelectorAll("[data-chat-reject]").forEach((b) =>
    b.addEventListener("click", () => decide(b.dataset.chatReject, "reject")));
}

// ---------- technical detail ----------

function badge(status) {
  return `<span class="badge ${esc(status)}">${esc(status)}</span>`;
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

function setControls(status) {
  $("pause-btn").disabled = status !== "running";
  $("resume-btn").disabled = status !== "paused";
  $("cancel-btn").disabled = !["running", "paused"].includes(status);
}

function renderTech(data) {
  const s = STRINGS[lang];
  const status = data.run.status;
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
    <span class="row tight">${badge(a.agent)}${fileLinks(a)}</span></li>`).join("");
  $("ledger").textContent = JSON.stringify(data.ledger, null, 2);
  $("events").textContent = data.events
    .map((e) => `[${e.kind}] ${e.message}`).join("\n");
  document.querySelectorAll("[data-approve]").forEach((b) =>
    b.addEventListener("click", () => decide(b.dataset.approve, "approve")));
  document.querySelectorAll("[data-reject]").forEach((b) =>
    b.addEventListener("click", () => decide(b.dataset.reject, "reject")));
}

// ---------- run lifecycle ----------

function progressText(data) {
  const s = STRINGS[lang];
  const tasks = data.tasks || [];
  const done = tasks.filter((t) => t.status === "done").length;
  const running = tasks.filter((t) => t.status === "running")
    .map((t) => STAGES[lang][t.agent] || t.agent);
  const stages = running.length ? running.join("، ") + "." : "";
  return s.working(done, tasks.length, stages);
}

async function refreshRun() {
  if (!currentRun) return;
  try {
    const data = await api(`/api/runs/${currentRun}`);
    const s = STRINGS[lang];
    const status = data.run.status;
    renderTech(data);
    renderChatApprovals(data);
    if (status === "running" || status === "paused") {
      const text = status === "paused" ? s.pausedMsg : progressText(data);
      if (!progressBubble) progressBubble = addBubble("team", text);
      else progressBubble.textContent = text;
      $("status").textContent = text;
    } else if (["done", "failed", "cancelled"].includes(status)) {
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      const finalText = status === "done" ? s.doneMsg
        : status === "failed" ? s.failedMsg : s.cancelledMsg;
      if (progressBubble) {
        progressBubble.textContent = finalText;
        progressBubble = null;
      } else {
        addBubble("team", finalText);
      }
      $("status").textContent = finalText;
      if (resultRenderedFor !== currentRun) {
        resultRenderedFor = currentRun;
        await renderResultCards(data);
      }
    }
  } catch (e) {
    $("status").textContent = String(e.message || e);
  }
}

function watch(runId) {
  currentRun = runId;
  previewCache = {};
  resultRenderedFor = null;
  progressBubble = null;
  if (approvalsBubble) { approvalsBubble.remove(); approvalsBubble = null; }
  $("output").innerHTML = "";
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

async function sendGoal() {
  const s = STRINGS[lang];
  const goal = $("goal").value.trim();
  if (!goal) { $("status").textContent = s.needGoal; return; }
  addBubble("user", goal);
  $("goal").value = "";
  addBubble("team", s.started);
  try {
    const data = await api("/api/runs", {
      method: "POST",
      body: JSON.stringify({ goal, budget_tokens: Number($("budget").value) }),
    });
    if (data.run_id) watch(data.run_id);
  } catch (e) {
    addBubble("team", String(e.message || e));
  }
}

// ---------- voice input ----------

function setupVoice() {
  const s = () => STRINGS[lang];
  $("voice-btn").addEventListener("click", () => {
    const Recognition =
      window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) {
      addBubble("team", s().voiceUnsupported);
      $("status").textContent = s().voiceUnsupported;
      $("goal").focus();
      return;
    }
    const recognition = new Recognition();
    recognition.lang = lang === "ar" ? "ar-EG" : "en-US";
    recognition.interimResults = true;
    recognition.continuous = false;
    const base = $("goal").value.trim();
    $("status").textContent = s().listening;
    $("voice-btn").disabled = true;
    recognition.onresult = (event) => {
      let transcript = "";
      for (const result of event.results) transcript += result[0].transcript;
      $("goal").value = (base ? base + " " : "") + transcript;
    };
    recognition.onerror = () => {
      $("status").textContent = s().voiceError;
    };
    recognition.onend = () => {
      $("voice-btn").disabled = false;
      if ($("status").textContent === s().listening) {
        $("status").textContent = "";
      }
      $("goal").focus();
    };
    recognition.start();
  });
}

// ---------- language ----------

function applyLang() {
  const s = STRINGS[lang];
  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  $("t-title").textContent = s.title;
  $("t-subtitle").textContent = s.subtitle;
  $("goal").placeholder = s.goalPlaceholder;
  $("send-btn").textContent = s.send;
  $("voice-btn").textContent = s.voice;
  $("t-tech").textContent = s.tech;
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
  $("t-budget-label").textContent = s.budgetLabel;
  $("acceptance-btn").textContent = s.acceptance;
  $("lang-btn").textContent = s.langBtn;
  renderAgents({});
  if (currentRun) refreshRun();
}

$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  sendGoal();
});
$("goal").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    sendGoal();
  }
});
$("acceptance-btn").addEventListener("click", async () => {
  addBubble("team", STRINGS[lang].started);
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
setupVoice();
addBubble("team", STRINGS[lang].welcome);
