(() => {
  "use strict";

  const Audio16k = window.SaakhAudio;
  const LANGUAGE_KEY = "saakh_language";
  const TOKEN_KEY = "saakh_browser_token";
  const SLUG_KEY = "saakh_founder_slug";
  const DEMO_CACHE_KEY = "saakh_pushback_demo_cache";
  const PUSHBACK_DEMO_REQUESTED = new URLSearchParams(window.location.search).get("demo") === "pushback";
  const LANGUAGE_CODES = ["ta-IN", "te-IN", "en-IN"];
  const MIN_RING_MS = 1800;
  const FRAME = { width: 399, height: 836, narrow: 520 };
  const $ = (id) => document.getElementById(id);

  // Original icon art: a gradient tile and a simple white glyph per dummy app.
  const APPS = [
    ["camera", "#8e96a3", "#4c525c", '<rect x="9" y="17" width="38" height="26" rx="6"/><path d="M20 17l3-5h10l3 5"/><circle cx="28" cy="30" r="8"/>'],
    ["photos", "#ff9a62", "#e0457b", '<rect x="10" y="12" width="36" height="32" rx="6"/><circle cx="21" cy="23" r="4"/><path d="M12 40l12-12 8 8 5-5 9 9"/>'],
    ["maps", "#63d28a", "#1b8f8a", '<path d="M10 15l12-4 12 5 12-4v29l-12 4-12-5-12 4zM22 11v29M34 16v29"/>'],
    ["clock", "#3a3f4b", "#12141a", '<circle cx="28" cy="28" r="18"/><path d="M28 17v11l8 5"/>'],
    ["calendar", "#ff7a70", "#d93a4a", '<rect x="11" y="13" width="34" height="32" rx="6"/><path d="M11 23h34M20 9v8M36 9v8M19 31h4M27 31h4M35 31h2M19 38h4M27 38h4"/>'],
    ["weather", "#6cc6ff", "#2f6fe0", '<circle cx="22" cy="22" r="8"/><path d="M22 8v3M8 22h3M12 12l2 2M32 12l-2 2"/><path d="M24 44h17a7 7 0 000-14 10 10 0 00-19-1 8 8 0 002 15z"/>'],
    ["notes", "#ffd76a", "#eda312", '<rect x="12" y="10" width="32" height="36" rx="6"/><path d="M19 21h18M19 28h18M19 35h11"/>'],
    ["music", "#b48bff", "#6a3fd0", '<path d="M22 38V15l20-4v23"/><circle cx="17" cy="39" r="5"/><circle cx="37" cy="35" r="5"/>'],
    ["calculator", "#5b6474", "#262b36", '<rect x="14" y="9" width="28" height="38" rx="6"/><path d="M20 17h16M21 27h2M27 27h2M33 27h2M21 34h2M27 34h2M33 34h2M21 40h2M27 40h8"/>'],
    ["settings", "#b9c0cb", "#6d7584", '<circle cx="28" cy="28" r="7"/><circle cx="28" cy="28" r="16" stroke-dasharray="6 4.6" stroke-width="5"/>'],
  ];
  const DOCK = [
    ["phone", "#5fe07a", "#17a344", '<path d="M19 11l6 11-4 4c3 6 6 9 12 12l4-4 10 6c-1 5-5 7-9 6C24 43 13 32 11 19c0-4 3-7 8-8z"/>'],
    ["messages", "#62d9f5", "#1677e6", '<path d="M28 12c-11 0-19 7-19 15 0 5 3 9 7 11l-2 8 9-5c2 .4 3 .6 5 .6 11 0 19-6.600 19-14.600S39 12 28 12z"/>'],
  ];

  const audioQueue = new Audio16k.AudioQueue();
  let dictionary = {};
  let strings = {};
  let language = null;
  let sessionId = null;
  let call = null;
  let callGeneration = 0;
  let lastReplyAudio = "";
  let pushbackDemo = null;
  let demoReason = "manual";
  let toastTimer = null;
  let dialled = "";

  function say(key, variables = {}) {
    let value = strings[key] || "";
    for (const [name, replacement] of Object.entries(variables)) {
      value = value.replaceAll(`{${name}}`, String(replacement));
    }
    return value;
  }

  const token = () => localStorage.getItem(TOKEN_KEY);

  function element(tag, className = "", text = "") {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }

  /* ---------- screens ---------- */

  function showScreen(name) {
    const phone = $("phone");
    phone.dataset.screen = name;
    for (const screen of phone.querySelectorAll(".screen")) {
      const active = screen.dataset.name === name;
      screen.classList.toggle("is-active", active);
      screen.inert = !active;
    }
    $("home-indicator").hidden = name === "call" || name === "home";
    if (name !== "consent") window.speechSynthesis?.cancel();
    const heading = phone.querySelector(`.screen[data-name="${name}"] h1`);
    if (heading) {
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
    }
    if (name === "privacy") void refreshCard();
  }

  function selectTab(name) {
    for (const tab of document.querySelectorAll("[data-tab]")) {
      const active = tab.dataset.tab === name;
      tab.setAttribute("aria-selected", String(active));
      $(`panel-${tab.dataset.tab}`).hidden = !active;
    }
    $("phone-title").dataset.current = name;
    $("phone-title").textContent = say(`tab_${name}`);
  }

  function toast(message) {
    const node = $("toast");
    node.textContent = message;
    node.classList.add("is-visible");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => node.classList.remove("is-visible"), 1600);
  }

  function confirmSheet(message) {
    const sheet = $("confirm-sheet");
    $("confirm-text").textContent = message;
    sheet.hidden = false;
    $("confirm-cancel").focus({ preventScroll: true });
    return new Promise((resolve) => {
      const finish = (answer) => {
        sheet.hidden = true;
        $("confirm-ok").onclick = null;
        $("confirm-cancel").onclick = null;
        resolve(answer);
      };
      $("confirm-ok").onclick = () => finish(true);
      $("confirm-cancel").onclick = () => finish(false);
    });
  }

  function appButton([id, from, to, glyph]) {
    const button = element("button", "app-icon");
    button.type = "button";
    button.dataset.app = id;
    const art = element("span", "app-art");
    art.style.background = `linear-gradient(160deg, ${from}, ${to})`;
    art.setAttribute("aria-hidden", "true");
    art.innerHTML = `<svg viewBox="0 0 56 56">${glyph}</svg>`;
    button.append(art, element("span", "app-name"));
    button.addEventListener("click", () => {
      if (id === "phone" || id === "messages") showScreen(id);
      else toast(say("demo_app_toast"));
    });
    return button;
  }

  function buildPhone() {
    for (const app of APPS) {
      const item = element("li");
      item.append(appButton(app));
      $("app-grid").append(item);
    }
    for (const app of DOCK) $("dock").append(appButton(app));
    for (const digit of ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"]) {
      const key = element("button", "key", digit);
      key.type = "button";
      key.addEventListener("click", () => {
        dialled = (dialled + digit).slice(0, 15);
        $("dial-number").textContent = dialled;
      });
      $("keypad").append(key);
    }
  }

  /* ---------- language ---------- */

  function applyLanguage(code) {
    language = code;
    strings = dictionary[code];
    document.documentElement.lang = code;
    document.documentElement.dataset.language = code;
    document.title = say("app_title");
    for (const node of document.querySelectorAll("[data-i18n]")) node.textContent = say(node.dataset.i18n);
    for (const node of document.querySelectorAll("[data-i18n-aria]")) node.setAttribute("aria-label", say(node.dataset.i18nAria));
    for (const node of document.querySelectorAll("[data-i18n-alt]")) node.alt = say(node.dataset.i18nAlt);
    for (const button of document.querySelectorAll("#language-picker button")) {
      button.textContent = dictionary[button.dataset.language].language_name;
      button.setAttribute("aria-pressed", String(button.dataset.language === code));
    }
    for (const button of document.querySelectorAll("[data-app]")) {
      button.querySelector(".app-name").textContent = say(`app_${button.dataset.app}`);
    }
    selectTab($("phone-title").dataset.current || "contacts");
    // Messages from the server or an earlier action are in the previous language.
    for (const id of ["contact-status", "consent-status", "pin-status", "delete-status", "card-status"]) {
      $(id).textContent = "";
    }
    renderCallControls();
    if ($("phone").dataset.screen === "demo") void showOfflineDemo(demoReason);
    if ($("phone").dataset.screen === "privacy") void refreshCard();
  }

  async function changeLanguage(code) {
    if (!LANGUAGE_CODES.includes(code) || code === language) return;
    localStorage.setItem(LANGUAGE_KEY, code);
    window.speechSynthesis?.cancel();
    if (call) endCall();
    sessionId = null;
    clearConversation();
    applyLanguage(code);
    await syncProfileLanguage();
  }

  async function syncProfileLanguage() {
    if (!token()) return;
    try {
      const profile = await requestJson("/api/consent", {
        channel: "browser", browser_token: token(), consent: true, language,
      });
      rememberProfile(profile);
    } catch (_) {
      // The conversation request also carries the language, so this can be retried later.
    }
  }

  /* ---------- API ---------- */

  function localError(body, fallbackKey = "generic_error") {
    return body && typeof body.text === "string" && body.text.trim() ? body.text : say(fallbackKey);
  }

  async function requestJson(path, body) {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Saakh-Language": language },
      body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(localError(data));
    return data;
  }

  async function postConversation(payload, audioBlob = null, signal = undefined) {
    let response;
    const headers = { "X-Saakh-Language": language };
    if (audioBlob) {
      const form = new FormData();
      form.append("audio", audioBlob, "saakh-note.wav");
      form.append("browser_token", token() || "");
      form.append("language", language);
      form.append("mode", language === "en-IN" ? "transcribe" : "codemix");
      if (sessionId) form.append("session_id", sessionId);
      response = await fetch("/api/converse", { method: "POST", headers, body: form, signal });
    } else {
      response = await fetch("/api/converse", {
        method: "POST",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({ ...payload, browser_token: token() || "", language, session_id: sessionId }),
        signal,
      });
    }
    const data = await response.json().catch(() => ({}));
    if (response.status === 428 || data.needs_consent) {
      const error = new Error(localError(data, "needs_consent"));
      error.needsConsent = true;
      throw error;
    }
    if (!response.ok || data.ok === false) throw new Error(localError(data));
    return data;
  }

  function friendlyError(error, fallbackKey = "generic_error") {
    if (["NotAllowedError", "PermissionDeniedError", "SecurityError", "NotFoundError"].includes(error?.name)) {
      return say("mic_permission");
    }
    if (error instanceof TypeError || error?.name === "NetworkError") return say(fallbackKey);
    return error?.message || say(fallbackKey);
  }

  /* ---------- consent ---------- */

  function rememberProfile(profile) {
    if (profile.browser_token) localStorage.setItem(TOKEN_KEY, profile.browser_token);
    if (profile.slug) localStorage.setItem(SLUG_KEY, profile.slug);
  }

  function showConsent(message = "") {
    showScreen("consent");
    $("consent-status").textContent = message;
  }

  async function agreeToConsent() {
    $("agree-consent").disabled = true;
    try {
      const profile = await requestJson("/api/consent", {
        channel: "browser", browser_token: token(), consent: true, language,
      });
      if (!profile.accepted || !profile.browser_token) throw new Error(say("generic_error"));
      rememberProfile(profile);
      if ($("phone").dataset.screen === "consent") void startCall();
    } catch (error) {
      if (PUSHBACK_DEMO_REQUESTED) await showOfflineDemo("fallback");
      else $("consent-status").textContent = friendlyError(error);
    } finally {
      $("agree-consent").disabled = false;
    }
  }

  async function declineConsent() {
    try {
      const result = await requestJson("/api/consent", {
        channel: "browser", browser_token: token(), consent: false, language,
      });
      $("consent-status").textContent = localError(result, "consent_declined");
    } catch (error) {
      $("consent-status").textContent = friendlyError(error);
    }
  }

  function speakConsent() {
    if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) {
      $("consent-status").textContent = say("consent");
      return;
    }
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(say("consent"));
    utterance.lang = language;
    const voice = window.speechSynthesis.getVoices().find((item) => item.lang.toLowerCase().startsWith(language.slice(0, 2)));
    if (voice) utterance.voice = voice;
    window.speechSynthesis.speak(utterance);
  }

  /* ---------- call ---------- */

  const isCurrent = (active) => Boolean(active) && call === active;

  function callStatusKey() {
    if (!call) return "";
    if (call.held) return "call_on_hold";
    if (call.muted) return "call_muted";
    if (!call.connected) return "";
    return { listening: "call_listening", thinking: "call_thinking", speaking: "call_speaking" }[call.activity] || "call_connected";
  }

  function renderTimer() {
    if (!call) { $("call-timer").textContent = ""; return; }
    if (!call.connected) { $("call-timer").textContent = say("calling"); return; }
    const elapsed = Math.max(0, Math.floor((Date.now() - call.startedAt) / 1000));
    const minutes = String(Math.floor(elapsed / 60)).padStart(2, "0");
    $("call-timer").textContent = `${minutes}:${String(elapsed % 60).padStart(2, "0")}`;
  }

  function renderCallControls() {
    const muted = Boolean(call?.muted);
    const held = Boolean(call?.held);
    for (const [id, pressed, key] of [
      ["call-mute", muted, muted ? "call_unmute" : "call_mute"],
      ["call-hold", held, held ? "call_resume" : "call_hold"],
    ]) {
      $(id).setAttribute("aria-pressed", String(pressed));
      $(id).querySelector(".control-label").textContent = say(key);
    }
    const recording = Boolean(call?.recorder);
    $("talk-button").textContent = say(recording ? "push_send_stop" : "push_send_button");
    $("talk-button").setAttribute("aria-pressed", String(recording));
    $("talk-button").disabled = !call?.connected || muted || held;
    const key = callStatusKey();
    $("call-state").textContent = key ? say(key) : "";
    renderTimer();
  }

  function setActivity(activity) {
    if (!call) return;
    call.activity = activity;
    renderCallControls();
  }

  function showCountdown(seconds) {
    $("countdown").textContent = seconds === null || seconds > 10 ? "" : say("countdown", { seconds });
  }

  function clearConversation() {
    $("conversation-log").replaceChildren();
    $("conversation-chips").replaceChildren();
    for (const id of ["facts-card", "draft-card", "verifier-badge", "undo-button", "replay-audio"]) $(id).hidden = true;
    lastReplyAudio = "";
  }

  function canListen(active) {
    return isCurrent(active) && active.connected && !active.muted && !active.held
      && !active.processing && !active.recorder && !audioQueue.busy && !active.playbackBlocked;
  }

  function stopListening() {
    call?.vad?.cancel();
    if (call) call.vad = null;
  }

  function scheduleListening(active, delay = 300) {
    window.setTimeout(() => {
      if (!canListen(active) || active.vad?.active) return;
      setActivity("idle");
      try {
        active.vad = Audio16k.startVADCapture(active.stream, {
          canListen: () => canListen(active),
          onSpeech: () => { setActivity("listening"); },
          onCountdown: showCountdown,
          onUtterance: (blob) => { void sendAudio(active, blob); },
        });
        setActivity("listening");
      } catch (error) {
        addError(friendlyError(error, "mic_permission"));
      }
    }, delay);
  }

  function applyTracks() {
    const enabled = !call.muted && !call.held;
    for (const track of call.stream?.getAudioTracks() || []) track.enabled = enabled;
  }

  function toggleSilence(field) {
    if (!call) return;
    call[field] = !call[field];
    applyTracks();
    if (call.muted || call.held) {
      stopListening();
      call.recorder?.cancel();
    } else {
      scheduleListening(call, 150);
    }
    renderCallControls();
  }

  async function startCall() {
    if (call) return;
    $("contact-status").textContent = "";
    if (!token()) { showConsent(); return; }
    callGeneration += 1;
    const active = {
      generation: callGeneration, connected: false, activity: "idle", startedAt: 0, timer: null,
      muted: false, held: false, processing: false, playbackBlocked: false,
      stream: null, vad: null, recorder: null, controller: new AbortController(),
    };
    call = active;
    showScreen("call");
    renderCallControls();
    Audio16k.tones.ring();
    const ringingSince = Date.now();
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error(say("mic_permission"));
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      if (!isCurrent(active)) { stream.getTracks().forEach((track) => track.stop()); return; }
      active.stream = stream;
      applyTracks();
    } catch (error) {
      if (!isCurrent(active)) return;
      endCall();
      $("contact-status").textContent = friendlyError(error, "mic_permission");
      return;
    }

    let greeting = null;
    let failure = null;
    if (!sessionId) {
      clearConversation();
      try { greeting = await postConversation({ text: "" }, null, active.controller.signal); }
      catch (error) { failure = error; }
    }
    await new Promise((resolve) => window.setTimeout(resolve, Math.max(0, MIN_RING_MS - (Date.now() - ringingSince))));
    if (!isCurrent(active)) return;
    if (failure && (failure.needsConsent || PUSHBACK_DEMO_REQUESTED)) { await handleFailure(failure); return; }

    active.connected = true;
    active.startedAt = Date.now();
    active.timer = window.setInterval(renderTimer, 500);
    Audio16k.tones.connected();
    renderCallControls();
    if (failure) addError(friendlyError(failure));
    if (greeting) await handleConversation(active, greeting);
    scheduleListening(active, 300);
    void refreshCard();
  }

  function endCall() {
    if (!call) return;
    const active = call;
    call = null;
    active.controller.abort();
    active.vad?.cancel();
    active.recorder?.cancel();
    audioQueue.cancel();
    active.stream?.getTracks().forEach((track) => track.stop());
    window.clearInterval(active.timer);
    showCountdown(null);
    Audio16k.tones.ended();
    renderCallControls();
    showScreen("contact");
  }

  async function handleFailure(error) {
    if (error.name === "AbortError") return;
    if (error.needsConsent) {
      endCall();
      showConsent(error.message);
      return;
    }
    if (PUSHBACK_DEMO_REQUESTED) {
      endCall();
      await showOfflineDemo("fallback");
      return;
    }
    setActivity("idle");
    addError(friendlyError(error));
  }

  // Runs one request to the conversation endpoint for the current call.
  async function runTurn(active, payload, audioBlob = null) {
    if (!isCurrent(active) || active.processing) return;
    stopListening();
    active.processing = true;
    setActivity("thinking");
    try {
      const data = await postConversation(payload, audioBlob, active.controller.signal);
      if (isCurrent(active)) await handleConversation(active, data);
    } catch (error) {
      if (isCurrent(active)) await handleFailure(error);
    } finally {
      active.processing = false;
      if (isCurrent(active)) scheduleListening(active, 300);
    }
  }

  async function sendAudio(active, blob) {
    if (!isCurrent(active)) return;
    if (!await Audio16k.hasSpeech(blob)) {
      setActivity("idle");
      scheduleListening(active, 120);
      return;
    }
    await runTurn(active, {}, blob);
  }

  function sendText(text) {
    const active = call;
    if (!active?.connected || !text || active.processing || active.recorder) return;
    audioQueue.cancel();
    active.playbackBlocked = false;
    addBubble("you", text);
    void runTurn(active, { text });
  }

  async function toggleTalk() {
    const active = call;
    if (!active?.connected) return;
    if (active.recorder) { active.recorder.stop(); return; }
    if (active.processing && !audioQueue.busy) return;
    audioQueue.cancel();
    active.playbackBlocked = false;
    stopListening();
    $("replay-audio").hidden = true;
    let blob = null;
    try {
      active.recorder = Audio16k.startRecorder(active.stream, { onCountdown: showCountdown });
      setActivity("listening");
      blob = await active.recorder.done;
    } catch (error) {
      addError(friendlyError(error, "mic_permission"));
    }
    active.recorder = null;
    if (!isCurrent(active)) return;
    setActivity("idle");
    if (blob && !await Audio16k.hasSpeech(blob)) addError(say("empty_audio"));
    else if (blob) { await runTurn(active, {}, blob); return; }
    scheduleListening(active, 300);
  }

  async function playReply(active, chunks, fallbackAudio = "") {
    if (!isCurrent(active) || !chunks.some((item) => typeof item === "string" && item.length)) {
      if (isCurrent(active)) setActivity("idle");
      return;
    }
    stopListening();
    const result = await audioQueue.enqueue(chunks, { fallbackAudio, onStart: () => setActivity("speaking") });
    if (!isCurrent(active)) return;
    // A reply cut off on purpose (tap to talk) is not a playback failure.
    if (!result.ok && result.errors) {
      active.playbackBlocked = true;
      $("replay-audio").hidden = false;
    } else {
      active.playbackBlocked = false;
      $("replay-audio").hidden = true;
    }
    if (audioQueue.busy) return;
    if (!active.recorder && !active.processing) {
      setActivity("idle");
      scheduleListening(active, 300);
    }
  }

  /* ---------- conversation on screen ---------- */

  function addBubble(role, text) {
    if (!text) return;
    const bubble = element("p", `bubble bubble-${role}`, text);
    bubble.setAttribute("aria-label", `${say(role === "you" ? "speaker_you" : "speaker_saakh")}: ${text}`);
    $("conversation-log").append(bubble);
    scrollCaptions();
  }

  function addError(text) {
    $("conversation-log").append(element("p", "bubble bubble-error", text));
    scrollCaptions();
  }

  function scrollCaptions() {
    const box = $("call-captions");
    box.scrollTop = box.scrollHeight;
  }

  function numberText(value) {
    if (value === null || value === undefined) return "";
    const number = Number(value);
    return Number.isFinite(number) ? new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(number) : String(value);
  }

  function renderFacts(facts) {
    const list = $("fact-list");
    list.replaceChildren();
    const fields = [["item", "label_item"], ["person", "label_person"], ["quantity", "label_quantity"],
      ["unit", "label_unit"], ["unit_price", "label_unit_price"], ["amount", "label_amount"]];
    for (const kind of ["sold", "spent", "owed_to_me", "dues_paid"]) {
      for (const entry of facts?.[kind] || []) {
        const details = fields
          .filter(([key]) => entry[key] !== null && entry[key] !== undefined && entry[key] !== "")
          .map(([key, label]) => `${say(label)}: ${key === "unit_price" || key === "amount" ? "₹" : ""}${numberText(entry[key])}`);
        const item = element("li");
        item.append(element("strong", "", say(`fact_${kind}`)), element("span", "", details.join(" · ")));
        list.append(item);
      }
    }
    if (!list.childElementCount) list.append(element("li", "", say("no_facts")));
  }

  function renderChips(chips) {
    const container = $("conversation-chips");
    container.replaceChildren();
    for (const chip of chips || []) {
      const button = element("button", "chip", chip.text);
      button.type = "button";
      button.dataset.chipId = chip.id;
      button.addEventListener("click", () => sendText(chip.text));
      container.append(button);
    }
  }

  function renderVerifier(data) {
    if (!data.verifier_status) return;
    const badge = $("verifier-badge");
    const verified = data.verifier_status === "verified";
    let text = say(data.turn_debug?.path === "tool_summary" ? "verifier_tool_summary"
      : verified ? "verifier_verified" : "verifier_fallback");
    if (language !== "en-IN" && data.rewrite_status && data.turn_debug?.provider !== "gemini") {
      text += ` · ${say(data.rewrite_status === "verified" ? "rewrite_verified"
        : data.rewrite_status === "direct_native" ? "rewrite_native" : "rewrite_fallback")}`;
    }
    badge.textContent = text;
    badge.dataset.status = verified ? "verified" : "fallback";
    badge.hidden = false;
  }

  async function handleConversation(active, data) {
    if (data.session_id) sessionId = data.session_id;
    if (data.transcript) addBubble("you", data.transcript);
    addBubble("saakh", data.reply_text || say("generic_error"));
    renderChips(data.chips);
    renderVerifier(data);
    if (data.saved_entry_count > 0) $("undo-button").hidden = false;
    if (data.undo_result) $("undo-button").hidden = true;
    $("facts-card").hidden = !data.facts_pending;
    if (data.facts_pending) renderFacts(data.facts_pending);
    const draft = data.draft_preview || data.whatsapp_draft;
    $("draft-card").hidden = !draft;
    $("draft-text").textContent = draft || "";
    scrollCaptions();
    // Diagnostics stay in the browser console; the call screen has no details panel.
    console.info("[Saakh turn]", { timings_ms: data.timings_ms, cost: data.cost_estimate, debug: data.turn_debug });
    const chunks = data.audio_chunks_b64?.length ? data.audio_chunks_b64 : [data.audio_b64].filter(Boolean);
    lastReplyAudio = chunks;
    // Not awaited: tap-to-talk and chips must be able to interrupt the reply.
    void playReply(active, chunks, data.audio_b64 || "");
  }

  /* ---------- privacy, card, undo ---------- */

  async function undoLastTurn() {
    if (!await confirmSheet(say("undo_confirm"))) return;
    try {
      const result = await requestJson("/api/undo", { browser_token: token() });
      toast(result.text || say("undo_done"));
      $("undo-button").hidden = true;
    } catch (error) {
      toast(friendlyError(error, "undo_nothing"));
    }
  }

  async function refreshCard() {
    const slug = localStorage.getItem(SLUG_KEY);
    $("card-preview").hidden = true;
    if (!slug || !token()) { $("card-status").textContent = say("card_not_shared"); return; }
    try {
      const response = await fetch(`/api/card/${encodeURIComponent(slug)}`, { headers: { "X-Saakh-Language": language } });
      const card = await response.json();
      if (!response.ok) throw new Error(say("generic_error"));
      const shared = Boolean(card.shared);
      $("card-share-enable").hidden = shared;
      $("card-share-disable").hidden = !shared;
      $("card-preview").hidden = !shared;
      $("card-status").textContent = say(shared ? "card_status_label" : "card_not_shared");
      if (!shared) return;
      $("card-link").href = card.card_url;
      $("card-link").textContent = `${say("card_link_label")}: ${card.card_url}`;
      $("card-qr").src = `${card.qr_url}?refresh=${Date.now()}`;
      $("card-demo-badge").hidden = !card.demo_badge;
      $("card-demo-badge").textContent = card.demo_badge || "";
    } catch (error) {
      $("card-status").textContent = friendlyError(error);
    }
  }

  async function setCardSharing(shared) {
    if (!await confirmSheet(say("card_share_confirm"))) return;
    try {
      const result = await requestJson("/api/card/share", { browser_token: token(), pin: $("card-pin").value, shared });
      $("card-pin").value = "";
      await refreshCard();
      $("card-status").textContent = result.text || say("card_status_label");
    } catch (error) {
      $("card-status").textContent = friendlyError(error);
    }
  }

  async function submitPin(event) {
    event.preventDefault();
    try {
      const response = await requestJson("/api/pin", {
        channel: "browser", browser_token: token(),
        pin: $("new-pin").value, current_pin: $("current-pin").value || null,
      });
      $("pin-status").textContent = response.text || say("generic_error");
      $("pin-form").reset();
    } catch (error) {
      $("pin-status").textContent = friendlyError(error);
    }
  }

  async function submitDelete(event) {
    event.preventDefault();
    if (!await confirmSheet(say("delete_confirm"))) return;
    try {
      const response = await requestJson("/api/delete-my-data", {
        channel: "browser", browser_token: token(), pin: $("delete-pin").value,
      });
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(SLUG_KEY);
      sessionId = null;
      clearConversation();
      $("delete-form").reset();
      showScreen("contact");
      $("contact-status").textContent = response.text || say("generic_error");
    } catch (error) {
      $("delete-status").textContent = friendlyError(error);
    }
  }

  /* ---------- offline ?demo=pushback (synthetic, no provider calls) ---------- */

  function validPushbackDemo(value) {
    return value?.label === "Synthetic demo data · DEMO ONLY"
      && value.languages && LANGUAGE_CODES.every((code) => value.languages[code])
      && value.inputs?.cash === 500 && value.expected?.cash_gap === 5800;
  }

  async function ensurePushbackDemo() {
    if (validPushbackDemo(pushbackDemo)) return pushbackDemo;
    try {
      const cached = JSON.parse(localStorage.getItem(DEMO_CACHE_KEY) || "null");
      if (validPushbackDemo(cached)) pushbackDemo = cached;
    } catch (_) {}
    if (validPushbackDemo(pushbackDemo)) return pushbackDemo;
    try {
      const response = await fetch("/web/pushback_demo.json", { cache: "force-cache" });
      const fixture = response.ok ? await response.json() : null;
      if (validPushbackDemo(fixture)) {
        pushbackDemo = fixture;
        localStorage.setItem(DEMO_CACHE_KEY, JSON.stringify(fixture));
      }
    } catch (_) {}
    return pushbackDemo;
  }

  async function showOfflineDemo(reason = "manual") {
    demoReason = reason;
    const fixture = await ensurePushbackDemo();
    if (!fixture) { toast(say("demo_load_failed")); return; }
    const amount = (value) => `₹${Number(value).toLocaleString("en-IN")}`;
    const selected = fixture.languages[language];
    $("demo-title").textContent = `${say("demo_heading")} · ${amount(fixture.expected.cash_gap)}`;
    $("demo-badge").textContent = fixture.label;
    $("demo-status").textContent = say(reason === "fallback" ? "demo_fallback_status" : "demo_offline_status");
    $("demo-prompt").textContent = selected.user_prompt;
    $("demo-reply").textContent = selected.reply;
    $("demo-draft").textContent = selected.draft;
    const input = fixture.inputs;
    const list = $("demo-facts");
    list.replaceChildren();
    for (const [key, value] of [
      ["demo_cash", input.cash], ["demo_expected_in", input.expected_in],
      ["demo_committed_out", input.existing_committed_outflows], ["demo_order_cost", input.proposed_order_cost],
      ["demo_customer_payment", input.customer_payment], ["demo_cash_gap", fixture.expected.cash_gap],
      ["demo_after_payment", fixture.expected.cash_after_customer_payment],
    ]) {
      list.append(element("dt", "", say(key)), element("dd", "", amount(value)));
    }
    showScreen("demo");
  }

  /* ---------- layout and start ---------- */

  function fitDevice() {
    const root = document.documentElement;
    const narrow = window.innerWidth < FRAME.narrow;
    root.classList.toggle("is-narrow", narrow);
    if (narrow) { root.style.removeProperty("--phone-scale"); root.classList.remove("picker-above"); return; }
    let scale = Math.min((window.innerHeight - 32) / FRAME.height, 1.4);
    // Keep the language picker clear of the phone on narrow or tall windows.
    const picker = $("language-picker");
    const above = (window.innerWidth - FRAME.width * scale) / 2 < picker.offsetWidth + 32;
    if (above) scale = Math.min(scale, (window.innerHeight - picker.offsetHeight - 40) / FRAME.height);
    root.classList.toggle("picker-above", above);
    root.style.setProperty("--phone-scale", String(Math.max(0.4, scale)));
  }

  function updateClock() {
    const now = new Date();
    $("clock").textContent = `${now.getHours() % 12 || 12}:${String(now.getMinutes()).padStart(2, "0")}`;
  }

  function bindEvents() {
    for (const button of document.querySelectorAll("#language-picker button")) {
      button.addEventListener("click", () => { void changeLanguage(button.dataset.language); });
    }
    for (const button of document.querySelectorAll("[data-go]")) {
      button.addEventListener("click", () => showScreen(button.dataset.go));
    }
    for (const tab of document.querySelectorAll("[data-tab]")) {
      tab.addEventListener("click", () => selectTab(tab.dataset.tab));
    }
    const actions = {
      "home-indicator": () => showScreen("home"),
      "keypad-delete": () => { dialled = dialled.slice(0, -1); $("dial-number").textContent = dialled; },
      "keypad-call": () => toast(say("demo_app_toast")),
      "call-button": () => { void startCall(); },
      "talk-person": () => { $("contact-status").textContent = say("person_placeholder"); },
      "offline-demo-button": () => { void showOfflineDemo("manual"); },
      "consent-demo-button": () => { void showOfflineDemo("manual"); },
      "hear-consent": speakConsent,
      "agree-consent": () => { void agreeToConsent(); },
      "decline-consent": () => { void declineConsent(); },
      "call-mute": () => toggleSilence("muted"),
      "call-hold": () => toggleSilence("held"),
      "call-keypad": () => toast(say("demo_app_toast")),
      "call-speaker": () => toast(say("demo_app_toast")),
      "call-end": endCall,
      "talk-button": () => { void toggleTalk(); },
      "replay-audio": () => {
        if (!call) return;
        call.playbackBlocked = false;
        void playReply(call, lastReplyAudio || []);
      },
      "undo-button": () => { void undoLastTurn(); },
      "card-share-enable": () => { void setCardSharing(true); },
      "card-share-disable": () => { void setCardSharing(false); },
    };
    for (const [id, action] of Object.entries(actions)) $(id).addEventListener("click", action);
    $("pin-form").addEventListener("submit", submitPin);
    $("delete-form").addEventListener("submit", submitDelete);
    window.addEventListener("resize", fitDevice);
  }

  async function init() {
    try {
      dictionary = await (await fetch("/web/i18n.json", { cache: "no-cache" })).json();
    } catch (_) {
      // Without strings there is nothing meaningful to show; the reload is the retry.
      return;
    }
    buildPhone();
    bindEvents();
    const saved = localStorage.getItem(LANGUAGE_KEY);
    applyLanguage(LANGUAGE_CODES.includes(saved) ? saved : "ta-IN");
    for (const node of document.querySelectorAll("[data-demo-only]")) node.hidden = !PUSHBACK_DEMO_REQUESTED;
    updateClock();
    window.setInterval(updateClock, 5000);
    showScreen("home");
    fitDevice();
    document.documentElement.classList.add("is-ready");
    document.fonts?.ready.then(fitDevice);
    if (PUSHBACK_DEMO_REQUESTED) void ensurePushbackDemo();
    void syncProfileLanguage();
  }

  void init();
})();
