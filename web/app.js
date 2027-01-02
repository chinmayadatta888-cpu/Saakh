(() => {
  "use strict";

  const Audio16k = window.SaakhAudio;
  const LANGUAGE_KEY = "saakh_language";
  const TOKEN_KEY = "saakh_browser_token";
  const SLUG_KEY = "saakh_founder_slug";
  const DEMO_CACHE_KEY = "saakh_pushback_demo_cache";
  const PUSHBACK_DEMO_REQUESTED = new URLSearchParams(window.location.search).get("demo") === "pushback";
  const LANGUAGE_CODES = ["ta-IN", "te-IN", "en-IN"];
  const TAP_KEY = "saakh_tap_to_talk";
  const MIN_RING_MS = 1800;
  const MAX_RING_MS = 4000;
  const SERVER_TIMEOUT_MS = 30000;  // Longer than the server's own limits for each service.
  const NO_SPEECH_MS = 15000;
  const BANNER_MS = 7000;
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

  let dictionary = {};
  let strings = {};
  let language = null;
  let sessionId = null;
  let call = null;
  const latencyRows = [];
  let pushbackDemo = null;
  let demoReason = "manual";
  let toastTimer = null;
  let dialled = "";
  let messages = [];
  let bannerTimer = null;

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
    if (name === "messages") void refreshMessages();
    if (name === "business") void refreshBusiness();
    if (name === "settings") $("sample-status").textContent = "";
    if (name !== "card") $("card-frame").removeAttribute("src");
    renderReturn();
    if (name === "contact") Audio16k.warmUp();
  }

  function renderReturn() {
    const away = Boolean(call) && $("phone").dataset.screen !== "call";
    $("return-to-call").hidden = !away;
    $("phone").classList.toggle("on-call", away);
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
    if (id === "messages") art.append(Object.assign(element("span", "badge"), { id: "messages-badge", hidden: true }));
    button.append(art, element("span", "app-name"));
    button.addEventListener("click", () => {
      if (["phone", "messages", "settings"].includes(id)) showScreen(id);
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
    for (const node of document.querySelectorAll("[data-i18n-title]")) node.title = say(node.dataset.i18nTitle);
    for (const button of document.querySelectorAll("#language-picker button")) {
      button.textContent = dictionary[button.dataset.language].language_name;
      button.setAttribute("aria-pressed", String(button.dataset.language === code));
    }
    for (const button of document.querySelectorAll("[data-app]")) {
      button.querySelector(".app-name").textContent = say(`app_${button.dataset.app}`);
    }
    selectTab($("phone-title").dataset.current || "contacts");
    // Messages from the server or an earlier action are in the previous language.
    for (const id of ["contact-status", "consent-status", "pin-status", "delete-status", "card-status", "sample-status", "business-status"]) {
      $(id).textContent = "";
    }
    renderCallControls();
    renderFallbackSetting();
    renderMessages();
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

  // What the user is told for each failure class. The cause itself is in the server log or console.
  const FAILURE_TEXT = {
    server: "error_server", unreachable: "error_service", service: "error_service", busy: "error_service",
    credits: "error_access", key: "error_access", timeout: "error_timeout", internal: "error_internal",
    blocked: "error_blocked", budget: "error_budget",
  };
  const failureText = (kind) => say(FAILURE_TEXT[kind] || "error_internal");

  function failure(kind, text = "") {
    return Object.assign(new Error(text || failureText(kind)), { kind });
  }

  function bodyText(body, fallbackKey = "error_internal") {
    return typeof body?.text === "string" && body.text.trim() ? body.text : say(fallbackKey);
  }

  // Every request goes through here, so "no answer" is never mistaken for a refused request.
  async function callServer(path, options = {}) {
    try {
      return await fetch(path, options);
    } catch (error) {
      if (error.name === "AbortError") throw error;
      console.error(`[Saakh request] ${path} got no answer: ${error.name}: ${error.message}`);
      throw failure(error.name === "TimeoutError" ? "timeout" : "server");
    }
  }

  async function requestJson(path, body) {
    return readReply(await callServer(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Saakh-Language": language },
      body: JSON.stringify(body),
    }));
  }

  async function readReply(response) {
    const data = await response.json().catch(() => ({}));
    if (response.ok && data.ok !== false) return data;
    console.error(`[Saakh request] ${new URL(response.url).pathname} failed: HTTP ${response.status} ${data.kind || ""}`);
    if (response.status === 428) throw Object.assign(new Error(bodyText(data, "needs_consent")), { needsConsent: true });
    throw data.kind ? failure(data.kind) : new Error(bodyText(data));
  }

  function friendlyError(error) {
    if (["NotAllowedError", "PermissionDeniedError", "SecurityError"].includes(error?.name)) return say("mic_permission");
    if (["NotFoundError", "NotReadableError", "OverconstrainedError"].includes(error?.name)) return say("mic_missing");
    if (error?.name !== "Error") {
      console.error("[Saakh]", error);
      return say("error_internal");
    }
    return error.message;
  }

  /* ---------- consent ---------- */

  function rememberProfile(profile) {
    if (profile.browser_token) localStorage.setItem(TOKEN_KEY, profile.browser_token);
    if (profile.slug) localStorage.setItem(SLUG_KEY, profile.slug);
    // The PIN fields stay hidden unless the server runs with PHONE_PIN_LOGIN on.
    if ("pin_login" in profile) {
      for (const node of document.querySelectorAll("[data-pin-login]")) node.hidden = !profile.pin_login;
    }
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
      if (!profile.accepted || !profile.browser_token) throw failure("internal");
      rememberProfile(profile);
      if ($("phone").dataset.screen === "consent") void startCall();
    } catch (error) {
      if (PUSHBACK_DEMO_REQUESTED) await showOfflineDemo("fallback");
      else $("consent-status").textContent = friendlyError(error);
    } finally {
      $("agree-consent").disabled = false;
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
  const now = () => performance.now();
  const tapToTalk = () => localStorage.getItem(TAP_KEY) === "1";

  // Waiting for a tap, or having no microphone, is not listening.
  const hears = () => call.turn.state !== "idle"
    && !(call.turn.state === "listening" && (tapToTalk() || needsTap(call)));

  function callStatusKey() {
    if (!call?.connected) return "";
    if (call.turn.state === "thinking") return "call_thinking";
    if (call.turn.state === "saakh_speaking") return "call_speaking";
    if (call.held) return "call_on_hold";
    if (call.muted) return "call_muted";
    return hears() ? "call_listening" : "call_connected";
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
    const state = call?.connected ? call.turn.state : "idle";
    const recording = state === "user_speaking" || state === "interrupted";
    $("talk-button").hidden = !(tapToTalk() || (call?.connected && needsTap(call)));
    $("talk-button").textContent = say(recording ? "push_send_stop" : "push_send_button");
    $("talk-button").setAttribute("aria-pressed", String(recording));
    $("talk-button").disabled = !call?.connected || muted || held || state === "finalising";
    $("call-activity").dataset.state = call?.connected && !hears() ? "idle" : state;
    const key = callStatusKey();
    const text = key ? say(key) : "";
    // Only on a change, so screen readers are not told the same thing for every state.
    if ($("call-state").textContent !== text) $("call-state").textContent = text;
    renderTimer();
  }

  // Hands-free needs a microphone and the speech detector; without either, a button is the way in.
  const needsTap = (active) => !active.mic || active.vadFailed;

  function renderFallbackSetting() {
    $("tap-to-talk").setAttribute("aria-checked", String(tapToTalk()));
  }

  function clearConversation() {
    $("conversation-log").replaceChildren();
    $("conversation-chips").replaceChildren();
    for (const id of ["facts-card", "draft-card", "verifier-badge", "undo-button", "headphones-hint"]) $(id).hidden = true;
  }

  // Carries out what web/turn.js decided.
  function perform(active, actions) {
    if (!isCurrent(active)) return;
    for (const action of actions) {
      if (action.type === "transcribe") void transcribe(active, action);
      else if (action.type === "discard") active.hearing.get(action.id)?.abort();
      else if (action.type === "commit") {
        if (!action.again) addBubble("you", action.text);
        active.greeting?.controller.abort();
        active.greeting = null;
        startReply(active, { text: action.text, opening: action.opening }, action);
      } else if (action.type === "greet") {
        const reply = active.greeting || startReply(active, { text: "", opening: "silence" });
        active.greeting = null;
        active.reply = reply;
        reply.timing = { speechEnd: now() };
        release(active, reply);
      } else if (action.type === "stop_playback") active.reply?.player.stop(action.fadeMs);
      else if (action.type === "cancel_turn") {
        active.reply?.controller.abort();
        active.reply?.player.stop();
        active.reply = null;
      } else if (action.type === "headphones_hint") $("headphones-hint").hidden = false;
      if (action.type === "drop_echo" || action.type === "empty") console.info(`[Saakh turn] ${action.type}`);
    }
    if (active.turn.state !== active.shownState) {
      active.shownState = active.turn.state;
      renderCallControls();
    }
  }

  async function transcribe(active, { id, from, to }) {
    const controller = new AbortController();
    active.hearing.set(id, controller);
    const timing = { sttSent: now() };
    active.timings.set(id, timing);
    let text = "";
    try {
      const form = new FormData();
      const audio = active.mic.slice(from, to);
      console.info(`[Saakh request] /api/transcribe audio/wav 16000 Hz, ${audio.size} bytes, ${Math.round(to - from)} ms`);
      form.append("audio", audio, "saakh-turn.wav");
      form.append("browser_token", token() || "");
      form.append("language", language);
      const response = await callServer("/api/transcribe", {
        method: "POST", headers: { "X-Saakh-Language": language }, body: form,
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(SERVER_TIMEOUT_MS)]),
      });
      const data = await readReply(response);
      text = data.transcript;
      timing.sttDone = now();
      active.heard.ms = data.stt_ms;
      active.heard.seconds += data.audio_seconds;
    } catch (error) {
      if (error.name === "AbortError" || !isCurrent(active)) return;
      await handleFailure(error);
    } finally {
      active.hearing.delete(id);
    }
    perform(active, active.turn.transcript(now(), id, text));
  }

  // Requests one reply. With `held`, its events wait until release() is called.
  function startReply(active, payload, commit = null, held = false) {
    const last = commit?.ids.at(-1);
    const reply = {
      controller: new AbortController(), events: [], held, text: "", failed: null,
      timing: { speechEnd: commit?.speechEnd, ...active.timings.get(last), sent: now() },
    };
    reply.player = Audio16k.createReplyPlayer({
      onStart: (latency) => {
        reply.timing.playback = now() + latency * 1000;
        if (active.reply !== reply) return;
        perform(active, active.turn.playbackStarted(now(), reply.text));
        reply.row = logTiming(reply.timing);
      },
      onEnd: () => {
        if (active.reply !== reply) return;
        active.reply = null;
        perform(active, active.turn.replyEnded(now()));
      },
      onFail: () => { if (active.reply === reply) voiceFailed(active, "error_sound"); },
    });
    if (!held) active.reply = reply;
    active.timings.clear();
    const heard = active.heard;
    active.heard = { ms: 0, seconds: 0 };
    reply.first = new Promise((resolve) => { reply.answered = resolve; });
    void (async () => {
      // Restarted by every event, so it measures a stall and not a long answer.
      let stalled = 0;
      let finished = false;
      const watch = () => {
        window.clearTimeout(stalled);
        stalled = window.setTimeout(() => reply.controller.abort(new DOMException("", "TimeoutError")), SERVER_TIMEOUT_MS);
      };
      watch();
      try {
        const response = await callServer("/api/converse/stream", {
          method: "POST", headers: { "Content-Type": "application/json", "X-Saakh-Language": language },
          body: JSON.stringify({
            ...payload, browser_token: token() || "", language, session_id: sessionId,
            stt_ms: heard.ms, stt_audio_seconds: heard.seconds,
          }),
          signal: reply.controller.signal,
        });
        if (!response.ok) await readReply(response);
        await readLines(response, (event) => {
          watch();
          if (event.type === "session") { if (isCurrent(active)) sessionId = event.session_id; reply.answered(); return; }
          if (event.type === "audio") reply.timing.firstAudio ??= now();
          if (event.type === "error") throw failure(event.kind);
          if (event.type === "done") finished = true;
          if (event.card_message) void refreshMessages({ banner: true });  // Also when the owner has started to talk again.
          if (event.persona_reset) void refreshMessages();
          if (event.persona_reset) rememberProfile(event);  // "Delete everything" was confirmed by voice.
          if (reply.held) reply.events.push(event);
          else showEvent(active, reply, event);
        });
        if (!finished) throw failure("server");
      } catch (error) {
        if (error.name !== "AbortError") {
          reply.failed = error;
          if (!reply.held) await failReply(active, reply);
        }
      } finally {
        window.clearTimeout(stalled);
        reply.answered();
      }
    })();
    return reply;
  }

  async function failReply(active, reply) {
    if (!isCurrent(active) || active.reply !== reply) return;
    await handleFailure(reply.failed);
    reply.player.finish();
  }

  function release(active, reply) {
    reply.held = false;
    for (const event of reply.events) showEvent(active, reply, event);
    reply.events = [];
    if (reply.failed) void failReply(active, reply);
  }

  // Said once per call; after that the replies simply continue as text.
  function voiceFailed(active, key) {
    if (!isCurrent(active) || active.voiceFailed) return;
    active.voiceFailed = true;
    addError(`${say(key)} ${say("voice_text_only")}`);
  }

  function showEvent(active, reply, event) {
    if (!isCurrent(active) || active.reply !== reply) return;
    if (event.type === "reply") {
      reply.text = event.reply_text;
      reply.timing.model = event.answered_by || "greeting";
      active.turn.replyGrew(event.reply_text);
      // The same event arrives again with more text while Saakh is still writing.
      if (reply.bubble) fillBubble(reply.bubble, "saakh", event.reply_text);
      else reply.bubble = addBubble("saakh", event.reply_text);
    } else if (event.type === "audio") reply.player.push(event.audio_b64);
    else if (event.type === "speech_error") voiceFailed(active, FAILURE_TEXT[event.kind]);
    else if (event.type === "done") {
      if (reply.row && event.turn_debug) {
        reply.row.calls = event.turn_debug.model_calls;
        console.info(`[Saakh rounds] ${event.turn_debug.model_calls} model call(s), ${event.turn_debug.agent_rounds} tool round(s)`);
        renderLatency();
      }
      renderTurn(event);
      if (event.turn_debug?.failure_kind) addError(failureText(event.turn_debug.failure_kind));
      reply.player.finish();
    }
  }

  async function readLines(response, onEvent) {
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let pending = "";
    for (;;) {
      const { value, done } = await reader.read().catch((error) => {
        if (error.name === "AbortError") throw error;
        console.error(`[Saakh request] the reply stream broke: ${error.name}`);
        throw failure(error.name === "TimeoutError" ? "timeout" : "server");
      });
      if (done) return;
      const lines = (pending + value).split("\n");
      pending = lines.pop();
      for (const line of lines) if (line) onEvent(JSON.parse(line));
    }
  }

  // Milliseconds from the end of the user's speech. Shown in the console and the dev overlay.
  function logTiming(timing) {
    const since = (value) => (value === undefined ? null : Math.round(value - timing.speechEnd));
    const row = {
      stt_sent: since(timing.sttSent), stt_done: since(timing.sttDone), request_sent: since(timing.sent),
      first_audio: since(timing.firstAudio), playback: since(timing.playback), model: timing.model,
    };
    console.info(`[Saakh latency] ${JSON.stringify(row)}`);
    latencyRows.push(row);
    renderLatency();
    return row;
  }

  function renderLatency() {
    const columns = ["stt_sent", "stt_done", "request_sent", "first_audio", "playback"];
    const line = (cells) => cells.map((cell) => String(cell ?? "-").padStart(13)).join("");
    const calls = (row) => String(row.calls ?? "-").padStart(5);
    $("latency-overlay").textContent = [`vad=${call?.vadName || "-"}  ms`, `${line(columns)}  calls  model`,
      ...latencyRows.slice(-8).map((row) => `${line(columns.map((key) => row[key]))}  ${calls(row)}  ${row.model || "-"}`)].join("\n");
  }

  function applySilence() {
    const enabled = !call.muted && !call.held;
    for (const track of call.stream?.getAudioTracks() || []) track.enabled = enabled;
    perform(call, call.turn.setPaused(now(), !enabled));
  }

  function toggleSilence(field) {
    if (!call) return;
    call[field] = !call[field];
    applySilence();
    renderCallControls();
  }

  async function startCall() {
    if (call) return;
    $("contact-status").textContent = "";
    if (!token()) { showConsent(); return; }
    const active = {
      connected: false, startedAt: 0, timer: null, muted: false, held: false, stream: null, mic: null,
      turn: window.SaakhTurn.createTurn(), shownState: "", vadName: "", hearing: new Map(), timings: new Map(),
      heard: { ms: 0, seconds: 0 }, reply: null, greeting: null, vadFailed: false, voiceFailed: false, speechHeard: false,
    };
    call = active;
    $("headphones-hint").hidden = true;
    showScreen("call");
    renderCallControls();
    Audio16k.tones.ring();
    const ringingSince = now();
    let micProblem = "";
    try {
      await openMic(active);
    } catch (error) {
      console.error(`[Saakh mic] ${error.name}: ${error.message}`);
      micProblem = friendlyError(error);
    }
    if (!isCurrent(active)) return;

    // Prepared while it rings, and played only if the caller stays silent.
    if (!sessionId) clearConversation();
    active.greeting = startReply(active, { text: "", opening: "silence" }, null, true);
    await Promise.race([active.greeting.first, pause(MAX_RING_MS)]);
    await pause(Math.max(0, MIN_RING_MS - (now() - ringingSince)));
    if (!isCurrent(active)) return;
    const failed = active.greeting.failed;
    if (failed?.needsConsent || (failed && PUSHBACK_DEMO_REQUESTED)) { await handleFailure(failed); return; }
    if (failed) {
      // Do not pretend to connect a call that nobody is answering.
      endCall();
      $("contact-status").textContent = friendlyError(failed);
      return;
    }

    active.connected = true;
    active.startedAt = Date.now();
    active.timer = window.setInterval(() => { renderTimer(); checkMic(active); }, 500);
    Audio16k.tones.connected();
    active.turn.connect(now());
    if (micProblem) addError(micProblem);
    else if (active.vadFailed) addError(say("vad_failed"));
    renderCallControls();
    void refreshCard();
  }

  async function openMic(active) {
    if (!navigator.mediaDevices?.getUserMedia) throw new DOMException("needs localhost or HTTPS", "NotAllowedError");
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const stop = () => stream.getTracks().forEach((track) => track.stop());
    if (!isCurrent(active)) { stop(); return; }
    const vad = await Audio16k.createVad().catch((error) => {
      console.error(`[Saakh vad] could not start: ${error.message}`);
      active.vadFailed = true;
      return { name: "none", detect: async () => 0 };
    });
    let mic;
    try {
      mic = await Audio16k.openMicrophone(stream, vad, (t, frame) => {
        active.speechHeard ||= frame.prob >= active.turn.config.speechProb;
        perform(active, active.turn.frame(t, frame));
      });
    } catch (error) {
      stop();
      throw error;
    }
    if (!isCurrent(active)) { mic.close(); stop(); return; }
    Object.assign(active, { stream, mic, vadName: vad.name });
    console.info(`[Saakh mic] open, detector=${vad.name}`);
    active.turn.setManual(tapToTalk() || active.vadFailed);
    applySilence();
  }

  function checkMic(active) {
    // Without microphone frames nothing else moves the greeting along.
    if (!active.mic) perform(active, active.turn.frame(now(), { prob: 0, rms: 0 }));
    else if (!active.speechHeard && !active.vadFailed && !active.muted && !active.held
        && Date.now() - active.startedAt > NO_SPEECH_MS) {
      active.speechHeard = true;  // Say it once.
      console.warn("[Saakh mic] no speech detected since the call connected");
      addError(say("mic_silent"));
    }
  }

  const pause = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));

  // Saakh writes its notes of the call afterwards. Nothing on the page waits for this.
  function reportCallEnd() {
    if (!sessionId || !token()) return;
    fetch("/api/call/end", {
      method: "POST", keepalive: true, headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ browser_token: token(), session_id: sessionId }),
    }).catch(() => console.warn("[Saakh request] /api/call/end got no answer"));
  }

  window.addEventListener("pagehide", () => { if (call) reportCallEnd(); });

  function endCall() {
    if (!call) return;
    const active = call;
    call = null;
    active.turn.disconnect();
    reportCallEnd();
    for (const controller of active.hearing.values()) controller.abort();
    for (const reply of [active.reply, active.greeting]) {
      reply?.controller.abort();
      reply?.player.stop(60);
    }
    window.setTimeout(() => void refreshMessages({ banner: true }), 400);  // A card whose reply was cut off.
    active.mic?.close();
    active.stream?.getTracks().forEach((track) => track.stop());
    window.clearInterval(active.timer);
    Audio16k.tones.ended();
    renderCallControls();
    renderReturn();
    // Hanging up does not close a card that is being read.
    if ($("phone").dataset.screen === "call") showScreen("contact");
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
    addError(friendlyError(error));
  }

  function sendText(text) {
    if (call?.connected && text) perform(call, call.turn.submit(now(), text));
  }

  // Without hands-free: first tap starts, second tap sends. Without a microphone: tries it again.
  async function toggleTalk() {
    const active = call;
    if (!active?.connected) return;
    if (!active.mic) {
      try {
        await openMic(active);
      } catch (error) {
        console.error(`[Saakh mic] ${error.name}: ${error.message}`);
        if (isCurrent(active)) addError(friendlyError(error));
        return;
      }
      if (!isCurrent(active)) return;
      renderCallControls();
      if (!tapToTalk() && !active.vadFailed) return;
    }
    const stop = active.turn.state === "user_speaking";
    perform(active, stop ? active.turn.manualStop(now()) : active.turn.manualStart(now()));
  }

  /* ---------- conversation on screen ---------- */

  function addBubble(role, text) {
    if (!text) return null;
    const bubble = element("p", `bubble bubble-${role}`, "");
    $("conversation-log").append(bubble);
    fillBubble(bubble, role, text);
    return bubble;
  }

  function fillBubble(bubble, role, text) {
    bubble.textContent = text;
    bubble.setAttribute("aria-label", `${say(role === "you" ? "speaker_you" : "speaker_saakh")}: ${text}`);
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

  function renderTurn(data) {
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
  }

  /* ---------- messages (simulated SMS) and cards ---------- */

  async function refreshMessages({ banner = false } = {}) {
    const owner = token();
    if (!owner) { messages = []; renderMessages(); return; }
    const known = messages.at(-1)?.id || 0;
    try {
      const thread = await requestJson("/api/messages", { browser_token: owner });
      if (owner !== token()) return;
      messages = thread.messages;
      $("thread-warning").hidden = !thread.local_only;
    } catch (_) {
      return;  // The messages are still on the server. The next look at them asks again.
    }
    renderMessages();
    const latest = messages.at(-1);
    if (banner && latest?.unread && latest.id > known) showBanner(latest);
    if ($("phone").dataset.screen === "thread") markRead();
  }

  function renderMessages() {
    const unread = messages.filter((message) => message.unread).length;
    for (const id of ["messages-badge", "thread-badge"]) {
      $(id).hidden = !unread;
      $(id).textContent = String(unread);
    }
    const latest = messages.at(-1);
    $("thread-list").hidden = !latest;
    $("messages-none").hidden = Boolean(latest);
    $("thread-last").textContent = latest?.title || "";
    const body = $("thread-body");
    body.replaceChildren(...messages.map((message) => {
      const bubble = element("article", "sms");
      bubble.lang = message.language;
      const time = element("time", "sms-time", new Date(message.created_at).toLocaleString(language || "en-IN",
        { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }));
      const text = element("p");
      const [before, after] = message.text.split(message.link);
      const link = element("a", "", message.link);
      link.href = message.link;
      link.addEventListener("click", (event) => { event.preventDefault(); openCard(message); });
      text.append(before, link, after || "");
      bubble.append(time, text);
      return bubble;
    }));
    body.scrollTop = body.scrollHeight;
  }

  function showBanner(message) {
    const banner = $("sms-banner");
    if ($("phone").dataset.screen === "thread") { Audio16k.tones.message(); return; }
    $("banner-body").textContent = message.preview;
    banner.lang = message.language;
    banner.inert = false;
    banner.classList.add("is-visible");
    Audio16k.tones.message();
    window.clearTimeout(bannerTimer);
    bannerTimer = window.setTimeout(hideBanner, BANNER_MS);
  }

  function hideBanner() {
    window.clearTimeout(bannerTimer);
    $("sms-banner").classList.remove("is-visible");
    $("sms-banner").inert = true;
  }

  function openThread() {
    hideBanner();
    showScreen("thread");
    $("thread-body").scrollTop = $("thread-body").scrollHeight;
    markRead();
  }

  function markRead() {
    const unread = messages.filter((message) => message.unread);
    if (!unread.length) return;
    for (const message of unread) message.unread = false;
    for (const id of ["messages-badge", "thread-badge"]) $(id).hidden = true;
    requestJson("/api/messages/read", { browser_token: token(), up_to: unread.at(-1).id }).catch(() => {});
  }

  // The same page as the link, loaded from this server so that it opens whatever address the link has.
  function openCard(message) {
    showScreen("card");
    $("card-approve").hidden = message.kind !== "business_draft";
    $("card-frame").src = message.path;
  }

  async function loadSample() {
    const button = $("sample-button");
    if (!token()) { $("sample-status").textContent = say("sample_needs_consent"); return; }
    button.disabled = true;
    try {
      const result = await requestJson("/api/sample-business", { browser_token: token() });
      $("sample-status").textContent = say(result.loaded ? "sample_done" : "sample_not_empty");
    } catch (error) {
      $("sample-status").textContent = friendlyError(error);
    } finally {
      button.disabled = false;
    }
  }

  function tick(text, checked) {
    const label = element("label", "tick");
    const box = element("input");
    box.type = "checkbox";
    box.checked = checked;
    label.append(box, element("span", "", text));
    return label;
  }

  function renderBusiness(state) {
    const shown = state.published;
    const chosen = new Map((shown?.items || []).map((item) => [item.item, item]));
    $("business-name").value = shown ? shown.name : state.draft.name;
    $("business-area").value = shown ? shown.area : state.draft.area;
    $("business-items").replaceChildren(...state.draft.items.map((item) => {
      const row = element("li");
      row.dataset.item = item.item;
      const old = chosen.get(item.item);
      row.append(tick(item.item, Boolean(old) || !shown));
      if (item.price !== null) row.append(tick(`₹${Number(item.price).toLocaleString("en-IN")}`, old ? old.price !== null : false));
      return row;
    }));
    $("business-none").hidden = state.draft.items.length > 0;
    $("business-stop").hidden = !shown;
  }

  async function refreshBusiness() {
    $("business-status").textContent = "";
    if (!token()) {
      renderBusiness({ draft: { name: "", area: "", items: [] }, published: null });
      $("business-status").textContent = say("sample_needs_consent");
      return;
    }
    try {
      renderBusiness(await requestJson("/api/business-card", { browser_token: token() }));
    } catch (error) {
      $("business-status").textContent = friendlyError(error);
    }
  }

  async function approveBusiness(event) {
    event.preventDefault();
    const items = [...$("business-items").children].map((row) => {
      const [show, price] = row.querySelectorAll("input");
      return { item: row.dataset.item, shown: show.checked, show_price: Boolean(price?.checked) };
    }).filter((item) => item.shown).map(({ item, show_price }) => ({ item, show_price }));
    const name = $("business-name").value.trim();
    if (!token()) { $("business-status").textContent = say("sample_needs_consent"); return; }
    if (!name && !items.length) { $("business-status").textContent = say("business_empty"); return; }
    if (!await confirmSheet(say("business_confirm"))) return;
    try {
      renderBusiness(await requestJson("/api/business-card/approve", {
        browser_token: token(), name, area: $("business-area").value.trim(), items,
      }));
      $("business-status").textContent = say("business_done");
      await refreshMessages({ banner: true });
    } catch (error) {
      $("business-status").textContent = friendlyError(error);
    }
  }

  async function stopBusiness() {
    try {
      renderBusiness(await requestJson("/api/business-card/stop", { browser_token: token() }));
      $("business-status").textContent = say("business_stopped");
    } catch (error) {
      $("business-status").textContent = friendlyError(error);
    }
  }

  /* ---------- privacy, card, undo ---------- */

  async function undoLastTurn() {
    if (!await confirmSheet(say("undo_confirm"))) return;
    try {
      const result = await requestJson("/api/undo", { browser_token: token() });
      toast(result.text || say("undo_done"));
      $("undo-button").hidden = true;
    } catch (error) {
      toast(friendlyError(error));
    }
  }

  async function refreshCard() {
    const slug = localStorage.getItem(SLUG_KEY);
    $("card-preview").hidden = true;
    if (!slug || !token()) { $("card-status").textContent = say("card_not_shared"); return; }
    try {
      const response = await callServer(`/api/card/${encodeURIComponent(slug)}`, { headers: { "X-Saakh-Language": language } });
      const card = await response.json();
      if (!response.ok) throw failure("internal");
      const shared = Boolean(card.shared);
      $("card-share-enable").hidden = shared;
      $("card-share-disable").hidden = !shared;
      $("card-preview").hidden = !shared;
      $("card-status").textContent = say(shared ? "card_status_label" : "card_not_shared");
      if (!shared) return;
      $("card-link").href = card.card_url;
      $("card-link").textContent = `${say("card_link_label")}: ${card.card_url}`;
      $("card-qr").src = `${card.qr_url}?refresh=${Date.now()}`;
      $("card-local-only").hidden = !card.local_only;
      $("card-demo-badge").hidden = !card.demo_badge;
      $("card-demo-badge").textContent = card.demo_badge || "";
    } catch (error) {
      $("card-status").textContent = friendlyError(error);
    }
  }

  async function setCardSharing(shared) {
    if (!await confirmSheet(say("card_share_confirm"))) return;
    try {
      const result = await requestJson("/api/card/share", { browser_token: token(), pin: $("card-pin").value || null, shared });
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
      $("pin-status").textContent = bodyText(response);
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
        channel: "browser", browser_token: token(), pin: $("delete-pin").value || null,
      });
      rememberProfile(response);  // The new, empty persona.
      hideBanner();
      void refreshMessages();
      sessionId = null;
      clearConversation();
      $("delete-form").reset();
      showScreen("contact");
      $("contact-status").textContent = bodyText(response);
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
      "call-mute": () => toggleSilence("muted"),
      "call-hold": () => toggleSilence("held"),
      "call-keypad": () => toast(say("demo_app_toast")),
      "call-speaker": () => toast(say("demo_app_toast")),
      "call-end": endCall,
      "talk-button": () => { void toggleTalk(); },
      "tap-to-talk": () => {
        localStorage.setItem(TAP_KEY, tapToTalk() ? "0" : "1");
        renderFallbackSetting();
      },
      "undo-button": () => { void undoLastTurn(); },
      "sms-banner": openThread,
      "thread-row": openThread,
      "return-to-call": () => showScreen("call"),
      "card-approve": () => showScreen("business"),
      "sample-button": () => { void loadSample(); },
      "business-stop": () => { void stopBusiness(); },
      "card-share-enable": () => { void setCardSharing(true); },
      "card-share-disable": () => { void setCardSharing(false); },
    };
    for (const [id, action] of Object.entries(actions)) $(id).addEventListener("click", action);
    $("pin-form").addEventListener("submit", submitPin);
    $("business-form").addEventListener("submit", approveBusiness);
    $("delete-form").addEventListener("submit", submitDelete);
    window.addEventListener("resize", fitDevice);
    // Developer overlay with the latency of each turn: the ` key, on localhost or with ?dev=1.
    if (["localhost", "127.0.0.1"].includes(window.location.hostname) || new URLSearchParams(window.location.search).has("dev")) {
      window.addEventListener("keydown", (event) => {
        if (event.key !== "`" || event.target instanceof HTMLInputElement) return;
        renderLatency();
        $("latency-overlay").hidden = !$("latency-overlay").hidden;
      });
    }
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
    void refreshMessages();
  }

  void init();
})();
