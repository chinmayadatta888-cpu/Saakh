"use strict";

const TOKEN_KEY = "saakh.browser_token.v1";
const AUDIO_RATE = 16000;
const MAX_SECONDS = 30;
const CONSENT_TA = "வணக்கம், நான் சாக், ஒரு செயற்கை நுண்ணறிவு உதவியாளர். உங்களுக்கு உதவ, உங்கள் வணிகத்தைப் பற்றி நீங்கள் சொல்வதைச் சேமிப்பேன். உங்கள் பதிவை யார் பார்க்கலாம் என்பதை நீங்கள் மட்டுமே முடிவு செய்வீர்கள். எந்த நேரத்திலும் எல்லாவற்றையும் நீக்கச் சொல்லலாம். நீங்கள் ஒப்புக்கொண்டால், ஆம் என்று சொல்லுங்கள்.";

const $ = (selector) => document.querySelector(selector);
const consentPanel = $("#consent-panel");
const callPanel = $("#call-panel");
const consentStatus = $("#consent-status");
const pageMessage = $("#page-message");
const stateTa = $("#state-ta");
const stateEn = $("#state-en");
const micButton = $("#mic-button");
const actionLabel = $("#action-label");
const countdownWrap = $("#countdown-wrap");
const countdown = $("#countdown");
const helperText = $("#helper-text");
const results = $("#results");
const phoneMock = $("#phone-mock");

const stateWords = {
  ready: ["பேசத் தயாராக உள்ளது", "Ready to talk"],
  listening: ["கேட்கிறேன்…", "Listening…"],
  thinking: ["யோசிக்கிறேன்…", "Thinking…"],
  speaking: ["பதில் சொல்கிறேன்…", "Speaking…"],
};

class FriendlyError extends Error {
  constructor(textTa, textEn) {
    super("Friendly request error");
    this.textTa = textTa;
    this.textEn = textEn;
  }
}

class FlowHandled extends Error {}

let currentState = "ready";
let pendingToken = null;
let audioContext = null;
let recorder = null;
let mediaStream = null;
let capturedParts = [];
let recordingStartedAt = 0;
let countdownTimer = null;
let stopTimer = null;
let replyBuffer = null;
let replySource = null;
let selectedReadback = null;

function readToken() {
  try { return window.localStorage.getItem(TOKEN_KEY); }
  catch { return null; }
}

function writeToken(token) {
  try {
    window.localStorage.setItem(TOKEN_KEY, token);
    return true;
  } catch {
    return false;
  }
}

function canStoreToken() {
  try {
    const probe = `${TOKEN_KEY}.check`;
    window.localStorage.setItem(probe, "ok");
    window.localStorage.removeItem(probe);
    return true;
  } catch {
    return false;
  }
}

function createBrowserToken() {
  if (!window.crypto || !window.crypto.getRandomValues) return null;
  const bytes = window.crypto.getRandomValues(new Uint8Array(32));
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return window.btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function removeToken() {
  try { window.localStorage.removeItem(TOKEN_KEY); } catch { /* Storage may be disabled. */ }
}

function setMessage(node, textTa = "", textEn = "") {
  const parts = [textTa, textEn].filter(Boolean);
  node.textContent = parts.join(" ");
}

function setState(name) {
  currentState = name;
  const [ta, en] = stateWords[name];
  stateTa.textContent = ta;
  stateEn.textContent = en;
  countdownWrap.hidden = name !== "listening";
  phoneMock.classList.toggle("is-ringing", name === "listening");
  micButton.disabled = name === "thinking" || name === "speaking";
  if (name === "listening") {
    actionLabel.textContent = "நிறுத்து / Finish speaking";
    micButton.setAttribute("aria-label", "பதிவை நிறுத்தவும் / Stop recording");
  } else if (name === "thinking" || name === "speaking") {
    actionLabel.textContent = name === "thinking" ? "சிறிது காத்திருங்கள் / Please wait" : "பதில் வருகிறது / Reply playing";
    micButton.setAttribute("aria-label", stateWords[name].join(" / "));
  } else {
    actionLabel.textContent = "பேசத் தொடங்கு / Start talking";
    micButton.setAttribute("aria-label", "பேசத் தொடங்க மைக்ரோஃபோனை அழுத்தவும் / Press microphone to talk");
  }
}

function showConsent(token = null) {
  pendingToken = token || readToken();
  consentPanel.hidden = false;
  callPanel.hidden = true;
  consentStatus.textContent = "";
  if (pendingToken) setMessage(consentStatus, "தொடர்வதற்கு முன் ஒப்புதலை மீண்டும் உறுதிப்படுத்தவும்.", "Please confirm consent again before continuing.");
}

function showCallPage() {
  consentPanel.hidden = true;
  callPanel.hidden = false;
  setState("ready");
}

async function postJson(path, payload) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  } catch {
    throw new FriendlyError("இணைப்பு கிடைக்கவில்லை. இணையத்தைச் சரிபார்த்து மீண்டும் முயற்சிக்கவும்.", "Saakh could not connect. Check the internet connection and try again.");
  }
  let data = {};
  try { data = await response.json(); } catch { /* Use a fixed friendly fallback below. */ }
  if (response.status === 428 || data.needs_consent === true || data.rule === "needs_consent") {
    showConsent(readToken());
    throw new FlowHandled();
  }
  if (!response.ok) {
    throw new FriendlyError(
      data.text_ta || "கோரிக்கையை முடிக்க முடியவில்லை. மீண்டும் முயற்சிக்கவும்.",
      data.text_en || "We could not complete that request. Please try again.",
    );
  }
  return data;
}

function speakTamil(text) {
  if (!("speechSynthesis" in window) || !("SpeechSynthesisUtterance" in window)) {
    setMessage(consentStatus, "உங்கள் திரையில் உள்ள ஒப்புதல் செய்தியைப் படிக்கவும்.", "Please read the consent notice on screen; speech playback is unavailable in this browser.");
    return;
  }
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = "ta-IN";
  utterance.rate = 0.88;
  window.speechSynthesis.speak(utterance);
}

$("#consent-listen").addEventListener("click", () => speakTamil(CONSENT_TA));

$("#consent-accept").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    if (!canStoreToken()) {
      throw new FriendlyError("இந்த உலாவியில் தனிப்பட்ட அணுகலைப் பாதுகாப்பாகச் சேமிக்க முடியவில்லை. உலாவி சேமிப்பகத்தை இயக்கி மீண்டும் முயற்சிக்கவும்.", "This browser cannot securely keep the private access token. Enable browser storage and try again.");
    }
    const browserToken = pendingToken || readToken() || createBrowserToken();
    if (!browserToken) {
      throw new FriendlyError("இந்த உலாவியில் பாதுகாப்பான token உருவாக்க முடியவில்லை.", "This browser could not create a secure access token.");
    }
    const payload = { channel: "browser", consent: true, browser_token: browserToken };
    const response = await postJson("/api/consent", payload);
    if (!response.accepted || !response.browser_token || !writeToken(response.browser_token)) {
      throw new FriendlyError("தனிப்பட்ட அணுகலைச் சேமிக்க முடியவில்லை. உதவி தேவைப்பட்டால் ஆதரவைத் தொடர்புகொள்ளவும்.", "The private access token could not be saved. Contact support for help.");
    }
    pendingToken = response.browser_token;
    setMessage(consentStatus, "நன்றி. இப்போது பேசலாம்.", "Thank you. You can start talking now.");
    showCallPage();
  } catch (error) {
    if (!(error instanceof FlowHandled)) {
      const friendly = error instanceof FriendlyError ? error : new FriendlyError("ஒப்புதலைச் சேமிக்க முடியவில்லை. மீண்டும் முயற்சிக்கவும்.", "Consent could not be saved. Please try again.");
      setMessage(consentStatus, friendly.textTa, friendly.textEn);
    }
  } finally {
    button.disabled = false;
  }
});

$("#consent-decline").addEventListener("click", async () => {
  try {
    const response = await postJson("/api/consent", { channel: "browser", consent: false });
    pendingToken = null;
    setMessage(consentStatus, response.text_ta, response.text_en);
  } catch (error) {
    if (!(error instanceof FlowHandled)) {
      const friendly = error instanceof FriendlyError ? error : new FriendlyError("இப்போது தொடர முடியவில்லை.", "We could not continue just now.");
      setMessage(consentStatus, friendly.textTa, friendly.textEn);
    }
  }
});

function getAudioContext() {
  if (!audioContext) {
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) throw new FriendlyError("இந்த உலாவியில் ஒலி வசதி கிடைக்கவில்லை.", "Web Audio is not available in this browser.");
    audioContext = new AudioContextClass();
  }
  return audioContext;
}

function playCue(kind) {
  try {
    const context = getAudioContext();
    if (context.state === "suspended") context.resume();
    const patterns = {
      listening: [[660, 0], [880, 0.13]],
      thinking: [[390, 0]],
      success: [[780, 0], [1040, 0.13]],
    };
    const notes = patterns[kind] || [];
    for (const [frequency, offset] of notes) {
      const oscillator = context.createOscillator();
      const gain = context.createGain();
      const start = context.currentTime + offset;
      oscillator.type = "sine";
      oscillator.frequency.value = frequency;
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(kind === "thinking" ? 0.035 : 0.07, start + 0.025);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + (kind === "thinking" ? 0.28 : 0.16));
      oscillator.connect(gain);
      gain.connect(context.destination);
      oscillator.start(start);
      oscillator.stop(start + (kind === "thinking" ? 0.3 : 0.18));
    }
  } catch { /* Cues are optional; the screen and voice remain available. */ }
}

function secureContextMessage() {
  if (!window.isSecureContext) {
    return new FriendlyError("மடிக்கணினியில் http://localhost:8000 திறக்கவும். தொலைபேசியில் மைக்ரோஃபோனுக்கு HTTPS தேவை.", "On a laptop, open http://localhost:8000. A phone browser needs HTTPS for microphone access.");
  }
  return new FriendlyError("மைக்ரோஃபோன் வசதி கிடைக்கவில்லை. localhost-ஐப் பயன்படுத்தவும் அல்லது வேறு உலாவியில் முயற்சிக்கவும்.", "Microphone access is unavailable. Use localhost or try another browser.");
}

function microphoneError(error) {
  if (error && (error.name === "NotAllowedError" || error.name === "PermissionDeniedError")) {
    return new FriendlyError("மைக்ரோஃபோன் அனுமதியை Allow செய்யவும். மறுத்திருந்தால், இந்த தளத்தின் உலாவி அனுமதியில் Microphone-ஐ Allow செய்து மீண்டும் அழுத்தவும்.", "Allow microphone access for this site. If you denied it earlier, open this site's browser permissions, allow Microphone, and tap again.");
  }
  if (error && error.name === "NotFoundError") {
    return new FriendlyError("மைக்ரோஃபோன் கண்டுபிடிக்கப்படவில்லை. இணைக்கப்பட்ட மைக்ரோஃபோனைத் தேர்ந்தெடுத்து மீண்டும் முயற்சிக்கவும்.", "No microphone was found. Connect or select a microphone and try again.");
  }
  return new FriendlyError("மைக்ரோஃபோனைத் தொடங்க முடியவில்லை. அனுமதியைச் சரிபார்த்து மீண்டும் முயற்சிக்கவும்.", "The microphone could not start. Check its permission and try again.");
}

function chooseRecorderOptions() {
  if (!window.MediaRecorder) throw new FriendlyError("இந்த உலாவியில் ஒலிப்பதிவு கிடைக்கவில்லை. புதுப்பிக்கப்பட்ட Chrome, Edge அல்லது Safari-ல் திறக்கவும்.", "Recording is unavailable in this browser. Open this page in an up-to-date Chrome, Edge, or Safari.");
  const candidates = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"];
  const mimeType = candidates.find((type) => MediaRecorder.isTypeSupported(type));
  return mimeType ? { mimeType } : {};
}

async function startCapture() {
  if (currentState === "listening") {
    stopCapture();
    return;
  }
  if (currentState !== "ready") return;
  const token = readToken();
  if (!token) {
    showConsent();
    return;
  }
  if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    const friendly = secureContextMessage();
    setMessage(pageMessage, friendly.textTa, friendly.textEn);
    return;
  }
  results.hidden = true;
  setMessage(pageMessage, "மைக்ரோஃபோன் அனுமதியைத் தேர்ந்தெடுக்கவும்.", "Allow microphone access when the browser asks.");
  try {
    const context = getAudioContext();
    await context.resume();
    mediaStream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }, video: false });
    capturedParts = [];
    recorder = new MediaRecorder(mediaStream, chooseRecorderOptions());
    recorder.addEventListener("dataavailable", (event) => {
      if (event.data && event.data.size > 0) capturedParts.push(event.data);
    });
    recorder.addEventListener("stop", () => {
      clearInterval(countdownTimer);
      clearTimeout(stopTimer);
      if (mediaStream) mediaStream.getTracks().forEach((track) => track.stop());
      mediaStream = null;
      const blob = new Blob(capturedParts, { type: recorder && recorder.mimeType ? recorder.mimeType : "audio/webm" });
      recorder = null;
      capturedParts = [];
      void processCapture(blob, token);
    }, { once: true });
    recorder.start(250);
    recordingStartedAt = Date.now();
    setState("listening");
    setMessage(pageMessage, "", "");
    updateCountdown();
    countdownTimer = window.setInterval(updateCountdown, 200);
    stopTimer = window.setTimeout(stopCapture, MAX_SECONDS * 1000);
    playCue("listening");
  } catch (error) {
    if (mediaStream) mediaStream.getTracks().forEach((track) => track.stop());
    mediaStream = null;
    recorder = null;
    setState("ready");
    const friendly = error instanceof FriendlyError ? error : microphoneError(error);
    setMessage(pageMessage, friendly.textTa, friendly.textEn);
  }
}

function updateCountdown() {
  const elapsed = (Date.now() - recordingStartedAt) / 1000;
  const remaining = Math.max(0, Math.ceil(MAX_SECONDS - elapsed));
  countdown.textContent = `00:${String(remaining).padStart(2, "0")}`;
  if (remaining === 0) stopCapture();
}

function stopCapture() {
  if (recorder && recorder.state !== "inactive") {
    clearInterval(countdownTimer);
    clearTimeout(stopTimer);
    setState("thinking");
    setMessage(pageMessage, "ஒலியைத் தயார் செய்கிறேன்…", "Preparing your audio…");
    playCue("thinking");
    recorder.stop();
  }
}

function monoSamples(audioBuffer) {
  const channels = [];
  for (let channel = 0; channel < audioBuffer.numberOfChannels; channel += 1) channels.push(audioBuffer.getChannelData(channel));
  const length = audioBuffer.length;
  const mono = new Float32Array(length);
  for (let i = 0; i < length; i += 1) {
    let sum = 0;
    for (const samples of channels) sum += samples[i];
    mono[i] = sum / channels.length;
  }
  const outputLength = Math.min(Math.floor(length * AUDIO_RATE / audioBuffer.sampleRate), MAX_SECONDS * AUDIO_RATE);
  const output = new Float32Array(outputLength);
  const ratio = audioBuffer.sampleRate / AUDIO_RATE;
  for (let i = 0; i < outputLength; i += 1) {
    const position = i * ratio;
    const left = Math.floor(position);
    const right = Math.min(left + 1, length - 1);
    const fraction = position - left;
    output[i] = mono[left] * (1 - fraction) + mono[right] * fraction;
  }
  return output;
}

function encodeMono16kWav(samples) {
  const bytesPerSample = 2;
  const dataBytes = samples.length * bytesPerSample;
  const buffer = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buffer);
  const writeText = (offset, text) => { for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i)); };
  writeText(0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  writeText(8, "WAVE");
  writeText(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, AUDIO_RATE, true);
  view.setUint32(28, AUDIO_RATE * bytesPerSample, true);
  view.setUint16(32, bytesPerSample, true);
  view.setUint16(34, 16, true);
  writeText(36, "data");
  view.setUint32(40, dataBytes, true);
  let offset = 44;
  for (const sample of samples) {
    const clipped = Math.max(-1, Math.min(1, sample));
    view.setInt16(offset, clipped < 0 ? clipped * 0x8000 : clipped * 0x7fff, true);
    offset += bytesPerSample;
  }
  return new Blob([buffer], { type: "audio/wav" });
}

async function toMono16kWav(recording) {
  if (!recording || recording.size === 0) throw new FriendlyError("குரல் கேட்கவில்லை. மைக்ரோஃபோனை அருகில் வைத்து ஒரு விற்பனை அல்லது செலவைச் சொல்லி மீண்டும் முயற்சிக்கவும்.", "I did not hear any speech. Move closer to the microphone, say one sale or expense, and try again.");
  const context = getAudioContext();
  const encoded = await recording.arrayBuffer();
  const decoded = await context.decodeAudioData(encoded.slice(0));
  const samples = monoSamples(decoded);
  if (samples.length === 0) throw new FriendlyError("ஒலியைப் படிக்க முடியவில்லை. ஒரு குறுகிய வாக்கியத்தைப் பதிவு செய்யவும்.", "The audio could not be decoded. Record one short sentence and try again.");
  return encodeMono16kWav(samples);
}

async function processCapture(recording, token) {
  try {
    const wav = await toMono16kWav(recording);
    const form = new FormData();
    form.append("audio", wav, "saakh-note.wav");
    form.append("browser_token", token);
    form.append("mode", "codemix");
    const response = await fetch("/api/turn", { method: "POST", body: form });
    let data = {};
    try { data = await response.json(); } catch { /* Use a friendly fixed message below. */ }
    if (response.status === 428 || data.needs_consent === true || data.rule === "needs_consent") {
      showConsent(token);
      throw new FlowHandled();
    }
    if (!response.ok) {
      throw new FriendlyError(
        data.text_ta || "உங்கள் குரலைப் புரிந்துகொள்ள முடியவில்லை. ஒரு விற்பனை அல்லது செலவைச் சொல்லி மீண்டும் முயற்சிக்கவும்.",
        data.text_en || "We could not understand that note. Say one sale or expense and try again.",
      );
    }
    renderResult(data);
    setMessage(pageMessage, "குறிப்பு முடிந்தது.", "Your note is ready.");
    playCue("success");
    await playReply(data.audio_b64);
  } catch (error) {
    if (!(error instanceof FlowHandled)) {
      const friendly = error instanceof FriendlyError ? error : new FriendlyError(
        "ஒலியை அனுப்ப முடியவில்லை. மைக்ரோஃபோனைச் சரிபார்த்து ஒரு குறுகிய வாக்கியத்தை மீண்டும் சொல்லுங்கள்.",
        "We could not send the audio. Check the microphone and try one short sentence again.",
      );
      setMessage(pageMessage, friendly.textTa, friendly.textEn);
    }
    if (currentState !== "ready") setState("ready");
  }
}

function money(value) {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return "தொகை தெளிவில்லை / Amount unclear";
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(amount);
}

function addFact(icon, ta, en, detail, amount) {
  const row = document.createElement("div");
  row.className = "fact-row";
  const iconNode = document.createElement("span");
  iconNode.className = "fact-icon";
  iconNode.setAttribute("aria-hidden", "true");
  iconNode.textContent = icon;
  const description = document.createElement("div");
  const kind = document.createElement("p");
  kind.className = "fact-kind";
  kind.textContent = `${ta} / ${en}`;
  const detailNode = document.createElement("p");
  detailNode.className = "fact-detail";
  detailNode.textContent = detail || "";
  description.append(kind, detailNode);
  const amountNode = document.createElement("p");
  amountNode.className = "fact-amount";
  amountNode.textContent = amount;
  row.append(iconNode, description, amountNode);
  $("#readback-facts").append(row);
}

function renderFacts(facts) {
  const container = $("#readback-facts");
  container.replaceChildren();
  let count = 0;
  for (const sale of (facts && facts.sold) || []) {
    const quantity = sale.quantity == null ? "" : `${sale.quantity}${sale.unit ? ` ${sale.unit}` : ""}`;
    const detail = [sale.item, quantity, sale.unit_price == null ? "" : `${money(sale.unit_price)} each`].filter(Boolean).join(" · ");
    addFact("🍲", "விற்பனை", "Sales", detail, sale.unit_price == null ? "தொகை தெளிவில்லை / Amount unclear" : `${money(sale.unit_price)} each`);
    count += 1;
  }
  for (const expense of (facts && facts.spent) || []) {
    addFact("🧺", "செலவு", "Spent", expense.item || "", expense.amount == null ? "தொகை தெளிவில்லை / Amount unclear" : money(expense.amount));
    count += 1;
  }
  for (const due of (facts && facts.owed_to_me) || []) {
    addFact("🤲", "வர வேண்டியது", "Owed to you", "", due.amount == null ? "தொகை தெளிவில்லை / Amount unclear" : money(due.amount));
    count += 1;
  }
  if (count === 0) {
    const empty = document.createElement("p");
    empty.className = "message";
    empty.textContent = "தெளிவான வணிகத் தொகை கிடைக்கவில்லை. ஒரு விற்பனை அல்லது செலவைத் தெளிவாகச் சொல்லுங்கள். / No clear business amount was heard. Please say one sale or expense clearly.";
    container.append(empty);
  }
}

function renderTimings(data) {
  const list = $("#timings-list");
  list.replaceChildren();
  const stages = data.timings_ms || {};
  for (const [stage, milliseconds] of Object.entries(stages)) {
    const item = document.createElement("li");
    item.textContent = `${stage}: ${milliseconds} ms`;
    list.append(item);
  }
  $("#cost-line").textContent = `மதிப்பிடப்பட்ட செலவு / Estimated cost: ${money(data.estimated_cost_inr)}`;
  $("#incomplete-line").textContent = `முழுமையற்ற விவரங்கள் / Incomplete details: ${Number(data.incomplete_count) || 0}`;
}

function renderResult(data) {
  results.hidden = false;
  $("#transcript").textContent = data.transcript || "தெளிவான சொற்கள் கிடைக்கவில்லை / No clear words were returned.";
  renderFacts(data.facts || {});
  selectedReadback = null;
  $("#readback-yes").setAttribute("aria-pressed", "false");
  $("#readback-no").setAttribute("aria-pressed", "false");
  setMessage($("#readback-message"), "", "");
  const insight = data.insight || {};
  $("#insight-ta").textContent = insight.text_ta || "";
  $("#insight-en").textContent = insight.text_en || "";
  const insufficient = $("#insufficient-note");
  insufficient.hidden = insight.rule !== "insufficient_data";
  if (insight.rule === "insufficient_data") {
    insufficient.textContent = "இன்னும் சில வணிக நாட்களின் பதிவுகள் தேவை. / More recorded business days are needed before a comparison is possible.";
  }
  $("#reply-again").hidden = !data.audio_b64;
  renderTimings(data);
  results.scrollIntoView({ behavior: "smooth", block: "start" });
}

$("#readback-yes").addEventListener("click", (event) => {
  selectedReadback = "yes";
  event.currentTarget.setAttribute("aria-pressed", "true");
  $("#readback-no").setAttribute("aria-pressed", "false");
  setMessage($("#readback-message"), "நன்றி. இந்தத் திரையில் உங்கள் உறுதிப்பாட்டைக் குறித்தேன்.", "Thank you. Your confirmation is marked on this screen.");
});

$("#readback-no").addEventListener("click", (event) => {
  selectedReadback = "no";
  event.currentTarget.setAttribute("aria-pressed", "true");
  $("#readback-yes").setAttribute("aria-pressed", "false");
  setMessage($("#readback-message"), "இந்த முன்மாதிரி குறிப்பை உடனே சேமிக்கிறது; தனிப் பதிவைத் திருத்த முடியாது. உதவி தேவைப்பட்டால் “ஒருவரிடம் பேச வேண்டும்” என்பதை அழுத்தவும்.", "This prototype saves the note as soon as it is processed and cannot edit one entry. Tap “Talk to a person” if you need help.");
});

function decodeBase64(base64) {
  const binary = window.atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes.buffer;
}

async function playReply(base64) {
  if (!base64) {
    setState("ready");
    return;
  }
  try {
    const context = getAudioContext();
    await context.resume();
    replyBuffer = await context.decodeAudioData(decodeBase64(base64));
    if (replySource) {
      try { replySource.stop(); } catch { /* It may already have ended. */ }
    }
    replySource = context.createBufferSource();
    replySource.buffer = replyBuffer;
    replySource.connect(context.destination);
    setState("speaking");
    replySource.onended = () => {
      replySource = null;
      if (currentState === "speaking") setState("ready");
    };
    replySource.start();
  } catch {
    setState("ready");
    setMessage(pageMessage, "பதில் தயார். மீண்டும் கேட்கும் பொத்தானை அழுத்தவும்.", "The reply is ready. Tap the replay button to hear it.");
  }
}

$("#reply-again").addEventListener("click", async () => {
  if (replyBuffer && audioContext) {
    try {
      await audioContext.resume();
      replySource = audioContext.createBufferSource();
      replySource.buffer = replyBuffer;
      replySource.connect(audioContext.destination);
      setState("speaking");
      replySource.onended = () => { replySource = null; setState("ready"); };
      replySource.start();
      return;
    } catch { /* Fall through to the friendly retry message. */ }
  }
  setMessage(pageMessage, "பதில் மீண்டும் கிடைக்கவில்லை. அடுத்த குறிப்பை முயற்சிக்கவும்.", "The reply could not be replayed. Please try another note.");
});

micButton.addEventListener("click", () => { void startCapture(); });

$("#person-help").addEventListener("click", () => {
  setMessage($("#person-help-message"), "மனித உதவி இந்த முன்மாதிரியில் இணைக்கப்படவில்லை. இது ஒரு விளக்கப் பொத்தான் மட்டும்.", "Live human support is not connected in this prototype. This button is a placeholder.");
});

$("#pin-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const token = readToken();
  if (!token) { showConsent(); return; }
  const pin = $("#new-pin").value;
  const currentPin = $("#current-pin").value;
  const payload = { channel: "browser", browser_token: token, pin };
  if (currentPin) payload.current_pin = currentPin;
  try {
    const response = await postJson("/api/pin", payload);
    setMessage($("#pin-message"), response.text_ta, response.text_en);
    $("#current-pin").value = "";
    $("#new-pin").value = "";
  } catch (error) {
    if (!(error instanceof FlowHandled)) {
      const friendly = error instanceof FriendlyError ? error : new FriendlyError("PIN-ஐ சேமிக்க முடியவில்லை.", "The PIN could not be saved.");
      setMessage($("#pin-message"), friendly.textTa, friendly.textEn);
    }
  }
});

$("#delete-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!$("#confirm-delete").checked) {
    setMessage($("#delete-message"), "நீக்குவதை உறுதிப்படுத்த பெட்டியைத் தேர்ந்தெடுக்கவும்.", "Tick the confirmation box to continue with deletion.");
    return;
  }
  const token = readToken();
  if (!token) { showConsent(); return; }
  try {
    const response = await postJson("/api/delete-my-data", {
      channel: "browser",
      browser_token: token,
      pin: $("#delete-pin").value,
    });
    setMessage($("#delete-message"), response.text_ta, response.text_en);
    removeToken();
    $("#delete-pin").value = "";
    pendingToken = null;
    window.setTimeout(() => showConsent(), 1200);
  } catch (error) {
    if (!(error instanceof FlowHandled)) {
      const friendly = error instanceof FriendlyError ? error : new FriendlyError("தரவை நீக்க முடியவில்லை.", "The data could not be deleted.");
      setMessage($("#delete-message"), friendly.textTa, friendly.textEn);
    }
  }
});

if (readToken()) showCallPage();
else showConsent();
