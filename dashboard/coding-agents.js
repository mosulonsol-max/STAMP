"use strict";
(() => {
  const find = (id) => document.getElementById(id);
  const dialog = find("codingAgents");
  const form = find("codingPromptForm");
  const selector = find("codingAgent");
  const status = find("codingStatus");
  const log = find("codingTranscript");
  const prompt = find("codingPrompt");
  const microphone = find("codingMic");
  const submit = find("codingSubmit");
  const voiceLanguage = find("codingVoiceLanguage");
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const remember = find("codingRemember");
  const clear = find("codingClear");
  const fileInput = find("codingFile");
  const includeMarket = find("codingMarket");
  const contextPanel = find("codingContext");
  const storageKey = "stamp.coding-chat.v1";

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

  remember.addEventListener("change", saveChats);
  clear.addEventListener("click", () => {
    histories.clear();
    messages.clear();
    saveChats();
    renderTranscript();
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
        ["Price", find("quote").textContent + " USDT"],
        ["Source/time displayed", find("quoteTime").textContent],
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
  let capabilitiesLoaded = false;

  async function request(path, method = "GET", payload) {
    const options = { method, credentials: "same-origin", signal: AbortSignal.timeout(12000) };
    if (payload) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(payload);
    }
    const response = await fetch("/api/coding-agents" + path, options);
    const result = await response.json();
    if (response.status === 401) throw new Error("Your session expired. Copy your draft, then sign in again.");
    if (!response.ok) throw new Error(result.error || "Coding service request failed.");
    return result;
  }

  function updateSubmit() {
    submit.disabled = busy;
    selector.disabled = busy;
    clear.disabled = busy;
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

  find("openCodingAgents").addEventListener("click", () => {
    renderTranscript();
    dialog.showModal();
    if (!busy) loadCapabilities();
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
  dialog.addEventListener("close", () => {
    recognition?.abort();
    window.speechSynthesis?.cancel();
  });

  async function waitForJob(id) {
    const deadline = Date.now() + 1800000;
    let failures = 0;
    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 6000));
      try {
        const job = await request("/jobs/" + id);
        failures = 0;
        if (job.state !== "running") return job;
      } catch (error) {
        if (++failures >= 3) throw error;
      }
    }
    throw new Error("Stopped waiting for the worker. Check the checkout for partial changes.");
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const agent = selector.value;
    const message = prompt.value.trim();
    if (busy || !message) return;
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
      append(agent, "You", message);
      saveChats();
      status.textContent = name + " is working on GitHub Actions…";
      const { state, reply } = await waitForJob(id);
      append(agent, name, reply);
      status.textContent = state === "completed" ? "Agent finished." : "Agent reported a failure.";
      if (state === "completed") {
        histories.set(agent, [...history, { role: "assistant", text: reply.slice(-6000) }].slice(-8));
        if (dialog.open && find("codingSpeak").checked && window.speechSynthesis) {
          const speech = new SpeechSynthesisUtterance(reply.slice(-1600));
          speech.lang = voiceLanguage.value;
          window.speechSynthesis.cancel();
          window.speechSynthesis.speak(speech);
        }
      }
      saveChats();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      prompt.readOnly = false;
      busy = false;
      updateSubmit();
    }
  });
})();
