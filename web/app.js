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
    goalPlaceholder: "اكتب هدفك هنا، مثال: ابن حزمة إطلاق قهوة دارنا المختصة بصفحة هبوط وفيديو",
    send: "ابعت", voice: "اتكلم", listening: "بسمعك، اتكلم دلوقتي",
    voiceUnsupported: "المتصفح ده مش بيدعم الإدخال الصوتي. اكتب هدفك وهيمشي عادي.",
    voiceError: "الصوت ما اتسمعش كويس. جرب تاني أو اكتب الهدف.",
    welcome: "أهلا بيك. اكتب هدفك أو دوس اتكلم وقوله بصوتك، والفريق هيشتغل عليه ويرجعلك بالنتيجة هنا على طول.",
    examplesLabel: "أو جرب هدف جاهز:",
    examples: [
      "ابن حزمة إطلاق كاملة لقهوة دارنا المختصة: بن عربي فاخر 250 جرام بسعر 349 جنيه لعشاق القهوة في مصر، بحث بمصادر حقيقية عن القهوة المختصة، نظام تصميم، صفحة هبوط بسعر وأسئلة شائعة، فيديو عمودي 15 ثانية بمشاهد وترجمة، مشهد ثلاثي الأبعاد لعبوة القهوة، مراجعة، ودفتر تكلفة",
      "جهز صفحة هبوط لقهوة دارنا المختصة مع تصميم ومراجعة وسعر 349 جنيه",
      "اعمل فيديو عمودي بمشاهد وترجمة لإطلاق قهوة دارنا المختصة في مصر",
    ],
    needGoal: "اكتب الهدف الأول.",
    started: "تمام، بدأنا الشغل على هدفك.",
    working: (done, total, stages) =>
      `شغالين دلوقتي، خلصنا ${done} من ${total}. ${stages}`,
    pausedMsg: "الشغل واقف مؤقتا. تقدر تكمله من التفاصيل التقنية تحت.",
    doneMsg: "خلصنا. دي النتيجة:",
    needsChangesMsg: "خلص الشغل بس محتاج تعديلات. المراجع حجب الاعتماد، ودي الأسباب والنتيجة:",
    failedMsg: "الشغل وقع في النص. دي التفاصيل واللي طلع لحد دلوقتي:",
    cancelledMsg: "التشغيل اتلغى.",
    summaryLine: (done, total) => `خلص ${done} من ${total} مهمة.`,
    outputFolder: "مجلد النتيجة على الجهاز",
    open: "فتح", download: "تنزيل", producedBy: "من",
    cardVideo: "الفيديو", cardLanding: "صفحة الهبوط",
    cardDesign: "التصميم", cardResearch: "البحث",
    cardPlan: "الخطة والمواصفة", cardReview: "المراجعة",
    cardDesignBrief: "موجز التصميم", cardBlind: "المراجعة العمياء",
    blindPass: "عدت: المراجع الأعمى فهم المستند لوحده، والبناء بدأ بعده.",
    blindBlock: "اتحظرت: المراجع الأعمى لقى عيوب في التصميم، والبناء موقف.",
    blindDefects: "عيوب التصميم", blindUnanswered: "أسئلة من غير إجابة في المستند",
    blindFixes: "جولة الإصلاح",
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
    modelOn: (model, source) => source === "ollama"
      ? `الموديل شغال: ${model} من Ollama على الجهاز ده.`
      : `الموديل شغال: ${model}.`,
    modelOff: "وضع القوالب: مفيش موديل موصول، النتائج من قوالب جاهزة. شغل Ollama على الجهاز أو اضبط TEAM_MODEL_BASE_URL و TEAM_MODEL_NAME عشان الفريق يكتب بموديل حقيقي.",
    modelRunLine: (model) => `اتكتب بموديل: ${model}`,
    templateRunLine: "اتكتب بوضع القوالب، مفيش موديل كان موصول.",
    navChat: "الشات", navAccount: "حسابي", navAdmin: "لوحة الإدارة",
    logout: "خروج", login: "دخول", register: "اعمل حساب جديد",
    haveAccount: "عندي حساب، دخول", setupTitle: "إعداد حساب الإدارة",
    setupSub: "أول مرة هنا. اعمل حساب الإدارة، وبعدها المستخدمين يقدروا يسجلوا.",
    loginTitle: "سجل دخولك", registerTitle: "اعمل حسابك",
    authSub: "حسابك بيحفظ تشغيلاتك وباقتك وحدود استخدامك.",
    authName: "الاسم", authEmail: "البريد الإلكتروني",
    authPassword: "كلمة السر",
    account: "حسابي", plans: "الباقات", history: "تشغيلاتي",
    admin: "لوحة الإدارة", adminUsers: "المستخدمون",
    adminPlans: "تعديل الباقات", adminRuns: "أحدث التشغيلات",
    adminIntegrations: "التكاملات والأدوات",
    available: "متاح", unavailable: "غير متاح",
    sourcesTitle: "المصادر", noSources: "مفيش مصادر متاحة، الباحث امتنع بدل ما يخترع.",
    perMonth: "جنيه شهريا", priceNote: "أسعار مبدئية قابلة للتعديل من الإدارة، الدفع الإلكتروني لسه مش موصول.",
    runsUsed: (used, quota) => quota < 0
      ? `تشغيلات الشهر: ${used} من غير حد`
      : `تشغيلات الشهر: ${used} من ${quota}`,
    remaining: (n) => n === null ? "المتبقي: من غير حد" : `المتبقي: ${n} تشغيل`,
    tokensUsed: (n) => `توكن الشهر: ${n}`,
    currentPlan: "باقتك الحالية", upgrade: "اطلب الترقية",
    featureNames: { video: "فيديو", scene3d: "مشهد 3D", voice: "صوت",
                    research: "بحث بالمصادر", priority: "أولوية",
                    ai_features: "مزايا الذكاء الاصطناعي",
                    localization: "ترجمة المحتوى" },
    planLine: (p) => `${p.runs_per_month < 0 ? "تشغيلات من غير حد" : p.runs_per_month + " تشغيل شهريا"}، ميزانية ${p.token_budget_per_run} توكن للتشغيل، حفظ المخرجات ${p.retention_days} يوم`,
    statUsers: "المستخدمون", statPaid: "مستخدمون مدفوعون",
    statRevenue: "إيراد شهري تقديري (جنيه)",
    statRuns: "تشغيلات الشهر", statTokens: "توكن الشهر",
    statCost: "تكلفة الموديل الشهر",
    save: "حفظ", assignPlan: "الباقة",
    chatH: "المحادثة", goalLabel: "اكتب الهدف", navLabel: "التنقل",
    aiFeatures: "مزايا الذكاء الاصطناعي: هوية ومحتوى وتسويق",
    localize: "ترجمة المحتوى", localizeNone: "من غير ترجمة",
    cardBrand: "هوية البراند", cardContent: "حزمة المحتوى",
    cardMarketing: "ذكاء التسويق", cardVariants: "بدائل إبداعية",
    cardQuality: "درجة الجودة", cardNext: "الخطوات الجاية",
    cardDocs: "تأريض الوثائق", cardSecurity: "فحص الأمان",
    docsWarnings: "تحذيرات واجهات قديمة", securityPass: "عدى: مفيش نتائج خطيرة في مخرجاتنا.",
    securityBlock: "اتحظر: نتائج أمان خطيرة في المخرجات.",
    qualityLine: (score, max) => `الجودة ${score} من ${max}`,
    upgradeSent: "وصل طلب الترقية للإدارة.",
    pipeline: "خط الإنتاج", pipelineNone: "هدف حر",
    referenceUrl: "رابط صفحة مرجعية، بيانات عامة بس",
    referencePath: "مسار فيديو مرجعي جوه مساحة البيانات",
    voicePath: "مسار ملف صوت جوه مساحة البيانات",
    cardReference: "تحليل المرجع", cardSkills: "مهارات المحتوى",
    cardLint: "فحص الكابشن", pipelineLine: (name) => `خط الإنتاج: ${name}`,
    referenceNeedsFile: "محتاجين ملف الفيديو نفسه لتحليل اللقطات.",
    reframes: "نسخ الأبعاد", motionTemplates: "قوالب الحركة",
    docsNotApplicable: "غير منطبق على الهدف ده: مفيش مكتبة كود مذكورة، فمفيش وثائق مكتبات هتتقدم كدليل على المنتج.",
    marketContextOnly: "سياق سوق بس: المصادر دي عن السوق والمنافسين، مش دليل على المنتج نفسه.",
    qualityGateReason: "سبب حجب الجودة",
  },
  en: {
    title: "Ten Agent Team",
    subtitle: "Tell us what you want. The team works and brings the result back here",
    goalPlaceholder: "Write your goal, for example: launch Darna specialty coffee with a landing page and video",
    send: "Send", voice: "Speak", listening: "Listening, speak now",
    voiceUnsupported: "This browser does not support voice input. Typing works fine.",
    voiceError: "We could not hear that clearly. Try again or type the goal.",
    welcome: "Welcome. Type your goal or press Speak and say it, and the team will work on it and bring the result right back here.",
    examplesLabel: "Or try a ready goal:",
    examples: [
      "Build a complete launch package for Darna specialty coffee: premium Arabica 250g at EGP 349 for coffee lovers in Egypt, cited research on specialty coffee, design system, landing page with price and FAQ, 15 second scene based vertical video with captions, 3D scene of the coffee bag, review, and cost ledger",
      "Prepare a landing page for Darna specialty coffee with design, review, and EGP 349 price",
      "Make a scene based vertical captioned video to launch Darna specialty coffee in Egypt",
    ],
    needGoal: "Write the goal first.",
    started: "Got it, we started working on your goal.",
    working: (done, total, stages) =>
      `Working now, ${done} of ${total} done. ${stages}`,
    pausedMsg: "Work is paused. You can resume it from the technical details below.",
    doneMsg: "Done. Here is the result:",
    needsChangesMsg: "Finished, but needs changes. The reviewer blocked approval. Here are the reasons and the result:",
    failedMsg: "Something failed along the way. Here is what we have so far:",
    cancelledMsg: "The run was cancelled.",
    summaryLine: (done, total) => `${done} of ${total} tasks done.`,
    outputFolder: "Output folder on this machine",
    open: "Open", download: "Download", producedBy: "by",
    cardVideo: "Video", cardLanding: "Landing page",
    cardDesign: "Design", cardResearch: "Research",
    cardPlan: "Plan and specification", cardReview: "Review",
    cardDesignBrief: "Design brief", cardBlind: "Blind review",
    blindPass: "Passed: the blind reviewer understood the document alone, then building started.",
    blindBlock: "Blocked: the blind reviewer found design defects, building stopped.",
    blindDefects: "Design defects", blindUnanswered: "Questions the document could not answer",
    blindFixes: "Fix round",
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
    modelOn: (model, source) => source === "ollama"
      ? `Model connected: ${model} via Ollama on this machine.`
      : `Model connected: ${model}.`,
    modelOff: "Template mode: no model connected, results come from templates. Start Ollama on this machine, or set TEAM_MODEL_BASE_URL and TEAM_MODEL_NAME, so the team writes with a real model.",
    modelRunLine: (model) => `Written by model: ${model}`,
    templateRunLine: "Written in template mode, no model was connected.",
    navChat: "Chat", navAccount: "My account", navAdmin: "Admin panel",
    logout: "Log out", login: "Log in", register: "Create account",
    haveAccount: "I have an account, log in",
    setupTitle: "Set up the admin account",
    setupSub: "First time here. Create the admin account, then users can register.",
    loginTitle: "Log in", registerTitle: "Create your account",
    authSub: "Your account keeps your runs, plan, and usage limits.",
    authName: "Name", authEmail: "Email", authPassword: "Password",
    account: "My account", plans: "Plans", history: "My runs",
    admin: "Admin panel", adminUsers: "Users",
    adminPlans: "Edit plans", adminRuns: "Recent runs",
    adminIntegrations: "Integrations and tools",
    available: "Available", unavailable: "Unavailable",
    sourcesTitle: "Sources", noSources: "No sources available. The researcher abstained instead of inventing.",
    perMonth: "EGP per month",
    priceNote: "Placeholder prices, editable by the admin. Online payment is not connected yet.",
    runsUsed: (used, quota) => quota < 0
      ? `Runs this month: ${used}, unlimited`
      : `Runs this month: ${used} of ${quota}`,
    remaining: (n) => n === null ? "Remaining: unlimited" : `Remaining: ${n} runs`,
    tokensUsed: (n) => `Tokens this month: ${n}`,
    currentPlan: "Your current plan", upgrade: "Request upgrade",
    featureNames: { video: "Video", scene3d: "3D scene", voice: "Voice",
                    research: "Cited research", priority: "Priority",
                    ai_features: "AI features",
                    localization: "Localization" },
    planLine: (p) => `${p.runs_per_month < 0 ? "Unlimited runs" : p.runs_per_month + " runs per month"}, ${p.token_budget_per_run} token budget per run, ${p.retention_days} day artifact retention`,
    statUsers: "Users", statPaid: "Paid users",
    statRevenue: "Estimated monthly revenue (EGP)",
    statRuns: "Runs this month", statTokens: "Tokens this month",
    statCost: "Model cost this month",
    save: "Save", assignPlan: "Plan",
    chatH: "Conversation", goalLabel: "Write your goal",
    navLabel: "Navigation",
    aiFeatures: "AI features: brand, content, marketing",
    localize: "Localize content", localizeNone: "No translation",
    cardBrand: "Brand kit", cardContent: "Content pack",
    cardMarketing: "Marketing intelligence",
    cardVariants: "Creative variants", cardQuality: "Quality score",
    cardNext: "Next actions",
    cardDocs: "Docs grounding", cardSecurity: "Security check",
    docsWarnings: "Deprecated API warnings",
    securityPass: "Passed: no critical findings in our generated output.",
    securityBlock: "Blocked: critical security findings in generated output.",
    qualityLine: (score, max) => `Quality ${score} of ${max}`,
    upgradeSent: "Upgrade request sent to the admin.",
    pipeline: "Production pipeline", pipelineNone: "Free goal",
    referenceUrl: "Reference page URL, metadata only",
    referencePath: "Reference video path in data workspace",
    voicePath: "Voice file path in data workspace",
    cardReference: "Reference analysis", cardSkills: "Content skills",
    cardLint: "Caption lint", pipelineLine: (name) => `Pipeline: ${name}`,
    referenceNeedsFile: "We need the video file itself for shot analysis.",
    reframes: "Aspect versions", motionTemplates: "Motion templates",
    docsNotApplicable: "Not applicable for this goal: no code library was named, so no library docs are presented as product evidence.",
    marketContextOnly: "Market context only: these sources describe the market and competitors, not proof about this product.",
    qualityGateReason: "Quality gate reason",
  },
};

let lang = localStorage.getItem("ten-agent-lang") || "en";
if (!STRINGS[lang]) lang = "en";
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
  if (!res.ok) {
    const err = new Error(lang === "ar" ? (data.error_ar || data.error) : (data.error_en || data.error || data.error_ar) || res.statusText);
    err.data = data;
    throw err;
  }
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

function renderExamples() {
  const s = STRINGS[lang];
  const box = $("examples");
  if (!box || box.dataset.done) return;
  box.dataset.lang = lang;
  box.innerHTML = `<p class="muted examples-label">${esc(s.examplesLabel)}</p>` +
    s.examples.map((goal) =>
      `<button type="button" class="example-chip">${esc(goal)}</button>`
    ).join("");
  box.querySelectorAll(".example-chip").forEach((chip) =>
    chip.addEventListener("click", () => {
      $("goal").value = chip.textContent;
      sendGoal();
    }));
}

function hideExamples() {
  const box = $("examples");
  if (box) { box.dataset.done = "1"; box.innerHTML = ""; }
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
  const runModel = data.run && data.run.summary && data.run.summary.model;
  if (runModel) {
    summary += `<p class="muted">${esc(runModel.mode === "model"
      ? s.modelRunLine(runModel.model) : s.templateRunLine)}</p>`;
  }
  const runPipeline = data.run && data.run.summary && data.run.summary.pipeline;
  if (runPipeline) {
    summary += `<p class="muted">${esc(s.pipelineLine(
      lang === "ar" ? runPipeline.label_ar : runPipeline.label_en))}</p>`;
  }
  if (output.folder) {
    summary += `<p class="muted">${esc(s.outputFolder)}: ` +
      `<span dir="ltr">${esc(output.folder)}</span></p>`;
  }
  const gate = data.run && data.run.summary && data.run.summary.quality_gate;
  if (gate && gate.decision === "request_changes") {
    summary += `<p><strong>${esc(s.qualityGateReason)}:</strong> ` +
      `${esc(gate.reason || "")}</p>`;
    if ((gate.failing_checks || []).length) {
      summary += `<p class="muted">${esc(gate.failing_checks.join(", "))}</p>`;
    }
  }
  const runStatus = data.run && data.run.status;
  const summaryTitle = runStatus === "needs_changes"
    ? s.needsChangesMsg.replace(/:$/, "")
    : runStatus === "failed" ? s.failedMsg.replace(/:$/, "")
    : runStatus === "cancelled" ? s.cancelledMsg
    : s.doneMsg.replace(/:$/, "");
  cards.push(resultCard(summaryTitle, summary));

  // Video card: player, or the honest reason there is none.
  const video = artifacts.find((a) => a.name.endsWith(".mp4"));
  const videoJob = byName("video_job.json");
  if (video) {
    let videoBody = `<video class="preview-video" controls src="${esc(video.view_url)}"></video>` +
      fileLinks(video);
    const square = byName("teaser_square.mp4");
    const wide = byName("teaser_wide.mp4");
    const wordCaps = byName("captions_word_by_word.srt");
    if (square || wide || wordCaps) {
      videoBody += `<p><strong>${esc(s.reframes)}:</strong> 9:16` +
        (square ? `, 1:1 ${fileLinks(square)}` : "") +
        (wide ? `, 16:9 ${fileLinks(wide)}` : "") + `</p>`;
      if (wordCaps) videoBody += fileLinks(wordCaps);
    }
    if (videoJob) {
      try {
        const job = JSON.parse(await artifactText(videoJob));
        if ((job.motion_templates || []).length) {
          videoBody += `<p class="muted">${esc(s.motionTemplates)}: ` +
            `${esc(job.motion_templates.join(", "))}</p>`;
        }
      } catch (e) { /* player above is enough */ }
    }
    cards.push(resultCard(s.cardVideo, videoBody));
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

  const referenceArt = byName("reference_analysis.json");
  if (referenceArt) {
    try {
      const ref = JSON.parse(await artifactText(referenceArt));
      let body = `<p><strong>${esc(ref.status || "")}</strong></p>`;
      if (ref.title) body += `<p>${esc(ref.title)}</p>`;
      if (ref.reason) body += `<p>${esc(ref.reason)}</p>`;
      if (ref.next_step) body += `<p class="muted">${esc(ref.next_step)}</p>`;
      if ((ref.shot_list || []).length) {
        body += `<ul class="list">${ref.shot_list.map((shot) =>
          `<li><span>Shot ${esc(shot.shot)}: ${esc(shot.start_s)}s to ${esc(shot.end_s)}s</span><span>${esc(shot.thumbnail)}</span></li>`).join("")}</ul>`;
      }
      if (ref.pacing) {
        body += `<p class="muted">${esc(ref.pacing.duration_s)}s, ` +
          `${esc(ref.pacing.sampled_shots)} sampled shots, ` +
          `${esc(ref.pacing.average_shot_s)}s average</p>`;
      }
      if (ref.caption_observations) {
        body += `<p>${esc(ref.caption_observations)}</p>`;
      }
      cards.push(resultCard(s.cardReference, body + fileLinks(referenceArt)));
    } catch (e) { /* files card still links it */ }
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
    let body = `<p class="excerpt">${esc(plainExcerpt(await artifactText(research)))}</p>`;
    const sourcesArt = byName("research_sources.json");
    let sources = [];
    if (sourcesArt) {
      try {
        const parsed = JSON.parse(await artifactText(sourcesArt));
        sources = (parsed.sources || []).filter((src) =>
          /^https?:\/\//.test(src.url || ""));
        if (parsed.evidence_scope === "market_context_only") {
          body += `<p><strong>${esc(s.marketContextOnly)}</strong></p>`;
        }
      } catch (e) { /* excerpt above is enough */ }
    }
    if (sources.length) {
      body += `<p><strong>${esc(s.sourcesTitle)}</strong></p><ul class="list">` +
        sources.map((src) =>
          `<li><a href="${esc(src.url)}" target="_blank" rel="noopener noreferrer">${esc(src.title || src.url)}</a>` +
          (src.source_type ? ` <small>[${esc(src.source_type)}${src.relevance_score !== undefined ? ", " + esc(src.relevance_score) : ""}]</small>` : "") +
          ((src.date_display || src.date) ? ` <small>${esc(src.date_display || src.date)}</small>` : "") + `</li>`).join("") +
        `</ul>`;
    } else {
      body += `<p class="muted">${esc(s.noSources)}</p>`;
    }
    cards.push(resultCard(s.cardResearch, body + fileLinks(research)));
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

  const briefArt = byName("design_brief_fixed.md") || byName("design_brief.md");
  if (briefArt) {
    cards.push(resultCard(s.cardDesignBrief,
      `<p class="excerpt">${esc(plainExcerpt(await artifactText(briefArt)))}</p>` +
      fileLinks(briefArt)));
  }

  const blindArt = byName("blind_review_recheck.json") || byName("blind_review.json");
  if (blindArt) {
    let body = "";
    try {
      const blind = JSON.parse(await artifactText(blindArt));
      body += `<p><strong>${esc(blind.decision === "pass" ? s.blindPass : s.blindBlock)}</strong></p>`;
      const questions = blind.questions || [];
      body += `<ul class="list">${questions.map((q) =>
        `<li><span>${esc(q.answered ? "✓" : "✗")} ${esc(q.question)}</span></li>`).join("")}</ul>`;
      if ((blind.unanswered || []).length) {
        body += `<p><strong>${esc(s.blindUnanswered)}:</strong></p>` +
          `<ul class="list">${blind.unanswered.map((u) =>
            `<li><span>${esc(u)}</span></li>`).join("")}</ul>`;
      }
      if ((blind.defects || []).length) {
        body += `<p><strong>${esc(s.blindDefects)}:</strong></p>` +
          `<ul class="list">${blind.defects.map((d) =>
            `<li><span>${esc(d.detail)} ${esc(d.fix)}</span></li>`).join("")}</ul>`;
      }
      if ((blind.misunderstandings || []).length) {
        body += `<ul class="list">${blind.misunderstandings.map((m) =>
          `<li><span>${esc(m)}</span></li>`).join("")}</ul>`;
      }
      const firstBlind = byName("blind_review.json");
      if (firstBlind && firstBlind.id !== blindArt.id) {
        body += `<p class="muted">${esc(s.blindFixes)}: ${esc(firstBlind.name)}</p>` +
          fileLinks(firstBlind);
      }
    } catch (e) { /* card still links the file */ }
    cards.push(resultCard(s.cardBlind, body + fileLinks(blindArt)));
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
    let body = line ? `<p>${esc(line)}</p>` : "";
    const notes = byName("review_notes.md");
    if (notes) {
      body += `<p class="excerpt">${esc(plainExcerpt(await artifactText(notes)))}</p>`;
    }
    cards.push(resultCard(s.cardReview,
      body + fileLinks(review) + (notes ? fileLinks(notes) : "")));
  }

  const ledger = data.ledger || {};
  if (ledger.total_tokens !== undefined) {
    const ledgerArt = byName("ledger_report.json");
    cards.push(resultCard(s.cardLedger,
      `<p>${esc(s.ledgerLine(ledger.total_tokens, ledger.cost))}</p>` +
      (ledgerArt ? fileLinks(ledgerArt) : "")));
  }

  const aiArt = byName("ai_features.json");
  if (aiArt) {
    try {
      const pack = JSON.parse(await artifactText(aiArt));
      const brand = pack.brand_kit || {};
      cards.push(resultCard(s.cardBrand,
        `<p><strong>${esc(pack.product || "")}</strong></p>` +
        `<p>${esc(brand.tagline || "")}</p>` +
        `<p class="muted">${esc((brand.name_options || []).join(", "))}</p>` +
        `<p>${esc(brand.voice || "")}</p>` +
        `<p class="muted">${esc(brand.palette_rationale || "")}</p>` +
        fileLinks(aiArt)));
      const content = pack.content_pack || {};
      const captions = content.captions || {};
      cards.push(resultCard(s.cardContent,
        Object.entries(captions).map(([platform, caption]) =>
          `<p><strong>${esc(platform)}:</strong> ${esc(caption)}</p>`
        ).join("") +
        `<p class="muted">${esc((content.hashtags || []).join(" "))}</p>` +
        `<p>${esc((content.hooks || []).join(" | "))}</p>` +
        `<ul class="list">${(content.calendar_7_days || []).map((d) =>
          `<li><span>Day ${esc(d.day)}: ${esc(d.post)}</span></li>`
        ).join("")}</ul>` + fileLinks(aiArt)));
      const skills = pack.content_skills || {};
      if (skills.script) {
        cards.push(resultCard(s.cardSkills,
          `<p><strong>${esc(skills.title || "")}</strong></p>` +
          `<p>${esc(skills.hook || "")}</p>` +
          `<ul class="list">${(skills.script || []).map((item) =>
            `<li><span>${esc(item.beat)}: ${esc(item.line)}</span></li>`).join("")}</ul>` +
          `<p><strong>SEO:</strong> ${esc((skills.seo || {}).title || "")}</p>` +
          `<p class="muted">${esc((skills.chapters || []).map((c) => `${c.time} ${c.title}`).join(" | "))}</p>` +
          `<p>${esc((skills.retention_plan || []).join(" "))}</p>` +
          `<p class="muted">${esc((skills.audit || []).join(" "))}</p>` +
          `<p>${esc(skills.comment_reply_draft || "")}</p>` +
          fileLinks(aiArt)));
      }
      const lint = pack.caption_lint || {};
      if (lint.platforms) {
        cards.push(resultCard(s.cardLint,
          `<p><strong>${esc(lint.verdict || "")}</strong></p>` +
          Object.entries(lint.platforms).map(([platform, report]) =>
            `<p><strong>${esc(platform)}:</strong> ${esc(report.verdict)} ` +
            `(${esc(report.chars)} chars)</p>` +
            `<ul class="list">${(report.findings || []).map((f) =>
              `<li><span>${esc(f.rule)}: ${esc(f.status)}</span><span>${esc(f.evidence)}</span></li>`).join("")}</ul>`
          ).join("") + fileLinks(aiArt)));
      }
      const marketing = pack.marketing_intelligence || {};
      cards.push(resultCard(s.cardMarketing,
        `<p>${esc(marketing.positioning || "")}</p>` +
        `<p class="muted">${esc(marketing.pricing_suggestion || "")}</p>` +
        `<p><strong>SEO:</strong> ${esc(marketing.seo_title || "")}</p>` +
        `<p class="muted">${esc(marketing.seo_meta || "")}</p>` +
        `<p>${esc((marketing.keywords || []).join(", "))}</p>` +
        fileLinks(aiArt)));
      const variants = pack.variants || {};
      cards.push(resultCard(s.cardVariants,
        `<ul class="list">${(variants.headlines || []).map((h) =>
          `<li><span>${esc(h)}</span></li>`).join("")}</ul>` +
        `<p>${esc((variants.video_hooks || []).join(" | "))}</p>` +
        `<p>${esc((variants.ctas || []).join(" | "))}</p>` +
        `<p class="muted">${esc(variants.recommended || "")}</p>` +
        fileLinks(aiArt)));
      const gateQuality = data.run && data.run.summary &&
        data.run.summary.quality_gate &&
        data.run.summary.quality_gate.final_quality;
      const quality = gateQuality || pack.quality || {};
      cards.push(resultCard(s.cardQuality,
        `<p><strong>${esc(s.qualityLine(quality.score ?? 0,
          quality.max ?? 100))}</strong></p>` +
        `<ul class="list">${Object.entries(quality.breakdown || {})
          .map(([key, item]) =>
            `<li><span>${esc(key)}</span><span>${esc(item.earned)} / ${esc(item.max)}</span></li>`)
          .join("")}</ul>` + fileLinks(aiArt)));
      cards.push(resultCard(s.cardNext,
        `<ul class="list">${(pack.next_actions || []).map((a) =>
          `<li><span>${esc(a)}</span></li>`).join("")}</ul>` +
        `<p class="muted">${esc((pack.risks || []).join(" "))}</p>` +
        fileLinks(aiArt)));
    } catch (e) { /* files card still links the pack */ }
  }

  const docsArt = byName("docs_grounding.json");
  if (docsArt) {
    try {
      const docs = JSON.parse(await artifactText(docsArt));
      let body = "";
      if (docs.status === "not_applicable" || !(docs.sources || []).length) {
        body += `<p>${esc(s.docsNotApplicable)}</p>`;
      }
      body += `<ul class="list">${(docs.sources || []).map((src) =>
        `<li><span><a href="${esc(src.url)}" target="_blank" rel="noopener noreferrer">${esc(src.title || src.label)}</a></span><span>${esc(src.library)}</span></li>`).join("")}</ul>`;
      if ((docs.deprecated_warnings || []).length) {
        body += `<p><strong>${esc(s.docsWarnings)}:</strong></p><ul class="list">${docs.deprecated_warnings.map((w) =>
          `<li><span>${esc(w.message)} ${esc(w.fix)}</span></li>`).join("")}</ul>`;
      }
      cards.push(resultCard(s.cardDocs, body + fileLinks(docsArt)));
    } catch (e) { /* files card still links it */ }
  }

  const securityArt = byName("security_check.json");
  if (securityArt) {
    try {
      const sec = JSON.parse(await artifactText(securityArt));
      let body = `<p><strong>${esc(sec.decision === "pass" ? s.securityPass : s.securityBlock)}</strong></p>`;
      body += `<ul class="list">${(sec.findings || []).map((f) =>
        `<li><span>${esc(f.severity)}: ${esc(f.message)}</span><span>${esc(f.source)}:${esc(f.line)}</span></li>`).join("")}</ul>`;
      body += `<p class="muted">${esc(sec.scope || "")}</p>`;
      cards.push(resultCard(s.cardSecurity, body + fileLinks(securityArt)));
    } catch (e) { /* files card still links it */ }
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
  if (!approvalsBubble) approvalsBubble = addHtmlBubble("team approval", html);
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

async function loadModelStatus() {
  const s = STRINGS[lang];
  try {
    const data = await api("/api/model");
    $("model-status").textContent = data.mode === "model"
      ? s.modelOn(data.model, data.source) : s.modelOff;
  } catch (e) {
    $("model-status").textContent = "";
  }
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
  const stages = running.length ? running.join(lang === "ar" ? "، " : ", ") + "." : "";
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
      if (!progressBubble) progressBubble = addBubble("team working", text);
      else progressBubble.textContent = text;
      progressBubble.classList.toggle("working", status === "running");
      $("status").textContent = text;
    } else if (["done", "failed", "cancelled", "needs_changes"].includes(status)) {
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      const finalText = status === "done" ? s.doneMsg
        : status === "needs_changes" ? s.needsChangesMsg
        : status === "failed" ? s.failedMsg : s.cancelledMsg;
      if (progressBubble) {
        progressBubble.textContent = finalText;
        progressBubble.classList.remove("working");
        if (status === "failed" || status === "needs_changes") progressBubble.classList.add("error");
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
  hideExamples();
  addBubble("user", goal);
  $("goal").value = "";
  addBubble("team", s.started);
  try {
    const data = await api("/api/runs", {
      method: "POST",
      body: JSON.stringify({
        goal, budget_tokens: Number($("budget").value),
        ai_features: $("ai-features").checked,
        localize_to: $("localize-to").value,
        pipeline: $("pipeline").value,
        reference_url: $("reference-url").value.trim(),
        reference_path: $("reference-path").value.trim(),
        voice_path: $("voice-path").value.trim(),
      }),
    });
    if (data.run_id) watch(data.run_id);
  } catch (e) {
    addBubble("team error", String(e.message || e));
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

let pipelinesCache = [];
async function loadPipelines() {
  const select = $("pipeline");
  if (!select) return;
  if (!pipelinesCache.length) {
    try { pipelinesCache = await api("/api/pipelines"); }
    catch (e) { pipelinesCache = []; }
  }
  const current = select.value;
  select.innerHTML = `<option value="" id="t-pipeline-none">${esc(STRINGS[lang].pipelineNone)}</option>` +
    pipelinesCache.map((p) =>
      `<option value="${esc(p.code)}">${esc(lang === "ar" ? p.label_ar : p.label_en)}</option>`).join("");
  select.value = current;
  select.onchange = () => {
    const preset = pipelinesCache.find((p) => p.code === select.value);
    if (preset) $("goal").value = lang === "ar" ? preset.goal_ar : preset.goal_en;
  };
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
  $("chat-h").textContent = s.chatH;
  $("t-goal-label").textContent = s.goalLabel;
  $("main-nav").setAttribute("aria-label", s.navLabel);
  $("t-ai-features").textContent = s.aiFeatures;
  $("t-localize").textContent = s.localize;
  $("t-localize-none").textContent = s.localizeNone;
  $("t-pipeline").textContent = s.pipeline;
  $("t-pipeline-none").textContent = s.pipelineNone;
  $("t-reference-url").textContent = s.referenceUrl;
  $("t-reference-path").textContent = s.referencePath;
  $("t-voice-path").textContent = s.voicePath;
  loadPipelines();
  document.title = s.title;
  const welcome = document.querySelector(".bubble.welcome");
  if (welcome) welcome.textContent = s.welcome;
  if (!$("examples").dataset.done) renderExamples();
  renderAgents({});
  loadModelStatus();
  applyAuthState();
  if (!$("account-card").hidden) loadAccount();
  if (!$("admin-card").hidden) loadAdmin();
  if (currentRun) {
    resultRenderedFor = null;
    refreshRun();
  }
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
  localStorage.setItem("ten-agent-lang", lang);
  applyLang();
});

// ---------- accounts and panels ----------

let currentUser = null;
let currentPlan = null;
let authMode = "login";

function showPanel(name) {
  $("chat-card").hidden = name !== "chat";
  $("tech-details").hidden = name !== "chat" || !currentUser;
  $("account-card").hidden = name !== "account";
  $("admin-card").hidden = name !== "admin";
  if (name === "account") loadAccount();
  if (name === "admin") loadAdmin();
}

function applyAuthState() {
  const s = STRINGS[lang];
  $("auth-card").hidden = Boolean(currentUser);
  $("chat-card").hidden = !currentUser;
  $("tech-details").hidden = !currentUser;
  $("account-card").hidden = true;
  $("admin-card").hidden = true;
  $("logout-btn").hidden = !currentUser;
  $("voice-btn").disabled = Boolean(currentUser && currentPlan
    && currentUser.role !== "admin"
    && !(currentPlan.features || {}).voice);
  $("nav-admin").hidden = !(currentUser && currentUser.role === "admin");
  $("nav-chat").textContent = s.navChat;
  $("nav-account").textContent = s.navAccount;
  $("nav-admin").textContent = s.navAdmin;
  $("logout-btn").textContent = s.logout;
  $("t-account").textContent = s.account;
  $("t-plans").textContent = s.plans;
  $("t-history").textContent = s.history;
  $("t-admin").textContent = s.admin;
  $("t-admin-users").textContent = s.adminUsers;
  $("t-admin-plans").textContent = s.adminPlans;
  $("t-admin-runs").textContent = s.adminRuns;
  $("t-admin-integrations").textContent = s.adminIntegrations;
  $("t-auth-name").textContent = s.authName;
  $("t-auth-email").textContent = s.authEmail;
  $("t-auth-password").textContent = s.authPassword;
  if (!currentUser) {
    $("auth-title").textContent = authMode === "setup" ? s.setupTitle
      : authMode === "register" ? s.registerTitle : s.loginTitle;
    $("auth-subtitle").textContent =
      authMode === "setup" ? s.setupSub : s.authSub;
    $("auth-submit").textContent = authMode === "login" ? s.login
      : authMode === "setup" ? s.setupTitle : s.register;
    $("auth-toggle").textContent =
      authMode === "login" ? s.register : s.haveAccount;
    $("auth-toggle").hidden = authMode === "setup";
    $("auth-name").closest("form").querySelectorAll(
      "#auth-name, #t-auth-name").forEach((el) => {
        el.style.display = authMode === "login" ? "none" : "";
      });
  }
}

async function loadMe() {
  try {
    const data = await api("/api/auth/me");
    currentUser = data.user;
    currentPlan = data.plan;
    if (!currentUser && data.setup_needed) authMode = "setup";
  } catch (e) {
    currentUser = null;
  }
  applyAuthState();
  const path = window.location.pathname;
  if (currentUser && path === "/admin" && currentUser.role === "admin") {
    showPanel("admin");
  } else if (currentUser && path === "/account") {
    showPanel("account");
  }
}

function planCard(plan, currentCode) {
  const s = STRINGS[lang];
  const name = lang === "ar" ? plan.name_ar : plan.name_en;
  const features = Object.entries(plan.features || {})
    .filter(([, on]) => on)
    .map(([key]) => s.featureNames[key] || key).join(lang === "ar" ? "، " : ", ");
  const current = plan.code === currentCode;
  return `<article class="plan-card${current ? " current" : ""}">
    <h4>${esc(name)}</h4>
    <p class="plan-price">${esc(plan.price_egp)} <small>${esc(s.perMonth)}</small></p>
    <p>${esc(s.planLine(plan))}</p>
    <p class="muted">${esc(features)}</p>
    ${current ? `<p><strong>${esc(s.currentPlan)}</strong></p>`
      : `<button type="button" data-upgrade="${esc(plan.code)}">${esc(s.upgrade)}</button>`}
  </article>`;
}

async function loadAccount() {
  const s = STRINGS[lang];
  try {
    const data = await api("/api/account");
    const plan = data.plan || {};
    const quota = plan.runs_per_month ?? 0;
    const pct = quota > 0
      ? Math.min(100, Math.round(data.usage.runs / quota * 100)) : 0;
    $("account-body").innerHTML = `
      <p><strong>${esc(data.user.name)}</strong>
      <span class="muted" dir="ltr">${esc(data.user.email)}</span></p>
      <p>${esc(s.currentPlan)}: <strong>${esc(lang === "ar" ? plan.name_ar : plan.name_en)}</strong>
      (${esc(plan.price_egp)} ${esc(s.perMonth)})</p>
      <p>${esc(s.runsUsed(data.usage.runs, quota))}،
      ${esc(s.remaining(data.remaining_runs))}،
      ${esc(s.tokensUsed(data.usage.tokens))}</p>
      ${quota > 0 ? `<div class="usage-bar"><span style="width:${pct}%"></span></div>` : ""}`;
    $("plans-grid").innerHTML =
      data.plans.map((p) => planCard(p, plan.code)).join("") +
      `<p class="muted">${esc(s.priceNote)}</p>`;
    $("history-list").innerHTML = data.history.map((r) =>
      `<li><span>${esc(r.goal)}</span>${badge(r.status)}</li>`).join("");
    document.querySelectorAll("[data-upgrade]").forEach((b) =>
      b.addEventListener("click", async () => {
        const res = await api("/api/upgrade-request", {
          method: "POST",
          body: JSON.stringify({ plan_code: b.dataset.upgrade }),
        });
        b.textContent = (lang === "ar" ? res.message_ar : res.message_en) || s.upgradeSent;
        b.disabled = true;
      }));
  } catch (e) {
    $("account-body").textContent = String(e.message || e);
  }
}

async function loadAdmin() {
  const s = STRINGS[lang];
  try {
    const [overview, users, plans] = await Promise.all([
      api("/api/admin/overview"), api("/api/admin/users"),
      api("/api/admin/plans"),
    ]);
    const stats = [
      [s.statUsers, overview.users], [s.statPaid, overview.paid_users],
      [s.statRevenue, overview.revenue_estimate_egp],
      [s.statRuns, overview.runs_this_month],
      [s.statTokens, overview.tokens_this_month],
      [s.statCost, overview.model_cost_this_month],
    ];
    $("admin-stats").innerHTML = stats.map(([label, value]) =>
      `<div class="stat-card"><strong>${esc(value)}</strong>` +
      `<span>${esc(label)}</span></div>`).join("") +
      `<p class="muted">${esc(overview.model.detail || "")}</p>` +
      `<p class="muted">${esc(overview.paid_users_definition || "")} ` +
      `${esc(overview.revenue_estimate_note || "")}</p>` +
      `<p class="muted">${esc(overview.usage_source || "")} ` +
      `System runs: ${esc(overview.system_runs_this_month ?? 0)}, ` +
      `system tokens: ${esc(overview.system_tokens_this_month ?? 0)}.</p>`;
    $("admin-users").innerHTML = users.map((u) => `
      <div class="admin-row">
        <span><strong>${esc(u.name)}</strong>
        <small dir="ltr">${esc(u.email)}</small>
        <small>${esc(u.role)}، ${esc(s.runsUsed(u.usage.runs, -1))}</small></span>
        <label>${esc(s.assignPlan)}
          <select data-user-plan="${esc(u.id)}">
            ${plans.map((p) => `<option value="${esc(p.code)}"${
              p.code === u.plan_code ? " selected" : ""}>${
              esc(lang === "ar" ? p.name_ar : p.name_en)}</option>`).join("")}
          </select>
        </label>
      </div>`).join("");
    document.querySelectorAll("[data-user-plan]").forEach((sel) =>
      sel.addEventListener("change", async () => {
        await api(`/api/admin/users/${sel.dataset.userPlan}/plan`, {
          method: "POST",
          body: JSON.stringify({ plan_code: sel.value }),
        });
        loadAdmin();
      }));
    $("admin-plans").innerHTML = plans.map((p) => `
      <form class="admin-row" data-plan-form="${esc(p.code)}">
        <strong>${esc(lang === "ar" ? p.name_ar : p.name_en)}</strong>
        <label>${esc(s.perMonth)}
          <input type="number" name="price_egp" value="${esc(p.price_egp)}" min="0"></label>
        <label>runs
          <input type="number" name="runs_per_month" value="${esc(p.runs_per_month)}"></label>
        <label>tokens
          <input type="number" name="token_budget_per_run" value="${esc(p.token_budget_per_run)}" min="1000"></label>
        <button type="submit">${esc(s.save)}</button>
      </form>`).join("");
    document.querySelectorAll("[data-plan-form]").forEach((form) =>
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const data = Object.fromEntries(new FormData(form).entries());
        for (const key of Object.keys(data)) data[key] = Number(data[key]);
        await api(`/api/admin/plans/${form.dataset.planForm}`, {
          method: "POST", body: JSON.stringify(data),
        });
        loadAdmin();
      }));
    const integrations = (overview.integrations
      && overview.integrations.integrations) || [];
    $("admin-integrations").innerHTML = integrations.map((item) => {
      const servers = (item.servers || []).map((srv) =>
        `<small dir="ltr">${esc(srv.name)}: ${esc(srv.status)}` +
        (srv.tool_count !== null && srv.tool_count !== undefined
          ? `, ${esc(srv.tool_count)} tools` : "") + `</small>`).join("");
      return `<div class="admin-row">
        <span><strong>${esc(item.label)}</strong>
        <small>${esc(item.detail || "")}</small>${servers}
        ${item.hint ? `<small>${esc(item.hint)}</small>` : ""}</span>
        <span class="badge ${item.available ? "done" : "failed"}">${esc(item.available ? s.available : s.unavailable)}</span>
      </div>`;
    }).join("");
    $("admin-runs").innerHTML = overview.recent_runs.map((r) =>
      `<li><span dir="ltr">${esc(r.user_email || "-")}</span>` +
      `<span>${esc(r.plan_code || "-")}، ${esc(r.tokens)} tokens</span>` +
      `${badge(r.status)}</li>`).join("");
  } catch (e) {
    $("admin-stats").textContent = String(e.message || e);
  }
}

$("auth-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const path = authMode === "setup" ? "/api/setup"
    : authMode === "register" ? "/api/register" : "/api/login";
  try {
    const data = await api(path, {
      method: "POST",
      body: JSON.stringify({
        name: $("auth-name").value,
        email: $("auth-email").value,
        password: $("auth-password").value,
      }),
    });
    currentUser = data.user;
    currentPlan = data.plan;
    $("auth-error").textContent = "";
    applyAuthState();
    loadAgents();
    loadModelStatus();
  } catch (e) {
    $("auth-error").textContent = String(e.message || e);
  }
});
$("auth-toggle").addEventListener("click", () => {
  authMode = authMode === "login" ? "register" : "login";
  applyAuthState();
});
$("logout-btn").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST", body: "{}" }).catch(() => {});
  currentUser = null;
  authMode = "login";
  applyAuthState();
});
$("nav-chat").addEventListener("click", () => showPanel("chat"));
$("nav-account").addEventListener("click", () => showPanel("account"));
$("nav-admin").addEventListener("click", () => showPanel("admin"));

applyLang();
setupVoice();
addBubble("team welcome", STRINGS[lang].welcome);
loadMe().then(() => {
  if (currentUser) loadAgents();
});
