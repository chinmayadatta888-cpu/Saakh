// Turn-taking for a hands-free call. Pure logic: no DOM, audio, network or clock.
// Every method takes the time in ms and returns a list of actions for the caller to perform.
((root, factory) => {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.SaakhTurn = api;
})(typeof self === "undefined" ? globalThis : self, () => {
  "use strict";

  const CONFIG = Object.freeze({
    // Speech detection (Silero probability, 0 to 1).
    speechProb: 0.5,          // at or above: speech starts
    silenceProb: 0.35,        // below: silence, once the user is already speaking
    speechStartMs: 130,       // start of speech
    preRollMs: 300,           // audio kept from before the start, so the first word is whole
    minSpeechMs: 250,         // shorter sounds are ignored
    maxGapMs: 100,            // dips allowed inside a start-of-speech run
    shortWordMs: 800,         // a short word this soon before the start ("Wait, ...") is kept too

    // End of a turn.
    // People pause to think: raise endSilenceMs if Saakh answers too early, lower it if it feels slow.
    partialSilenceMs: 800,    // send to STT speculatively; about one STT round trip before the end
    endSilenceMs: 1300,       // the turn is over
    midThoughtExtraMs: 700,   // added when the transcript stops mid-thought
    maxUtteranceMs: 25000,    // Sarvam REST STT accepts up to 30 s
    maxParts: 4,              // longest monologue, in maxUtteranceMs pieces

    // Barge-in.
    bargeInMs: 350,           // sustained speech needed to interrupt
    bargeInProb: 0.75,
    loudnessHold: 0.6,        // per-frame decay that carries loudness across gaps in a word
    bargeInMinRms: 0.012,     // quietest sound that may interrupt
    bargeInEchoRatio: 2.5,    // how far above the learned echo level speech must be
    bargeInMaxRms: 0.06,      // the echo-based threshold never grows past this on its own
    bargeInGuardMs: 250,      // at playback start: learn the echo level, no interruption
    fadeMs: 60,
    postPlaybackIgnoreMs: 300,

    // Echo protection.
    echoSimilarity: 0.75,     // share of the transcript found in Saakh's last reply
    echoMinWords: 3,
    echoWindowMs: 700,        // only speech that began this soon after playback can be echo
    echoRaise: 1.6,           // threshold multiplier after each false trigger
    echoMaxRaise: 4,
    echoStrikesForHint: 2,

    // Opening of the call.
    graceMs: 1500,
  });

  const MID_THOUGHT = new Set([
    "and", "but", "because", "so", "then", "or", "if", "the", "a", "to", "with", "for", "um", "uh",
    "மற்றும்", "ஆனா", "ஆனால்", "அப்புறம்", "அதனால", "அதனால்", "ஏன்னா", "ஏனென்றால்", "அல்லது", "இல்லைன்னா", "வந்து",
    "మరియు", "కానీ", "కాని", "అయితే", "అందుకే", "ఎందుకంటే", "ఇంకా", "లేదా", "తర్వాత", "అంటే",
  ]);

  const words = (text) => (text || "").toLowerCase().split(/[^\p{L}\p{M}\p{N}]+/u).filter(Boolean);

  function endsMidThought(text) {
    const trimmed = (text || "").trim();
    if (!trimmed) return false;
    if (/(,|-|…|\.\.\.)$/.test(trimmed)) return true;
    if (/[?!]$/.test(trimmed)) return false;
    return MID_THOUGHT.has(words(trimmed).at(-1));
  }

  // Share of the transcript's words that appear, in order, in the reply.
  function echoScore(transcript, reply) {
    const heard = words(transcript);
    const said = words(reply);
    if (!heard.length || !said.length) return 0;
    let previous = new Array(said.length + 1).fill(0);
    for (const word of heard) {
      const row = [0];
      for (let i = 0; i < said.length; i += 1) {
        row.push(word === said[i] ? previous[i] + 1 : Math.max(previous[i + 1], row[i]));
      }
      previous = row;
    }
    return previous[said.length] / heard.length;
  }

  function createTurn(overrides = {}) {
    const config = { ...CONFIG, ...overrides };
    let state = "idle";
    let connected = false;
    let paused = false;
    let manual = false;
    let last = 0;             // time of the previous frame
    let run = null;           // a possible start of speech: { from, last, ms }
    let shortWord = null;     // the last run that was too short to count
    let ignoreUntil = 0;
    // Current utterance.
    let from = 0;
    let lastVoice = 0;
    let voicedMs = 0;
    let nextId = 1;
    let pendingId = null;     // speculative request that a resumed utterance cancels
    let parts = [];           // [{ id, text }] in order; text is null until STT answers
    let bargedIn = false;
    // Reply.
    let reply = "";
    let playbackStartedAt = 0;
    let playbackEndedAt = -Infinity;
    let echoLevel = 0;
    let loudness = 0;         // rms with a short hold
    let raise = 1;
    let strikes = 0;
    let thinkingAbout = null; // committed text that has had no reply yet
    // Opening.
    let opening = false;
    let graceUntil = 0;

    const listenState = () => (connected && !paused ? "listening" : "idle");

    function clearUtterance() {
      const actions = parts.filter((part) => part.text === null).map((part) => ({ type: "discard", id: part.id }));
      parts = [];
      pendingId = null;
      voicedMs = 0;
      run = null;
      shortWord = null;
      bargedIn = false;
      return actions;
    }

    // Extends or resets the run of speech frames; true once it is long enough.
    function sustained(t, dt, loud, needed) {
      if (loud) {
        if (!run) run = { from: t - dt, last: t, ms: 0 };
        run.ms += dt;
        run.last = t;
        return run.ms >= needed;
      }
      if (run && t - run.last > config.maxGapMs) { shortWord = run; run = null; }
      return false;
    }

    function beginUtterance(t, interrupted) {
      state = interrupted ? "interrupted" : "user_speaking";
      const near = shortWord && run.from - shortWord.last <= config.shortWordMs;
      from = (near ? shortWord.from : run.from) - config.preRollMs;
      shortWord = null;
      lastVoice = t;
      voicedMs = run.ms;
      bargedIn = interrupted;
      run = null;
    }

    function transcribe(to) {
      const id = nextId;
      nextId += 1;
      parts.push({ id, text: null });
      return { type: "transcribe", id, from, to };
    }

    function bargeInThreshold() {
      const learned = Math.min(echoLevel * config.bargeInEchoRatio, config.bargeInMaxRms);
      return Math.max(config.bargeInMinRms, learned) * raise;
    }

    function finish(t) {
      const text = parts.map((part) => part.text).filter(Boolean).join(" ").trim();
      const startedAt = from + config.preRollMs;
      const wasBargeIn = bargedIn;
      const ids = parts.map((part) => part.id);
      clearUtterance();
      // Nothing was really said: the interrupted question still deserves its answer.
      const abandon = () => {
        if (thinkingAbout !== null) {
          state = "thinking";
          return [{ ...thinkingAbout, type: "commit", again: true }];
        }
        state = listenState();
        return [];
      };
      if (!text) return [{ type: "empty" }, ...abandon()];
      const couldBeEcho = wasBargeIn || startedAt < playbackEndedAt + config.echoWindowMs;
      if (!manual && couldBeEcho && words(text).length >= config.echoMinWords
          && echoScore(text, reply) >= config.echoSimilarity) {
        const actions = [{ type: "drop_echo", text }];
        if (wasBargeIn) {
          strikes += 1;
          raise = Math.min(config.echoMaxRaise, raise * config.echoRaise);
          if (strikes === config.echoStrikesForHint) actions.push({ type: "headphones_hint" });
        }
        return [...actions, ...abandon()];
      }
      return commit(t, text, ids);
    }

    function commit(t, text, ids = []) {
      thinkingAbout = { text, ids, speechEnd: ids.length ? lastVoice : t, opening: opening ? "speech" : null };
      opening = false;
      state = "thinking";
      return [{ type: "commit", ...thinkingAbout }];
    }

    function tryFinish(t) {
      if (state !== "finalising" || parts.some((part) => part.text === null)) return [];
      if (manual) return finish(t);
      const text = parts.at(-1)?.text || "";
      const wait = config.endSilenceMs + (endsMidThought(text) ? config.midThoughtExtraMs : 0);
      return t - lastVoice >= wait ? finish(t) : [];
    }

    function interrupt(t) {
      const wasSpeaking = state === "saakh_speaking";
      const actions = [];
      if (wasSpeaking) {
        actions.push({ type: "stop_playback", fadeMs: config.fadeMs });
        playbackEndedAt = t;
      }
      actions.push({ type: "cancel_turn" });
      if (wasSpeaking) thinkingAbout = null;
      return actions;
    }

    function frame(t, { prob, rms }) {
      if (!connected) return [];
      const dt = Math.min(Math.max(t - last, 0), 100);
      last = t;
      loudness = Math.max(rms, loudness * config.loudnessHold);

      if (opening && t >= graceUntil && !run && (state === "listening" || state === "idle")) {
        opening = false;
        state = "thinking";
        return [{ type: "greet" }];
      }
      if (paused) return [];

      if (manual) {
        if (state === "user_speaking" && t - from >= config.maxUtteranceMs) return manualStop(t);
        return tryFinish(t);
      }

      if (state === "listening") {
        if (t < ignoreUntil) return [];
        if (sustained(t, dt, prob >= config.speechProb, config.speechStartMs)) beginUtterance(t, false);
        return [];
      }

      if (state === "thinking") {
        if (!sustained(t, dt, prob >= config.bargeInProb && loudness >= config.bargeInMinRms, config.bargeInMs)) return [];
        if (thinkingAbout === null) {
          // The greeting was requested but never heard, so this is still the opening.
          opening = true;
          graceUntil = t;
        }
        beginUtterance(t, true);
        return [{ type: "cancel_turn" }];
      }

      if (state === "saakh_speaking") {
        if (t - playbackStartedAt < config.bargeInGuardMs) {
          echoLevel += (loudness - echoLevel) * 0.2;
          return [];
        }
        const loud = prob >= config.bargeInProb && loudness >= bargeInThreshold();
        if (!loud) echoLevel += (loudness - echoLevel) * 0.05;
        if (!sustained(t, dt, loud, config.bargeInMs)) return [];
        const actions = interrupt(t);
        beginUtterance(t, true);
        return actions;
      }

      if (state === "interrupted") state = "user_speaking";

      if (state === "user_speaking") {
        const voiced = prob >= config.silenceProb;
        if (voiced) {
          lastVoice = t;
          voicedMs += dt;
        }
        if (t - from >= config.maxUtteranceMs) {
          const action = transcribe(t);
          from = t;
          voicedMs = 0;
          if (parts.length >= config.maxParts) state = "finalising";
          return [action];
        }
        if (t - lastVoice < config.partialSilenceMs) return [];
        if (voicedMs < config.minSpeechMs) {
          // A click or cough, or nothing new after a full-length part.
          state = "finalising";
          return parts.length ? tryFinish(t) : finish(t);
        }
        state = "finalising";
        const action = transcribe(t);
        pendingId = action.id;
        return [action];
      }

      if (state === "finalising") {
        if (parts.length < config.maxParts
            && sustained(t, dt, prob >= config.speechProb, config.speechStartMs)) {
          // The user was only pausing: the whole utterance is sent again later.
          const actions = [];
          if (pendingId !== null) {
            const dropped = parts.pop();
            actions.push({ type: "discard", id: dropped.id });
            pendingId = null;
          }
          state = "user_speaking";
          lastVoice = t;
          voicedMs += run.ms;
          run = null;
          return actions;
        }
        return tryFinish(t);
      }
      return [];
    }

    function manualStop(t) {
      if (!manual || state !== "user_speaking") return [];
      state = "finalising";
      lastVoice = t;
      return [transcribe(t)];
    }

    return {
      config,
      get state() { return state; },
      get threshold() { return bargeInThreshold(); },
      frame,

      connect(t) {
        connected = true;
        last = t;
        opening = true;
        graceUntil = t + config.graceMs;
        state = listenState();
        return [];
      },

      disconnect() {
        connected = false;
        opening = false;
        thinkingAbout = null;
        const actions = clearUtterance();
        state = "idle";
        return actions;
      },

      transcript(t, id, text) {
        const part = parts.find((item) => item.id === id);
        if (!part) return [];
        part.text = (text || "").trim();
        return tryFinish(t);
      },

      // A chip or other typed answer.
      submit(t, text) {
        const actions = clearUtterance();
        if (state === "saakh_speaking" || state === "thinking") actions.push(...interrupt(t));
        return [...actions, ...commit(t, text)];
      },

      playbackStarted(t, text) {
        if (state !== "thinking") return [];
        state = "saakh_speaking";
        thinkingAbout = null;
        reply = text;
        playbackStartedAt = t;
        run = null;
        return [];
      },

      // Saakh is still writing, so echo checks need the longer text.
      replyGrew(text) { if (state === "saakh_speaking") reply = text; },

      // All audio has played, or the turn ended without any.
      replyEnded(t) {
        if (state !== "saakh_speaking" && state !== "thinking") return [];
        // Someone already talking as the reply ends is a person, not the echo tail.
        if (!(state === "saakh_speaking" && run)) ignoreUntil = t + config.postPlaybackIgnoreMs;
        if (state === "saakh_speaking") playbackEndedAt = t;
        thinkingAbout = null;
        state = listenState();
        return [];
      },

      // Mute and Hold. A half-spoken utterance is thrown away, never sent.
      setPaused(t, value) {
        paused = value;
        if (!paused) {
          if (state === "idle") state = listenState();
          return [];
        }
        run = null;
        if (!["user_speaking", "interrupted", "finalising", "listening"].includes(state)) return [];
        const actions = clearUtterance();
        thinkingAbout = null;
        state = "idle";
        return actions;
      },

      setManual(value) {
        manual = value;
        run = null;
      },

      manualStart(t) {
        if (!manual || paused || !connected) return [];
        const actions = [];
        if (state === "saakh_speaking" || state === "thinking") actions.push(...interrupt(t));
        else if (state !== "listening") return [];
        actions.push(...clearUtterance());
        thinkingAbout = null;
        from = t - config.preRollMs;
        state = "user_speaking";
        return actions;
      },

      manualStop,
    };
  }

  return { CONFIG, createTurn, endsMidThought, echoScore };
});
