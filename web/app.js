(() => {
  "use strict";

  const LANGUAGE_KEY = "saakh_language";
  const TOKEN_KEY = "saakh_browser_token";
  const SLUG_KEY = "saakh_founder_slug";
  const DEMO_CACHE_KEY = "saakh_pushback_demo_cache";
  const PUSHBACK_DEMO_REQUESTED = new URLSearchParams(window.location.search).get("demo") === "pushback";
  const LANGUAGE_CODES = ["ta-IN", "te-IN", "en-IN"];
  const $ = (id) => document.getElementById(id);
  const panels = [$("language-picker"), $("consent-panel"), $("call-panel")];
  let strings = {};
  let language = null;
  let activeCapture = null;
  let replyAudio = null;
  let microphoneStream = null;
  let sessionId = null;
  let pushbackDemo = null;
  let pushbackDemoPromise = null;
  let offlineDemoActive = false;

  function showPanel(panel) {
    for (const item of panels) item.hidden = item !== panel;
  }

  function say(key, variables = {}) {
    let value = strings[key] || "";
    for (const [name, replacement] of Object.entries(variables)) {
      value = value.replaceAll(`{${name}}`, String(replacement));
    }
    return value;
  }

  function setText(id, key) {
    $(id).textContent = say(key);
  }

  function localError(body, fallbackKey = "generic_error") {
    return body && typeof body.text === "string" && body.text.trim()
      ? body.text
      : say(fallbackKey);
  }

  async function requestJson(path, body) {
    const response = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Saakh-Language": language || "en-IN",
      },
      body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(localError(data));
    return data;
  }

  function applyLanguage(code) {
    if (!LANGUAGE_CODES.includes(code) || !window.saakhStrings?.[code]) return false;
    language = code;
    strings = window.saakhStrings[code];
    document.documentElement.lang = code;
    document.documentElement.dataset.language = code;
    const visibleMap = [
      ["picker-title", "picker_title"], ["picker-help", "picker_help"],
      ["conversation-heading", "conversation_heading"], ["chips-label", "chips_label"],
      ["consent-heading", "consent_heading"], ["consent-text", "consent"],
      ["hear-consent", "hear_consent"], ["agree-consent", "agree"],
      ["decline-consent", "decline"], ["ai-disclosure", "ai_disclosure"],
      ["simulated-call-label", "simulated_call"], ["simulator-description", "simulator_description"],
      ["guided-heading", "guided_heading"], ["guided-example", "guided_example"],
      ["transcript-heading", "transcript_heading"], ["readback-heading", "readback_heading"],
      ["readback-question", "readback_question"], ["readback-yes", "readback_yes"],
      ["readback-no", "readback_no"], ["insight-heading", "insight_heading"],
      ["replay-audio", "replay_audio"], ["details-label", "details"],
      ["talk-person", "talk_person"], ["settings-heading", "settings_heading"],
      ["current-pin-label", "current_pin"], ["new-pin-label", "new_pin"],
      ["pin-tip", "pin_tip"], ["save-pin", "save_pin"], ["delete-heading", "delete_heading"],
      ["delete-warning", "delete_warning"], ["delete-pin-label", "delete_pin"],
      ["delete-button", "delete_button"],
      ["offline-demo-button", "offline_demo_button"],
      ["offline-demo-note", "offline_demo_note"],
      ["undo-button", "undo_button"], ["card-heading", "card_heading"],
      ["card-explanation", "card_explanation"], ["card-pin-label-text", "card_pin"],
      ["card-share-enable", "card_share_on"], ["card-share-disable", "card_share_off"],
      ["card-print", "card_print"],
    ];
    for (const [id, key] of visibleMap) setText(id, key);
    $("change-language").textContent = say("language_button");
    $("change-language").setAttribute("aria-label", say("language_button"));
    $("mic-button").setAttribute("aria-label", say("mic_start"));
    $("stop-button").textContent = say("stop_recording");
    $("stop-button").setAttribute("aria-label", say("stop_recording"));
    $("talk-person").setAttribute("aria-label", say("talk_person"));
    $("conversation-chips").setAttribute("aria-label", say("chips_aria"));
    $("current-pin").setAttribute("aria-label", say("current_pin"));
    $("new-pin").setAttribute("aria-label", say("new_pin"));
    $("delete-pin").setAttribute("aria-label", say("delete_pin"));
    $("card-pin").setAttribute("aria-label", say("card_pin"));
    $("offline-demo-button").hidden = !PUSHBACK_DEMO_REQUESTED;
    $("offline-demo-note").hidden = !PUSHBACK_DEMO_REQUESTED;
    $("offline-demo-button").setAttribute("aria-describedby", "offline-demo-note");
    $("state").textContent = say("state_ready");
    return true;
  }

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
    if (!pushbackDemoPromise) {
      pushbackDemoPromise = fetch("/web/pushback_demo.json", { cache: "force-cache" })
        .then((response) => {
          if (!response.ok) throw new Error("demo_fixture_unavailable");
          return response.json();
        })
        .then((fixture) => {
          if (!validPushbackDemo(fixture)) throw new Error("demo_fixture_invalid");
          pushbackDemo = fixture;
          try { localStorage.setItem(DEMO_CACHE_KEY, JSON.stringify(fixture)); } catch (_) {}
          return fixture;
        })
        .catch(() => null);
    }
    pushbackDemo = await pushbackDemoPromise;
    return pushbackDemo;
  }

  function demoAmount(value) {
    return `₹${Number(value).toLocaleString("en-IN")}`;
  }

  async function showOfflinePushbackDemo(reason = "manual") {
    const fixture = await ensurePushbackDemo();
    if (!fixture) {
      $("consent-status").textContent = say("demo_load_failed");
      return;
    }
    const selected = fixture.languages[language];
    const input = fixture.inputs;
    offlineDemoActive = true;
    showPanel($("call-panel"));
    $("offline-demo-status").hidden = false;
    $("offline-demo-status").textContent = reason === "fallback"
      ? say("demo_fallback_status") : say("demo_offline_status");
    $("conversation-log").replaceChildren();
    $("conversation-chips").replaceChildren();
    addBubble("you", selected.user_prompt);
    addBubble("saakh", selected.reply);
    $("results").hidden = true;
    $("offline-demo-result").hidden = false;
    $("offline-demo-heading").textContent = `${say("demo_heading")} · ${demoAmount(fixture.expected.cash_gap)}`;
    $("offline-demo-badge").textContent = fixture.label;
    $("offline-demo-no-save").textContent = say("demo_no_save");
    $("offline-demo-draft-heading").textContent = say("demo_draft_heading");
    $("offline-demo-draft").textContent = selected.draft;
    $("offline-demo-replay").textContent = say("demo_replay");
    const fields = [
      ["demo_cash", input.cash], ["demo_expected_in", input.expected_in],
      ["demo_committed_out", input.existing_committed_outflows],
      ["demo_order_cost", input.proposed_order_cost],
      ["demo_customer_payment", input.customer_payment],
      ["demo_cash_gap", fixture.expected.cash_gap],
      ["demo_after_payment", fixture.expected.cash_after_customer_payment],
    ];
    const list = $("offline-demo-facts");
    list.replaceChildren();
    for (const [key, value] of fields) {
      const term = document.createElement("dt");
      const detail = document.createElement("dd");
      term.textContent = say(key);
      detail.textContent = demoAmount(value);
      list.append(term, detail);
    }
    $("mic-button").hidden = true;
    $("stop-button").hidden = true;
    $("offline-demo-replay").onclick = () => showOfflinePushbackDemo("manual");
  }

  function returnToLiveConversation() {
    offlineDemoActive = false;
    $("offline-demo-status").hidden = true;
    $("offline-demo-result").hidden = true;
    $("mic-button").hidden = false;
  }

  function showConsent(status = "") {
    showPanel($("consent-panel"));
    $("consent-status").textContent = status;
  }

  function requestHeaders() {
    return { "X-Saakh-Language": language || "en-IN" };
  }

  async function activateLanguage(code) {
    if (!applyLanguage(code)) return;
    localStorage.setItem(LANGUAGE_KEY, code);
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) {
      showConsent();
      return;
    }
    try {
      const profile = await requestJson("/api/consent", {
        channel: "browser", browser_token: token, consent: true, language: code,
      });
      if (!profile.accepted) {
        showConsent(localError(profile, "consent_declined"));
        return;
      }
      if (profile.browser_token) localStorage.setItem(TOKEN_KEY, profile.browser_token);
      if (profile.slug) localStorage.setItem(SLUG_KEY, profile.slug);
      returnToLiveConversation();
      showPanel($("call-panel"));
      setMicState("ready");
      await beginConversation();
    } catch (error) {
      if (PUSHBACK_DEMO_REQUESTED) await showOfflinePushbackDemo("fallback");
      else showConsent(error.message || say("generic_error"));
    }
  }

  async function agreeToConsent() {
    $("agree-consent").disabled = true;
    try {
      const token = localStorage.getItem(TOKEN_KEY);
      const profile = await requestJson("/api/consent", {
        channel: "browser", browser_token: token, consent: true, language,
      });
      if (!profile.accepted || !profile.browser_token) throw new Error(say("generic_error"));
      localStorage.setItem(TOKEN_KEY, profile.browser_token);
      if (profile.slug) localStorage.setItem(SLUG_KEY, profile.slug);
      returnToLiveConversation();
      showPanel($("call-panel"));
      setMicState("ready");
      await beginConversation();
    } catch (error) {
      if (PUSHBACK_DEMO_REQUESTED) await showOfflinePushbackDemo("fallback");
      else $("consent-status").textContent = error.message || say("generic_error");
    } finally {
      $("agree-consent").disabled = false;
    }
  }

  async function declineConsent() {
    try {
      const result = await requestJson("/api/consent", {
        channel: "browser", browser_token: localStorage.getItem(TOKEN_KEY),
        consent: false, language,
      });
      $("consent-status").textContent = localError(result, "consent_declined");
    } catch (error) {
      $("consent-status").textContent = error.message || say("generic_error");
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
    const voice = window.speechSynthesis.getVoices().find((item) => item.lang.toLowerCase().startsWith(language.slice(0, 2).toLowerCase()));
    if (voice) utterance.voice = voice;
    window.speechSynthesis.speak(utterance);
  }

  function soundCue(kind) {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) return;
    const context = new AudioContextClass();
    const notes = {
      listening: [[660, 0.12], [880, 0.16]],
      thinking: [[440, 0.18]],
      success: [[523, 0.12], [659, 0.12], [784, 0.2]],
    }[kind] || [];
    context.resume().catch(() => {});
    let offset = 0;
    for (const [frequency, duration] of notes) {
      const oscillator = context.createOscillator();
      const gain = context.createGain();
      oscillator.type = "sine";
      oscillator.frequency.value = frequency;
      gain.gain.setValueAtTime(0.0001, context.currentTime + offset);
      gain.gain.exponentialRampToValueAtTime(kind === "thinking" ? 0.035 : 0.07, context.currentTime + offset + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, context.currentTime + offset + duration);
      oscillator.connect(gain);
      gain.connect(context.destination);
      oscillator.start(context.currentTime + offset);
      oscillator.stop(context.currentTime + offset + duration + 0.02);
      offset += duration + 0.05;
    }
    window.setTimeout(() => context.close().catch(() => {}), offset * 1000 + 100);
  }

  function setMicState(state) {
    const labels = {
      ready: "state_ready", listening: "state_listening",
      thinking: "state_thinking", speaking: "state_speaking",
    };
    $("state").textContent = say(labels[state] || "state_ready");
    const recording = state === "listening";
    $("mic-button").dataset.state = state;
    $("mic-button").setAttribute("aria-label", say(recording ? "mic_stop" : "mic_start"));
    $("mic-label").textContent = say(recording ? "mic_stop" : "mic_start");
    $("stop-button").hidden = !recording;
  }

  function resample(samples, sourceRate, targetRate = 16000) {
    if (sourceRate === targetRate) return samples;
    const ratio = sourceRate / targetRate;
    const output = new Float32Array(Math.floor(samples.length / ratio));
    for (let i = 0; i < output.length; i += 1) {
      const start = Math.floor(i * ratio);
      const end = Math.min(samples.length, Math.floor((i + 1) * ratio));
      let sum = 0;
      for (let j = start; j < end; j += 1) sum += samples[j];
      output[i] = sum / Math.max(1, end - start);
    }
    return output;
  }

  function encodeMono16kWav(buffers, sourceRate) {
    const count = buffers.reduce((sum, part) => sum + part.length, 0);
    const joined = new Float32Array(count);
    let offset = 0;
    for (const part of buffers) { joined.set(part, offset); offset += part.length; }
    const samples = resample(joined, sourceRate, 16000);
    const bytes = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(bytes);
    const put = (at, value) => { for (let i = 0; i < value.length; i += 1) view.setUint8(at + i, value.charCodeAt(i)); };
    put(0, "RIFF"); view.setUint32(4, 36 + samples.length * 2, true); put(8, "WAVE");
    put(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
    view.setUint16(22, 1, true); view.setUint32(24, 16000, true); view.setUint32(28, 32000, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true); put(36, "data");
    view.setUint32(40, samples.length * 2, true);
    for (let i = 0; i < samples.length; i += 1) {
      const sample = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(44 + i * 2, sample < 0 ? sample * 32768 : sample * 32767, true);
    }
    return new Blob([bytes], { type: "audio/wav" });
  }

  function finishCapture() {
    if (!activeCapture || activeCapture.finished) return;
    activeCapture.finished = true;
    window.clearInterval(activeCapture.timer);
    activeCapture.processor.disconnect();
    activeCapture.source.disconnect();
    activeCapture.mute.disconnect();
    microphoneStream?.getTracks().forEach((track) => track.stop());
    microphoneStream = null;
    const blob = encodeMono16kWav(activeCapture.buffers, activeCapture.context.sampleRate);
    const resolve = activeCapture.resolve;
    const context = activeCapture.context;
    activeCapture = null;
    $("countdown").textContent = "";
    context.close().catch(() => {});
    resolve(blob);
  }

  async function captureAudio() {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!navigator.mediaDevices?.getUserMedia || !AudioContextClass) throw new Error(say("mic_permission"));
    microphoneStream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    const context = new AudioContextClass({ sampleRate: 16000 });
    await context.resume();
    const source = context.createMediaStreamSource(microphoneStream);
    const processor = context.createScriptProcessor(4096, 1, 1);
    const mute = context.createGain();
    mute.gain.value = 0;
    const buffers = [];
    processor.onaudioprocess = (event) => buffers.push(new Float32Array(event.inputBuffer.getChannelData(0)));
    source.connect(processor);
    processor.connect(mute);
    mute.connect(context.destination);
    soundCue("listening");
    setMicState("listening");
    let seconds = 30;
    $("countdown").textContent = say("countdown", { seconds });
    const blobPromise = new Promise((resolve) => {
      activeCapture = { context, source, processor, mute, buffers, resolve, finished: false, timer: null };
      activeCapture.timer = window.setInterval(() => {
        seconds -= 1;
        if (seconds <= 0) finishCapture();
        else $("countdown").textContent = say("countdown", { seconds });
      }, 1000);
    });
    return blobPromise;
  }

  async function hasSpeech(blob) {
    if (blob.size <= 44) return false;
    const bytes = new DataView(await blob.arrayBuffer());
    let peak = 0;
    for (let offset = 44; offset + 1 < bytes.byteLength; offset += 2) {
      peak = Math.max(peak, Math.abs(bytes.getInt16(offset, true) / 32768));
    }
    return peak > 0.004;
  }

  function numberText(value) {
    if (value === null || value === undefined) return "";
    const number = Number(value);
    return Number.isFinite(number) ? new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(number) : String(value);
  }

  function renderFacts(facts) {
    const list = $("fact-list");
    list.replaceChildren();
    let count = 0;
    const rows = [
      ["sold", "🛍️"], ["spent", "🧾"], ["owed_to_me", "💰"], ["dues_paid", "✅"],
    ];
    for (const [kind, icon] of rows) {
      for (const entry of facts?.[kind] || []) {
        count += 1;
        const item = document.createElement("li");
        const heading = document.createElement("strong");
        heading.innerHTML = `<span class="fact-icon" aria-hidden="true">${icon}</span>`;
        heading.append(document.createTextNode(say(`fact_${kind}`)));
        item.append(heading);
        const fields = [];
        for (const [key, label] of [["item", "label_item"], ["person", "label_person"], ["quantity", "label_quantity"], ["unit", "label_unit"], ["unit_price", "label_unit_price"], ["amount", "label_amount"]]) {
          if (entry[key] !== null && entry[key] !== undefined && entry[key] !== "") {
            fields.push(`${say(label)}: ${key.includes("price") || key === "amount" ? `₹${numberText(entry[key])}` : numberText(entry[key])}`);
          }
        }
        const detail = document.createElement("p");
        detail.textContent = fields.join(" · ");
        item.append(detail);
        list.append(item);
      }
    }
    if (!count) {
      const item = document.createElement("li");
      item.textContent = say("no_facts");
      list.append(item);
    }
  }

  function renderDetails(data) {
    const list = $("details-list");
    list.replaceChildren();
    const labels = {
      stt: "timing_stt", extract: "timing_extract", save: "timing_save",
      insight: "timing_insight", planner: "timing_planner", rewrite: "timing_rewrite",
      tts: "timing_tts", total: "timing_total",
    };
    for (const [key, value] of Object.entries(data.timings_ms || {})) {
      const term = document.createElement("dt");
      const description = document.createElement("dd");
      term.textContent = say(labels[key] || "timing_total");
      description.textContent = `${numberText(value)} ms`;
      list.append(term, description);
    }
    const costTerm = document.createElement("dt");
    const costValue = document.createElement("dd");
    costTerm.textContent = say("cost");
    costValue.textContent = `₹${numberText(data.estimated_cost_inr)}`;
    list.append(costTerm, costValue);
    const incompleteTerm = document.createElement("dt");
    const incompleteValue = document.createElement("dd");
    incompleteTerm.textContent = say("incomplete");
    incompleteValue.textContent = numberText(data.incomplete_count || 0);
    list.append(incompleteTerm, incompleteValue);
  }

  async function playReply(audioB64) {
    if (!audioB64) {
      setMicState("ready");
      return;
    }
    if (replyAudio) URL.revokeObjectURL(replyAudio.src);
    const raw = atob(audioB64);
    const bytes = new Uint8Array(raw.length);
    for (let index = 0; index < raw.length; index += 1) bytes[index] = raw.charCodeAt(index);
    replyAudio = new Audio(URL.createObjectURL(new Blob([bytes], { type: "audio/wav" })));
    setMicState("speaking");
    replyAudio.onended = () => setMicState("ready");
    try {
      await replyAudio.play();
      $("replay-audio").hidden = true;
    } catch (_error) {
      $("replay-audio").hidden = false;
      setMicState("ready");
    }
  }

  async function undoLastTurn() {
    if (!window.confirm(say("undo_confirm"))) return;
    try {
      const result = await requestJson("/api/undo", {
        browser_token: localStorage.getItem(TOKEN_KEY),
      });
      $("undo-status").textContent = result.text || say("undo_done");
      $("undo-button").hidden = true;
      $("readback-block").hidden = true;
      $("insight-text").textContent = "";
      await refreshCard();
    } catch (error) {
      $("undo-status").textContent = error.message || say("undo_nothing");
    }
  }

  async function refreshCard() {
    const slug = localStorage.getItem(SLUG_KEY);
    if (!slug) {
      $("card-status").textContent = say("card_not_shared");
      $("card-preview").hidden = true;
      return;
    }
    try {
      const response = await fetch(`/api/card/${encodeURIComponent(slug)}`, { headers: requestHeaders() });
      const card = await response.json();
      if (!response.ok) throw new Error(say("generic_error"));
      const shared = Boolean(card.shared);
      $("card-share-enable").hidden = shared;
      $("card-share-disable").hidden = !shared;
      $("card-preview").hidden = !shared;
      if (!shared) {
        $("card-status").textContent = say("card_not_shared");
        return;
      }
      const link = `/card/${encodeURIComponent(slug)}`;
      $("card-link").href = link;
      $("card-link").textContent = `${say("card_link_label")}: ${window.location.origin}${link}`;
      $("card-qr").src = `/api/card/${encodeURIComponent(slug)}/qr?refresh=${Date.now()}`;
      $("card-demo-badge").hidden = !card.demo_badge;
      $("card-demo-badge").textContent = card.demo_badge || "";
      $("card-status").textContent = say("card_status_label");
    } catch (error) {
      $("card-status").textContent = error.message || say("generic_error");
      $("card-preview").hidden = true;
    }
  }

  async function setCardSharing(shared) {
    if (!window.confirm(say("card_share_confirm"))) return;
    try {
      const result = await requestJson("/api/card/share", {
        browser_token: localStorage.getItem(TOKEN_KEY),
        pin: $("card-pin").value,
        shared,
      });
      $("card-status").textContent = result.text || say("card_status_label");
      $("card-pin").value = "";
      await refreshCard();
    } catch (error) {
      $("card-status").textContent = error.message || say("generic_error");
    }
  }

  function showTurn(data) {
    $("results").hidden = false;
    $("transcript").textContent = data.transcript || "";
    renderFacts(data.facts || {});
    const insight = data.insight || {};
    $("insight-text").textContent = insight.text || say("generic_error");
    $("readback-status").textContent = "";
    renderDetails(data);
    if (insight.rule === "insufficient_data") $("insight-text").dataset.rule = "insufficient_data";
    else delete $("insight-text").dataset.rule;
  }

  function addBubble(role, text, audioB64 = "") {
    if (!text) return;
    const bubble = document.createElement("article");
    bubble.className = "conversation-bubble " + (role === "you" ? "bubble-you" : "bubble-saakh");
    bubble.setAttribute("aria-label", say(role === "you" ? "speaker_you" : "speaker_saakh") + ": " + text);
    const speaker = document.createElement("strong");
    speaker.className = "bubble-speaker";
    speaker.textContent = say(role === "you" ? "speaker_you" : "speaker_saakh");
    const content = document.createElement("p");
    content.textContent = text;
    bubble.append(speaker, content);
    if (role === "saakh" && audioB64) {
      const replay = document.createElement("button");
      replay.type = "button";
      replay.className = "secondary-button bubble-replay";
      replay.textContent = say("replay_audio");
      replay.setAttribute("aria-label", say("replay_audio"));
      replay.addEventListener("click", () => {
        const raw = atob(audioB64);
        const bytes = new Uint8Array(raw.length);
        for (let index = 0; index < raw.length; index += 1) bytes[index] = raw.charCodeAt(index);
        const player = new Audio(URL.createObjectURL(new Blob([bytes], { type: "audio/wav" })));
        player.addEventListener("ended", () => URL.revokeObjectURL(player.src), { once: true });
        player.play().catch(() => {});
      });
      bubble.append(replay);
    }
    $("conversation-log").append(bubble);
    bubble.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  function renderChips(chips) {
    const container = $("conversation-chips");
    container.replaceChildren();
    for (const chip of chips || []) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "chip-button secondary-button";
      button.textContent = chip.text;
      button.dataset.chipId = chip.id;
      button.addEventListener("click", () => sendConversationText(chip.text));
      container.append(button);
    }
  }

  async function handleConversation(data) {
    if (data.session_id) sessionId = data.session_id;
    if (data.transcript) addBubble("you", data.transcript);
    addBubble("saakh", data.reply_text || say("generic_error"), data.audio_b64 || "");
    renderChips(data.chips || []);
    if (data.verifier_status) {
      $("verifier-badge").hidden = false;
      $("verifier-badge").dataset.status = data.verifier_status === "verified" ? "verified" : "fallback";
      $("verifier-badge").textContent = data.verifier_status === "verified"
        ? say("verifier_verified") : say("verifier_fallback");
      const showRewrite = language !== "en-IN" && Boolean(data.rewrite_status);
      $("rewrite-badge").hidden = !showRewrite;
      if (showRewrite) {
        const rewriteKey = data.rewrite_status === "verified" ? "rewrite_verified"
          : data.rewrite_status === "direct_native" ? "rewrite_native" : "rewrite_fallback";
        $("rewrite-badge").dataset.status = data.rewrite_status === "verified" ? "verified" : "fallback";
        $("rewrite-badge").textContent = say(rewriteKey);
      }
    }
    if (data.saved_entry_count > 0) {
      $("undo-button").hidden = false;
      $("undo-status").textContent = "";
    }
    if (data.facts_pending) {
      $("results").hidden = false;
      $("readback-block").hidden = false;
      $("transcript").textContent = data.transcript || "";
      renderFacts(data.facts_pending);
      $("readback-status").textContent = "";
    } else {
      $("readback-block").hidden = true;
    }
    if (data.discarded) $("results").hidden = true;
    if (data.insight) {
      $("results").hidden = false;
      $("insight-text").textContent = data.insight.text || data.reply_text;
      if (data.insight.rule === "insufficient_data") $("insight-text").dataset.rule = "insufficient_data";
      else delete $("insight-text").dataset.rule;
    }
    renderDetails({
      timings_ms: data.timings_ms || {}, estimated_cost_inr: data.estimated_cost_inr || 0,
      incomplete_count: data.incomplete_count || 0,
    });
    soundCue("success");
    await playReply(data.audio_b64);
    if (data.saved_entry_count > 0 || data.discarded) await refreshCard();
  }

  async function postConversation(payload, audioBlob = null) {
    let response;
    if (audioBlob) {
      const form = new FormData();
      form.append("audio", audioBlob, "saakh-note.wav");
      form.append("browser_token", localStorage.getItem(TOKEN_KEY) || "");
      form.append("language", language);
      form.append("mode", language === "en-IN" ? "transcribe" : "codemix");
      if (sessionId) form.append("session_id", sessionId);
      response = await fetch("/api/converse", { method: "POST", headers: requestHeaders(), body: form });
    } else {
      response = await fetch("/api/converse", {
        method: "POST",
        headers: { ...requestHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({
          ...payload, browser_token: localStorage.getItem(TOKEN_KEY) || "",
          language, session_id: sessionId,
        }),
      });
    }
    const data = await response.json().catch(() => ({}));
    if (response.status === 428 || data.needs_consent) {
      showConsent(localError(data, "needs_consent"));
      return null;
    }
    if (!response.ok || data.ok === false) throw new Error(localError(data));
    return data;
  }

  async function beginConversation() {
    sessionId = null;
    $("conversation-log").replaceChildren();
    $("conversation-chips").replaceChildren();
    try {
      const data = await postConversation({ text: "" });
      if (data) await handleConversation(data);
      await refreshCard();
    } catch (error) {
      if (PUSHBACK_DEMO_REQUESTED) await showOfflinePushbackDemo("fallback");
      else $("state").textContent = error.message || say("generic_error");
    }
  }

  async function sendConversationText(text) {
    if (!text) return;
    addBubble("you", text);
    setMicState("thinking");
    soundCue("thinking");
    try {
      const data = await postConversation({ text });
      if (data) {
        data.transcript = "";
        await handleConversation(data);
      }
    } catch (error) {
      setMicState("ready");
      if (PUSHBACK_DEMO_REQUESTED) await showOfflinePushbackDemo("fallback");
      else $("state").textContent = error.message || say("generic_error");
    }
  }

  async function uploadTurn(blob) {
    if (!await hasSpeech(blob)) throw new Error(say("empty_audio"));
    const data = await postConversation({}, blob);
    if (data) await handleConversation(data);
  }

  async function startTurn() {
    if (offlineDemoActive) return;
    if (!localStorage.getItem(TOKEN_KEY)) {
      showConsent(say("needs_consent"));
      return;
    }
    $("replay-audio").hidden = true;
    try {
      const blob = await captureAudio();
      if (activeCapture) finishCapture();
      if (!await hasSpeech(blob)) throw new Error(say("empty_audio"));
      setMicState("thinking");
      $("countdown").textContent = "";
      soundCue("thinking");
      await uploadTurn(blob);
    } catch (error) {
      microphoneStream?.getTracks().forEach((track) => track.stop());
      microphoneStream = null;
      setMicState("ready");
      if (PUSHBACK_DEMO_REQUESTED) await showOfflinePushbackDemo("fallback");
      else $("state").textContent = error.message || say("generic_error");
    }
  }

  async function submitPin(event) {
    event.preventDefault();
    const payload = {
      channel: "browser", browser_token: localStorage.getItem(TOKEN_KEY),
      pin: $("new-pin").value, current_pin: $("current-pin").value || null,
    };
    try {
      const response = await requestJson("/api/pin", payload);
      $("pin-status").textContent = response.text || say("generic_error");
      $("pin-form").reset();
    } catch (error) {
      $("pin-status").textContent = error.message || say("generic_error");
    }
  }

  async function submitDelete(event) {
    event.preventDefault();
    if (!window.confirm(say("delete_confirm"))) return;
    try {
      const response = await requestJson("/api/delete-my-data", {
        channel: "browser", browser_token: localStorage.getItem(TOKEN_KEY),
        pin: $("delete-pin").value,
      });
      localStorage.removeItem(TOKEN_KEY);
      $("delete-status").textContent = response.text || say("generic_error");
      $("delete-form").reset();
      showConsent(say("consent_declined"));
    } catch (error) {
      $("delete-status").textContent = error.message || say("generic_error");
    }
  }

  function init() {
    fetch("/web/i18n.json").then((response) => response.json()).then((dictionary) => {
      window.saakhStrings = dictionary;
      for (const button of document.querySelectorAll("[data-language]")) {
        button.addEventListener("click", () => activateLanguage(button.dataset.language));
      }
      $("hear-consent").addEventListener("click", speakConsent);
      $("agree-consent").addEventListener("click", agreeToConsent);
      $("decline-consent").addEventListener("click", declineConsent);
      $("offline-demo-button").addEventListener("click", () => showOfflinePushbackDemo("manual"));
      $("change-language").addEventListener("click", () => showPanel($("language-picker")));
      $("mic-button").addEventListener("click", () => activeCapture ? finishCapture() : startTurn());
      $("stop-button").addEventListener("click", finishCapture);
      $("replay-audio").addEventListener("click", () => replyAudio?.play().catch(() => {}));
      $("readback-yes").addEventListener("click", () => sendConversationText(say("confirm_yes_value")));
      $("readback-no").addEventListener("click", () => sendConversationText(say("confirm_no_value")));
      $("undo-button").addEventListener("click", undoLastTurn);
      $("card-share-enable").addEventListener("click", () => setCardSharing(true));
      $("card-share-disable").addEventListener("click", () => setCardSharing(false));
      $("card-print").addEventListener("click", () => window.print());
      $("talk-person").addEventListener("click", () => { $("person-message").textContent = say("person_placeholder"); });
      $("pin-form").addEventListener("submit", submitPin);
      $("delete-form").addEventListener("submit", submitDelete);
      const saved = localStorage.getItem(LANGUAGE_KEY);
      if (saved && LANGUAGE_CODES.includes(saved)) activateLanguage(saved);
      else {
        document.documentElement.lang = "en";
        strings = dictionary["en-IN"];
        applyLanguage("en-IN");
        showPanel($("language-picker"));
      }
      void ensurePushbackDemo();
    }).catch(() => {
      document.documentElement.lang = "en";
      showPanel($("language-picker"));
    });
  }

  init();
  window.encodeMono16kWav = encodeMono16kWav;
})();
