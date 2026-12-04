"use strict";
(() => {
  const find = (id) => document.getElementById(id);
  const form = find("codingPromptForm");
  const selector = find("codingAgent");
  const status = find("codingStatus");
  const log = find("codingTranscript");
  const prompt = find("codingPrompt");
  const microphone = find("codingMic");
  const submit = find("codingSubmit");
  const check = find("codingCheck");
  const stop = find("codingStop");
  const voiceLanguage = find("codingVoiceLanguage");
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const remember = find("codingRemember");
  const clear = find("codingClear");
  const fileInput = find("codingFile");
  const includeMarket = find("codingMarket");
  const contextPanel = find("codingContext");
  const storageKey = "stamp.coding-chat.v1";

  const pendingKey = "stamp.coding-chat.pending.v1";
  let pending;
  let pendingHistory;
  let pendingDraft;
  const waitLimit = 30 * 60 * 1000;

  try {
    const job = JSON.parse(localStorage.getItem(pendingKey));
    if (job && Number.isFinite(job.created) && /^(?:[1-9][0-9]{0,19}|[a-f0-9]{32})$/.test(job.id)
        && [...selector.options].some(option => option.value === job.agent)
        && Date.now() - job.created < 86400000) {
      pending = job;
      pendingHistory = job.history;
      pendingDraft = typeof job.draft === "string" ? job.draft : job.history?.at(-1)?.text;
    }
  } catch {
    // The conversation still works in this tab when storage is unavailable.
  }

  function setPending(job) {
    pending = job;
    try {
      if (job) localStorage.setItem(pendingKey, JSON.stringify(job));
      else localStorage.removeItem(pendingKey);
    } catch {
      // Keep in-memory recovery when storage is unavailable.
    }
  }

  function storedChat() {
    try {
      return JSON.parse(localStorage.getItem(storageKey)) || {};
    } catch {
      return {};
    }
  }

  const saved = storedChat();
  const histories = new Map(Array.isArray(saved.histories) ? saved.histories : []);
  const messages = new Map(Array.isArray(saved.messages) ? saved.messages : []);
  remember.checked = Boolean(saved.histories);

  function saveChats() {
    try {
      if (remember.checked) {
        localStorage.setItem(storageKey, JSON.stringify({
          histories: [...histories],
          messages: [...messages],
        }));
      } else {
        localStorage.removeItem(storageKey);
      }
    } catch {
      if (remember.checked) status.textContent = "This browser could not save the conversation.";
    }
  }

  remember.addEventListener("change", () => {
    saveChats();
    if (!remember.checked && pending) {
      const { id, agent, created, developmentArea } = pending;
      setPending({ id, agent, created, developmentArea });
    }
  });
  clear.addEventListener("click", () => {
    setPending(undefined);
    pendingHistory = undefined;
    pendingDraft = undefined;
    histories.clear();
    messages.clear();
    saveChats();
    renderTranscript();
    updateSubmit();
    status.textContent = "Chat history cleared.";
  });

  async function chatContext(agent) {
    if (agent !== "qwen") return undefined;
    const context = {};
    const file = fileInput.files[0];
    if (file) {
      if (!/\.(txt|md|csv|json)$/i.test(file.name) || file.size > 14000) {
        throw new Error("Choose a TXT, MD, CSV or JSON file up to 3,500 characters.");
      }
      const body = await file.text();
      if (body.length > 3500 || body.includes("\0")) {
        throw new Error("The attachment must contain plain text up to 3,500 characters.");
      }
      context.file = file.name.slice(0, 120) + "\n" + body;
    }
    if (includeMarket.checked) {
      const fields = [
        ["Market", find("pairSelect").selectedOptions[0]?.textContent],
        ["Price", find("quote").dataset.state === "current"
          ? find("quote").textContent + " USDT" : "No verified current quote"],
        ["Source/time displayed", find("quoteTime").textContent],
        ["Engine status", find("workerState").textContent],
        ["Engine evidence", find("workerTime").textContent],
        ["24h range", find("spineRange").textContent],
        ["Forecast label", find("spineTargetLabel").textContent],
        ["Forecast target", find("spineTarget").textContent],
      ];
      context.market = fields.map(([name, value]) => name + ": " + (value || "—").trim())
        .join("\n").slice(0, 1200);
    }
    return context;
  }
  let recognition;
  let available = {};
  let busy = false;
  let checking = false;
  let capabilitiesLoaded = false;

  async function request(path, method = "GET", payload, includeStep = false) {
    const timeout = path.startsWith("/jobs/") ? 36000 : method === "POST" ? 22000 : 12000;
    const options = { method, credentials: "same-origin", cache: "no-store", signal: AbortSignal.timeout(timeout) };
    if (payload) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(payload);
    }
    if (includeStep) options.headers = { "X-Stamp-Job-Detail": "1" };
    const response = await fetch("/api/coding-agents" + path, options);
    const result = await response.json();
    if (response.status === 401) throw new Error("Your session expired. Copy your draft, then sign in again.");
    if (!response.ok) {
      const error = new Error(result.error || "Coding service request failed.");
      error.status = response.status;
      error.code = result.code;
      throw error;
    }
    return result;
  }

  function updateSubmit() {
    submit.disabled = busy || Boolean(pending && !dashboardCommand(prompt.value.trim()));
    selector.disabled = busy || Boolean(pending);
    clear.disabled = busy || Boolean(pending);
    check.hidden = !pending || checking;
    stop.hidden = !pending;
    fileInput.disabled = busy;
    includeMarket.disabled = busy;
    contextPanel.hidden = selector.value !== "qwen";
  }

  function renderTranscript() {
    log.replaceChildren();
    for (const entry of messages.get(selector.value) || []) {
      const article = document.createElement("article");
      const label = document.createElement("strong");
      const text = document.createElement("p");
      label.textContent = entry.label;
      text.dir = "auto";
      text.textContent = entry.text;
      article.append(label, text);
      log.append(article);
    }
    log.scrollTop = log.scrollHeight;
  }

  function speakReply(reply) {
    if (document.hidden || !find("codingSpeak").checked || !window.speechSynthesis) return;
    const speech = new SpeechSynthesisUtterance(reply.slice(-1600));
    speech.lang = voiceLanguage.value;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(speech);
  }

  function append(agent, label, text) {
    const entries = messages.get(agent) || [];
    messages.set(agent, [...entries.slice(-31), { label, text }]);
    renderTranscript();
  }

  const commandHelp = [
    "غيّر الزوج إلى ETHUSDT — /market ETHUSDT",
    "غيّر الفريم إلى 15m — /frame 15m",
    "حدّث بيانات السوق — /refresh",
    "اعرض حالة المشروع — /status",
    "/develop project <توجيهك> — engine, api, dashboard, validation, performance, project",
    "شغّل تقييم River وسجّل النتائج في MLflow — /lab",
    "اطلب من كوين تشغيل Aider — /aider <مهمة تعديل الكود>",
    "/agent aider <مهمة تعديل الكود> — OpenCode, Cline, OpenHands, Aider",
    "أنشئ نسخة Fork لمشروع عام — /github fork owner/repo",
    "اعرض فروع GitHub — /github branches",
    "اعرض طلبات الدمج — /github pulls",
    "اعرض آخر تعديلات GitHub — /github commits",
    "اعرض تذاكر GitHub — /github issues",
    "أنشئ تذكرة: <عنوان> — /github issue <عنوان>",
    "أضف ملف <مسار> ثم محتوى الملف في سطر جديد — /github add <مسار>",
    "فعّل الدمج التلقائي لطلب رقم 123 — /github automerge 123",
  ].join("\n");

  function setDashboardSelection(id, value, label) {
    const control = find(id);
    const match = [...control.options].find(option =>
      !option.disabled && option.value.toLowerCase() === value.toLowerCase());
    if (!match) return label + " غير متاح: " + value;
    control.value = match.value;
    control.dispatchEvent(new Event("change", { bubbles: true }));
    return "تم اختيار " + label + " " + match.value + ".";
  }

  function githubCommand(input) {
    const message = input.trim();
    const fork = message.match(/^[/]github\s+fork\s+([a-zA-Z0-9][a-zA-Z0-9-]{0,38}[/][a-zA-Z0-9_.-]{1,100})$/i);
    if (fork) return { action: "fork", repository: fork[1] };
    const read = message.match(/^\/github\s+(repository|branches|pulls|commits|issues)$/i);
    if (read) return { action: read[1].toLowerCase() };
    const alias = new Map([
      ["اعرض فروع github", "branches"],
      ["اعرض طلبات الدمج", "pulls"],
      ["اعرض آخر تعديلات github", "commits"],
      ["اعرض تذاكر github", "issues"],
      ["اعرض حالة مستودع stamp", "repository"],
    ]).get(message.toLowerCase());
    if (alias) return { action: alias };
    const issue = message.match(/^(?:\/github\s+issue\s+|(?:أنشئ|انشئ) تذكرة[：:]\s*)([^\r\n]+)$/i);
    if (issue) return { action: "create_issue", title: issue[1] };
    const add = input.trimStart().match(/^(?:\/github[ \t]+add[ \t]+|(?:أضف|اضف) ملف[ \t]+)(\S+)[ \t]*\r?\n([\s\S]+)$/i);
    if (add) return { action: "add_file", path: add[1], content: add[2] };
    const merge = message.match(/^(?:\/github\s+automerge|(?:فعّل|فعل) الدمج التلقائي لطلب(?: الدمج)? رقم)\s+([0-9٠-٩۰-۹]{1,8})[.!]?$/i);
    if (merge) {
      const digits = merge[1].replace(/[٠-٩۰-۹]/g, digit => String(digit.charCodeAt(0) & 15));
      return { action: "auto_merge", number: Number(digits) };
    }
    return undefined;
  }

  function dashboardCommand(message) {
    if (/^\/(?:help|commands)$/i.test(message)) return () => commandHelp;
    if (/^(?:\/status|اعرض حالة المشروع)[.!؟]?$/i.test(message)) {
      return () => [
        find("quotePair").textContent,
        find("quoteTime").textContent,
        find("workerState").textContent,
        find("workerTime").textContent,
      ].join("\n");
    }
    if (/^(?:\/refresh|(?:حدّث|حدث|تحديث) بيانات السوق)[.!؟]?$/i.test(message)) {
      return () => {
        find("marketRetry").click();
        return "بدأ طلب تحديث السوق والمحرك والصفقات. تعرض اللوحة نتيجة كل مصدر عند وصولها.";
      };
    }
    const market = message.match(/^(?:\/market|غيّر الزوج إلى|غير الزوج إلى)\s+([a-z0-9]{1,22})(?:\s*\/\s*USDT)?[.!؟]?$/i);
    if (market) {
      const pair = market[1].toUpperCase();
      return () => setDashboardSelection("pairSelect", pair.endsWith("USDT") ? pair : pair + "USDT", "الزوج");
    }
    const frame = message.match(/^(?:\/frame|غيّر الفريم إلى|غير الفريم إلى)\s+(\d+[mhdw])[.!؟]?$/i);
    if (frame) return () => setDashboardSelection("frame", frame[1], "الفريم");
    if (/^\/(?:market|frame|status|refresh)\b/i.test(message)) return () => commandHelp;
    return undefined;
  }

  find("codingCommands").addEventListener("click", () => {
    append(selector.value, "STAMP", commandHelp);
    log.focus();
  });
  prompt.addEventListener("input", updateSubmit);

  async function loadCapabilities() {
    status.textContent = "Checking agent executables…";
    try {
      available = (await request("/capabilities")).agents;
      capabilitiesLoaded = true;
      if (!busy) status.textContent = available[selector.value]
        ? "Agent executable detected."
        : "This agent is unavailable on the coding worker.";
    } catch (error) {
      if (!busy) status.textContent = error.message;
    }
    updateSubmit();
  }

  const chatTrigger = find("openCodingAgents");
  const compactChat = matchMedia("(max-width: 1180px)");
  function syncChatState() {
    chatTrigger.setAttribute("aria-expanded", String(
      !compactChat.matches || document.body.classList.contains("stamp-chat-open")
    ));
  }
  function openChat(focusPrompt) {
    document.body.classList.add("stamp-chat-open");
    syncChatState();
    if (focusPrompt) prompt.focus();
    if (pending && !busy) resumePending();
  }
  function closeChat() {
    if (!compactChat.matches || !document.body.classList.contains("stamp-chat-open")) return;
    document.body.classList.remove("stamp-chat-open");
    syncChatState();
    chatTrigger.focus();
  }
  chatTrigger.addEventListener("click", event => {
    event.preventDefault();
    openChat(true);
  });
  for (const link of document.querySelectorAll(".blue-shortcuts a[href='#codingPrompt']")) {
    link.addEventListener("click", event => {
      event.preventDefault();
      openChat(true);
    });
  }
  find("closeCodingAgents").addEventListener("click", closeChat);
  document.addEventListener("keydown", event => { if (event.key === "Escape") closeChat(); });
  compactChat.addEventListener("change", syncChatState);
  if (location.hash === "#codingPrompt") openChat(false);
  syncChatState();
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && pending && !busy) resumePending();
  });
  selector.addEventListener("change", () => {
    renderTranscript();
    updateSubmit();
    if (capabilitiesLoaded) status.textContent = available[selector.value]
      ? "Agent executable detected." : "This agent is unavailable on the coding worker.";
  });

  microphone.disabled = !Recognition;
  if (!Recognition) microphone.title = "Speech recognition is unavailable in this browser. Text chat remains available.";
  find("codingSpeak").disabled = !window.speechSynthesis;
  const viewport = window.visualViewport;
  if (viewport) {
    const dock = find("codingAgents");
    const fitDock = () => {
      const bottom = Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop);
      dock.style.setProperty("--stamp-keyboard-offset", bottom + "px");
      dock.style.setProperty("--stamp-visible-height", viewport.height + "px");
    };
    viewport.addEventListener("resize", fitDock);
    viewport.addEventListener("scroll", fitDock);
    fitDock();
  }
  microphone.addEventListener("click", () => {
    if (busy) return;
    if (recognition) {
      recognition.stop();
      return;
    }
    window.speechSynthesis?.cancel();
    const listener = new Recognition();
    listener.lang = voiceLanguage.value;
    listener.interimResults = false;
    listener.onstart = () => microphone.setAttribute("aria-pressed", "true");
    listener.onend = () => {
      recognition = undefined;
      microphone.setAttribute("aria-pressed", "false");
    };
    listener.onerror = () => { status.textContent = "Voice capture failed. Check microphone access or type your message."; };
    listener.onresult = (event) => {
      if (busy) return;
      const text = event.results[event.resultIndex][0].transcript;
      prompt.value = (prompt.value + " " + text).trim().slice(0, prompt.maxLength);
      prompt.focus();
    };
    try {
      listener.start();
      recognition = listener;
    } catch {
      status.textContent = "Unable to start the microphone.";
    }
  });

  function releasePending(restoreDraft) {
    if (restoreDraft && !prompt.value && pendingDraft) prompt.value = pendingDraft;
    setPending(undefined);
    pendingHistory = undefined;
    pendingDraft = undefined;
    checking = false;
    updateSubmit();
  }

  stop.addEventListener("click", () => {
    releasePending(true);
    status.textContent = "Stopped waiting here. The original task may still be running.";
    prompt.focus();
  });
  check.addEventListener("click", resumePending);

  async function waitForJob({ id, created, agent, developmentArea }) {
    const deadline = created + waitLimit;
    const name = developmentArea ? "Development · " + developmentArea : selector.selectedOptions[0].textContent;
    let failures = 0;
    let phase = "queued";
    let lastDetail = 0;
    const phases = {
      queued: "بانتظار بدء GitHub Actions",
      preparing: "يجهّز بيئة العمل",
      loading_model: "يحمّل نموذج Qwen",
      opening_request: "يفتح الطلب المشفّر",
      interpreting: "يفسّر توجيهك ويجهّز الرد",
      preparing_agent: "يجهّز وكيل البرمجة",
      editing: "ينفّذ التعديل في نسخة العمل",
      returning: "يجهّز النتيجة لإرسالها",
      working: "يعالج الطلب",
    };
    while (pending?.id === id && Date.now() < deadline) {
      try {
        const includeStep = /^\d+$/.test(id) && Date.now() - lastDetail >= 20000;
        if (includeStep) lastDetail = Date.now();
        const job = await request("/jobs/" + id, "GET", undefined, includeStep);
        if (pending?.id !== id) return;
        failures = 0;
        if (job.state !== "running") return job;
        const elapsed = Math.floor((Date.now() - created) / 1000);
        if (phases[job.phase] && (job.phase !== "working" || phase === "queued")) phase = job.phase;
        status.textContent = name + " · " + phases[phase] + " · " + elapsed + " ث";
      } catch (error) {
        if (pending?.id !== id) return;
        if (error.status === 404) {
          if (error.code !== "github_run_not_visible" || Date.now() - created >= 60000) {
            return { state: "failed", reply: error.message };
          }
          status.textContent = name + " · أُرسل الطلب، بانتظار ظهوره في GitHub Actions.";
        } else if (++failures >= 3) {
          throw error;
        }
      }
      await new Promise((resolve) => setTimeout(resolve, 6000));
    }
    if (pending?.id === id) {
      return { state: "failed", reply: agent === "qwen" && !developmentArea
        ? "The reply did not arrive within 30 minutes."
        : "The reply did not arrive within 30 minutes. Check the job checkout for partial changes." };
    }
  }

  async function resumePending() {
    if (!pending || busy || checking) return;
    const { id, agent, developmentArea } = pending;
    selector.value = agent;
    renderTranscript();
    const name = developmentArea ? "Development · " + developmentArea : selector.selectedOptions[0].textContent;
    checking = true;
    updateSubmit();
    status.textContent = "Checking " + name + " for a reply…";
    try {
      const result = await waitForJob(pending);
      if (!result || pending?.id !== id) return;
      const { state, reply } = result;
      append(agent, name, reply);
      if (state === "completed" && pendingHistory && !developmentArea) {
        histories.set(agent, [...pendingHistory, { role: "assistant", text: reply.slice(-6000) }].slice(-8));
      }
      saveChats();
      releasePending(state !== "completed");
      status.textContent = state === "completed" ? "Reply received." : "Task ended without a reply. You can send again.";
      if (state === "completed") speakReply(reply);
    } catch (error) {
      if (pending?.id === id) status.textContent = error.message + " Check the reply again or stop waiting.";
    } finally {
      if (pending?.id === id) {
        checking = false;
        updateSubmit();
      }
    }
  }

  renderTranscript();
  updateSubmit();
  if (pending) resumePending();
  else loadCapabilities();

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    let message = prompt.value.trim();
    if (busy || !message) return;
    const command = dashboardCommand(message);
    if (command) {
      append(selector.value, "You", message);
      append(selector.value, "STAMP", command());
      prompt.value = "";
      saveChats();
      if (!pending) status.textContent = "Project command processed.";
      updateSubmit();
      return;
    }
    if (pending) return;
    const githubPayload = githubCommand(prompt.value);
    if (githubPayload) {
      busy = true;
      updateSubmit();
      status.textContent = "جارٍ التواصل مع GitHub…";
      try {
        const { reply } = await request("/github", "POST", githubPayload);
        append(selector.value, "You", message);
        append(selector.value, "GitHub", reply);
        prompt.value = "";
        saveChats();
        status.textContent = "اكتمل طلب GitHub.";
      } catch (error) {
        status.textContent = error.message;
      } finally {
        busy = false;
        updateSubmit();
      }
      return;
    }
    if (/^\/github\b/i.test(message)) {
      append(selector.value, "STAMP", commandHelp);
      return;
    }
    const draft = message;
    const development = message.match(/^\/develop\s+(engine|api|dashboard|validation|performance|project)\s+([\s\S]+)$/i);
    const developmentArea = development?.[1].toLowerCase();
    if (developmentArea) {
      selector.value = "qwen";
      message = development[2].trim();
      renderTranscript();
    } else if (/^\/develop\b/i.test(message)) {
      append(selector.value, "STAMP", commandHelp);
      return;
    }
    const explicitAgent = message.match(/^\/agent\s+(opencode|cline|openhands|aider)\s+([\s\S]+)$/i);
    if (explicitAgent && !developmentArea) {
      selector.value = explicitAgent[1].toLowerCase();
      message = explicitAgent[2].trim();
      renderTranscript();
    } else if (!developmentArea && /^\/agent\b/i.test(message)) {
      append(selector.value, "STAMP", commandHelp);
      return;
    }
    if (/^\/(?:lab|river|mlflow)$/i.test(message) || /^\/aider\s+\S/i.test(message)) {
      selector.value = "qwen";
      renderTranscript();
    }
    const agent = selector.value;
    busy = true;
    updateSubmit();
    recognition?.abort();
    prompt.readOnly = true;
    const history = developmentArea
      ? [{ role: "user", text: message }]
      : [...(histories.get(agent) || []), { role: "user", text: message }];
    const name = selector.selectedOptions[0].textContent;
    status.textContent = developmentArea ? "Sending development task for " + developmentArea + "…" : "Sending to " + name + "…";
    try {
      const context = developmentArea ? undefined : await chatContext(agent);
      const { id, state, reply } = await request("/jobs", "POST", { agent, history, context, development_area: developmentArea });
      prompt.value = "";
      if (agent === "qwen" && !developmentArea) fileInput.value = "";
      if (state === "completed" && typeof reply === "string") {
        append(agent, "You", draft);
        append(agent, name, reply);
        histories.set(agent, [...history, { role: "assistant", text: reply.slice(-6000) }].slice(-8));
        saveChats();
        status.textContent = "Reply received.";
        speakReply(reply);
        return;
      }
      setPending({
        id, agent, created: Date.now(), developmentArea,
        ...(remember.checked ? { history, draft } : {}),
      });
      pendingHistory = history;
      pendingDraft = draft;
      append(agent, "You", draft);
      saveChats();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      prompt.readOnly = false;
      busy = false;
      updateSubmit();
    }
    if (pending) resumePending();
  });
})();
