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
  const waitLimit = 30 * 60 * 1000;

  try {
    const job = JSON.parse(localStorage.getItem(pendingKey));
    if (job && Number.isFinite(job.created) && /^(?:[1-9][0-9]{0,19}|[a-f0-9]{32})$/.test(job.id)
        && [...selector.options].some(option => option.value === job.agent)
        && Date.now() - job.created < 86400000) {
      pending = job;
      pendingHistory = job.history;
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
    if (!remember.checked && pending?.history) {
      const { id, agent, created } = pending;
      setPending({ id, agent, created });
    }
  });
  clear.addEventListener("click", () => {
    setPending(undefined);
    pendingHistory = undefined;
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

  async function request(path, method = "GET", payload) {
    const timeout = path.startsWith("/jobs/") ? 36000 : 12000;
    const options = { method, credentials: "same-origin", cache: "no-store", signal: AbortSignal.timeout(timeout) };
    if (payload) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(payload);
    }
    const response = await fetch("/api/coding-agents" + path, options);
    const result = await response.json();
    if (response.status === 401) throw new Error("Your session expired. Copy your draft, then sign in again.");
    if (!response.ok) {
      const error = new Error(result.error || "Coding service request failed.");
      error.status = response.status;
      throw error;
    }
    return result;
  }

  function updateSubmit() {
    submit.disabled = busy || Boolean(pending);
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

  function append(agent, label, text) {
    const entries = messages.get(agent) || [];
    messages.set(agent, [...entries.slice(-31), { label, text }]);
    renderTranscript();
  }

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

  find("openCodingAgents").addEventListener("click", event => {
    event.preventDefault();
    prompt.focus();
    if (pending && !busy) resumePending();
  });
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
    if (restoreDraft && !prompt.value && pendingHistory?.length) {
      prompt.value = pendingHistory.at(-1).text;
    }
    setPending(undefined);
    pendingHistory = undefined;
    checking = false;
    updateSubmit();
  }

  stop.addEventListener("click", () => {
    releasePending(true);
    status.textContent = "Stopped waiting here. The original task may still be running.";
    prompt.focus();
  });
  check.addEventListener("click", resumePending);

  async function waitForJob({ id, created, agent }) {
    const deadline = created + waitLimit;
    const name = selector.selectedOptions[0].textContent;
    let failures = 0;
    while (pending?.id === id && Date.now() < deadline) {
      try {
        const job = await request("/jobs/" + id);
        if (pending?.id !== id) return;
        failures = 0;
        if (job.state !== "running") return job;
        const elapsed = Math.floor((Date.now() - created) / 1000);
        const phase = job.phase === "queued" ? "waiting for a runner" : "working";
        status.textContent = name + " is " + phase + " (" + elapsed + " s).";
      } catch (error) {
        if (pending?.id !== id) return;
        if (error.status === 404) return { state: "failed", reply: error.message };
        if (++failures >= 3) throw error;
      }
      await new Promise((resolve) => setTimeout(resolve, 6000));
    }
    if (pending?.id === id) {
      return { state: "failed", reply: agent === "qwen"
        ? "The reply did not arrive within 30 minutes."
        : "The reply did not arrive within 30 minutes. Check the job checkout for partial changes." };
    }
  }

  async function resumePending() {
    if (!pending || busy || checking) return;
    const { id, agent } = pending;
    selector.value = agent;
    renderTranscript();
    const name = selector.selectedOptions[0].textContent;
    checking = true;
    updateSubmit();
    status.textContent = "Checking " + name + " for a reply…";
    try {
      const result = await waitForJob(pending);
      if (!result || pending?.id !== id) return;
      const { state, reply } = result;
      append(agent, name, reply);
      if (state === "completed" && pendingHistory) {
        histories.set(agent, [...pendingHistory, { role: "assistant", text: reply.slice(-6000) }].slice(-8));
      }
      saveChats();
      releasePending(state !== "completed");
      status.textContent = state === "completed" ? "Reply received." : "Task ended without a reply. You can send again.";
      if (state === "completed" && !document.hidden && find("codingSpeak").checked && window.speechSynthesis) {
        const speech = new SpeechSynthesisUtterance(reply.slice(-1600));
        speech.lang = voiceLanguage.value;
        window.speechSynthesis.cancel();
        window.speechSynthesis.speak(speech);
      }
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
    const agent = selector.value;
    const message = prompt.value.trim();
    if (busy || pending || !message) return;
    busy = true;
    updateSubmit();
    recognition?.abort();
    prompt.readOnly = true;
    const history = [...(histories.get(agent) || []), { role: "user", text: message }];
    const name = selector.selectedOptions[0].textContent;
    status.textContent = "Sending to " + name + "…";
    try {
      const context = await chatContext(agent);
      const { id } = await request("/jobs", "POST", { agent, history, context });
      prompt.value = "";
      if (agent === "qwen") fileInput.value = "";
      setPending({ id, agent, created: Date.now(), ...(remember.checked ? { history } : {}) });
      pendingHistory = history;
      append(agent, "You", message);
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
