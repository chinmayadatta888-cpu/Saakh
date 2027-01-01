// Recording, WAV encoding, playback and call tones. No DOM and no user-facing text,
// so hands-free listening can reuse this file as it is.
window.SaakhAudio = (() => {
  "use strict";

  const VAD_RMS_THRESHOLD = 0.012;
  const VAD_PEAK_THRESHOLD = 0.035;
  const VAD_SILENCE_MS = 1350;
  const VAD_MIN_UTTERANCE_MS = 600;
  const VAD_MAX_UTTERANCE_MS = 30000;
  const VAD_PREROLL_MS = 250;

  const AudioContextClass = () => window.AudioContext || window.webkitAudioContext;

  class AudioQueue {
    constructor() {
      this.tail = Promise.resolve();
      this.pending = 0;
      this.generation = 0;
      this.currentAudio = null;
      this.currentFinish = null;
    }

    get busy() { return this.pending > 0; }

    enqueue(chunks, { fallbackAudio = "", onStart = () => {} } = {}) {
      const items = (Array.isArray(chunks) ? chunks : [chunks]).filter(
        (item) => typeof item === "string" && item.length > 0,
      );
      if (!items.length) return Promise.resolve({ ok: true, chunksReturned: 0, chunksPlayed: 0 });
      const generation = this.generation;
      this.pending += 1;
      const playAll = async () => {
        let chunksPlayed = 0;
        let fallbackPlayed = false;
        let errors = 0;
        for (const chunk of items) {
          if (generation !== this.generation) break;
          const played = await this.playOne(chunk, generation, onStart);
          if (!played) {
            errors += 1;
            break;
          }
          chunksPlayed += 1;
        }
        if (errors && generation === this.generation && fallbackAudio) {
          fallbackPlayed = await this.playOne(fallbackAudio, generation, onStart);
          if (!fallbackPlayed) errors += 1;
        }
        const ok = generation === this.generation && ((!errors && chunksPlayed === items.length) || fallbackPlayed);
        console.info(`[Saakh audio] chunks_returned=${items.length} chunks_played=${chunksPlayed} fallback_full_audio_played=${fallbackPlayed} errors=${errors}`);
        return { ok, chunksReturned: items.length, chunksPlayed, fallbackPlayed, errors };
      };
      const next = this.tail.then(playAll, playAll);
      this.tail = next.catch(() => {});
      return next.finally(() => { this.pending = Math.max(0, this.pending - 1); });
    }

    async playOne(encoded, generation, onStart) {
      if (generation !== this.generation) return false;
      const raw = atob(encoded);
      const bytes = new Uint8Array(raw.length);
      for (let index = 0; index < raw.length; index += 1) bytes[index] = raw.charCodeAt(index);
      const url = URL.createObjectURL(new Blob([bytes], { type: "audio/wav" }));
      const player = new Audio(url);
      player.preload = "auto";
      this.currentAudio = player;
      onStart();
      return new Promise((resolve) => {
        let finished = false;
        const finish = (played) => {
          if (finished) return;
          finished = true;
          URL.revokeObjectURL(url);
          if (this.currentAudio === player) this.currentAudio = null;
          if (this.currentFinish === finish) this.currentFinish = null;
          resolve(played);
        };
        this.currentFinish = finish;
        player.addEventListener("ended", () => finish(true), { once: true });
        player.addEventListener("error", () => finish(false), { once: true });
        player.play().catch(() => finish(false));
      });
    }

    cancel() {
      this.generation += 1;
      this.currentAudio?.pause();
      this.currentFinish?.(false);
    }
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

  async function hasSpeech(blob) {
    if (blob.size <= 44) return false;
    const bytes = new DataView(await blob.arrayBuffer());
    const sampleCount = Math.floor((bytes.byteLength - 44) / 2);
    const durationMs = sampleCount / 16000 * 1000;
    if (durationMs < VAD_MIN_UTTERANCE_MS) return false;
    const frameSamples = 1600;
    let hasSpeechEnergy = false;
    for (let start = 0; start < sampleCount && !hasSpeechEnergy; start += frameSamples) {
      let energy = 0;
      let peak = 0;
      const end = Math.min(sampleCount, start + frameSamples);
      for (let index = start; index < end; index += 1) {
        const sample = bytes.getInt16(44 + index * 2, true) / 32768;
        peak = Math.max(peak, Math.abs(sample));
        energy += sample * sample;
      }
      const rms = Math.sqrt(energy / Math.max(1, end - start));
      hasSpeechEnergy = rms >= 0.008 || peak >= 0.04;
    }
    return hasSpeechEnergy;
  }

  // Connects a microphone stream to a frame callback and returns a disconnect function.
  function tapStream(stream, onFrame) {
    const Context = AudioContextClass();
    const context = new Context();
    const source = context.createMediaStreamSource(stream);
    const processor = context.createScriptProcessor(2048, 1, 1);
    const silent = context.createGain();
    silent.gain.value = 0;
    processor.onaudioprocess = (event) => onFrame(new Float32Array(event.inputBuffer.getChannelData(0)), context.sampleRate);
    source.connect(processor);
    processor.connect(silent);
    silent.connect(context.destination);
    context.resume().catch(() => {});
    let closed = false;
    return {
      sampleRate: context.sampleRate,
      close() {
        if (closed) return;
        closed = true;
        processor.onaudioprocess = null;
        try { processor.disconnect(); source.disconnect(); silent.disconnect(); } catch (_) {}
        context.close().catch(() => {});
      },
    };
  }

  // Push-to-talk recorder. `done` resolves with a WAV blob, or null if cancelled.
  function startRecorder(stream, { onCountdown = () => {} } = {}) {
    const buffers = [];
    const tap = tapStream(stream, (frame) => buffers.push(frame));
    let resolve;
    let finished = false;
    const done = new Promise((value) => { resolve = value; });
    let seconds = VAD_MAX_UTTERANCE_MS / 1000;
    const end = (keep) => {
      if (finished) return;
      finished = true;
      window.clearInterval(timer);
      tap.close();
      onCountdown(null);
      resolve(keep ? encodeMono16kWav(buffers, tap.sampleRate) : null);
    };
    const timer = window.setInterval(() => {
      seconds -= 1;
      if (seconds <= 0) end(true);
      else onCountdown(seconds);
    }, 1000);
    onCountdown(seconds);
    return { done, stop: () => end(true), cancel: () => end(false) };
  }

  // Waits for speech, then delivers one utterance after a pause.
  function startVADCapture(stream, { canListen, onSpeech, onCountdown, onUtterance }) {
    let preRoll = [];
    let preRollSamples = 0;
    let buffers = [];
    let sampleCount = 0;
    let speechStartedAt = 0;
    let lastVoiceAt = 0;
    let finished = false;
    let tap = null;
    const cancel = () => {
      if (finished) return;
      finished = true;
      tap?.close();
      onCountdown(null);
    };
    tap = tapStream(stream, (frame, sampleRate) => {
      if (finished) return;
      if (!canListen()) { cancel(); return; }
      let energy = 0;
      let peak = 0;
      for (const sample of frame) {
        energy += sample * sample;
        peak = Math.max(peak, Math.abs(sample));
      }
      const rms = Math.sqrt(energy / Math.max(1, frame.length));
      const voiceDetected = rms >= VAD_RMS_THRESHOLD || peak >= VAD_PEAK_THRESHOLD;
      const now = performance.now();
      if (!speechStartedAt) {
        preRoll.push(frame);
        preRollSamples += frame.length;
        while (preRollSamples / sampleRate * 1000 > VAD_PREROLL_MS && preRoll.length > 1) {
          preRollSamples -= preRoll.shift().length;
        }
        if (!voiceDetected) return;
        speechStartedAt = now;
        lastVoiceAt = now;
        buffers = preRoll.slice(0, -1);
        sampleCount = preRollSamples - frame.length;
        preRoll = [];
        onSpeech();
      }
      if (voiceDetected) lastVoiceAt = now;
      buffers.push(frame);
      sampleCount += frame.length;
      const elapsed = sampleCount / sampleRate * 1000;
      onCountdown(Math.max(0, Math.ceil((VAD_MAX_UTTERANCE_MS - elapsed) / 1000)));
      if (now - lastVoiceAt >= VAD_SILENCE_MS || elapsed >= VAD_MAX_UTTERANCE_MS) {
        const blob = encodeMono16kWav(buffers, sampleRate);
        cancel();
        onUtterance(blob);
      }
    });
    return { cancel, get active() { return !finished; } };
  }

  // Generated call tones (Web Audio, no audio files).
  const tones = (() => {
    let context = null;
    let ringTimer = null;
    let ringNodes = [];

    function ready() {
      const Context = AudioContextClass();
      if (!Context) return null;
      if (!context) context = new Context();
      context.resume().catch(() => {});
      return context;
    }

    function beep(frequencies, start, duration, volume) {
      const gain = context.createGain();
      const at = context.currentTime + start;
      gain.gain.setValueAtTime(0.0001, at);
      gain.gain.exponentialRampToValueAtTime(volume, at + 0.02);
      gain.gain.setValueAtTime(volume, at + Math.max(0.03, duration - 0.04));
      gain.gain.exponentialRampToValueAtTime(0.0001, at + duration);
      gain.connect(context.destination);
      for (const frequency of frequencies) {
        const oscillator = context.createOscillator();
        oscillator.type = "sine";
        oscillator.frequency.value = frequency;
        oscillator.connect(gain);
        oscillator.start(at);
        oscillator.stop(at + duration + 0.02);
        ringNodes.push(oscillator);
      }
    }

    function stopRing() {
      window.clearInterval(ringTimer);
      ringTimer = null;
      for (const node of ringNodes) { try { node.stop(); } catch (_) {} }
      ringNodes = [];
    }

    return {
      ring() {
        if (!ready()) return;
        stopRing();
        const burst = () => {
          ringNodes = [];
          beep([400, 450], 0, 0.4, 0.05);
          beep([400, 450], 0.6, 0.4, 0.05);
        };
        burst();
        ringTimer = window.setInterval(burst, 3000);
      },
      stopRing,
      connected() {
        if (!ready()) return;
        stopRing();
        beep([660], 0, 0.1, 0.07);
        beep([880], 0.13, 0.14, 0.07);
      },
      ended() {
        if (!ready()) return;
        stopRing();
        for (const start of [0, 0.22, 0.44]) beep([480], start, 0.16, 0.06);
      },
    };
  })();

  return { AudioQueue, encodeMono16kWav, hasSpeech, startRecorder, startVADCapture, tones };
})();
