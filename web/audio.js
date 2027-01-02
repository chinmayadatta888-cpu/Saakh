// Microphone frames, voice detection, WAV encoding, reply playback and call tones.
// No DOM and no user-facing text.
window.SaakhAudio = (() => {
  "use strict";

  const RATE = 16000;
  const FRAME_MS = 32;
  const KEEP_MS = 40000;
  const VAD_PATH = "/web/vendor/vad/";

  // One output context for tones and replies, created on the tap that starts the call.
  let outputContext = null;
  function output() {
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) return null;
    if (!outputContext) outputContext = new Context();
    outputContext.resume().catch(() => {});
    return outputContext;
  }

  function encodeMono16kWav(buffers) {
    const count = buffers.reduce((sum, part) => sum + part.length, 0);
    const bytes = new ArrayBuffer(44 + count * 2);
    const view = new DataView(bytes);
    const put = (at, value) => { for (let i = 0; i < value.length; i += 1) view.setUint8(at + i, value.charCodeAt(i)); };
    put(0, "RIFF"); view.setUint32(4, 36 + count * 2, true); put(8, "WAVE");
    put(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
    view.setUint16(22, 1, true); view.setUint32(24, RATE, true); view.setUint32(28, RATE * 2, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true); put(36, "data");
    view.setUint32(40, count * 2, true);
    let at = 44;
    for (const part of buffers) {
      for (const value of part) {
        const sample = Math.max(-1, Math.min(1, value));
        view.setInt16(at, sample < 0 ? sample * 32768 : sample * 32767, true);
        at += 2;
      }
    }
    return new Blob([bytes], { type: "audio/wav" });
  }

  function rmsOf(samples) {
    let energy = 0;
    for (const sample of samples) energy += sample * sample;
    return Math.sqrt(energy / Math.max(1, samples.length));
  }

  // Silero v5. Each frame is preceded by the last 64 samples of the previous one.
  let sileroSession = null;
  function loadSilero() {
    sileroSession ||= (async () => {
      await new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = `${VAD_PATH}ort.wasm.min.js`;
        script.onload = resolve;
        script.onerror = () => reject(new Error("vad_runtime_unavailable"));
        document.head.append(script);
      });
      window.ort.env.wasm.numThreads = 1;
      window.ort.env.wasm.wasmPaths = new URL(VAD_PATH, window.location.href).href;
      return window.ort.InferenceSession.create(`${VAD_PATH}silero_vad_v5.onnx`, { executionProviders: ["wasm"] });
    })();
    sileroSession.catch(() => { sileroSession = null; });  // A later call may try again.
    return sileroSession;
  }

  async function createSilero() {
    const session = await loadSilero();
    const { Tensor } = window.ort;
    const sr = new Tensor("int64", BigInt64Array.from([BigInt(RATE)]), []);
    let state = new Tensor("float32", new Float32Array(2 * 128), [2, 1, 128]);
    const input = new Float32Array(64 + 512);
    return async (frame) => {
      input.copyWithin(0, 512);
      input.set(frame, 64);
      const result = await session.run({ input: new Tensor("float32", input.slice(), [1, 576]), state, sr });
      state = result.stateN;
      return result.output.data[0];
    };
  }

  // Rejects when Silero cannot start; the call then offers tap-to-talk.
  async function createVad() {
    return { name: "silero", detect: await createSilero() };
  }

  // Opens the microphone stream as frames and keeps recent audio for slicing.
  async function openMicrophone(stream, vad, onFrame) {
    const Context = window.AudioContext || window.webkitAudioContext;
    let context;
    let source;
    try {
      context = new Context({ sampleRate: RATE });
      source = context.createMediaStreamSource(stream);
    } catch (_) {
      // Some browsers refuse a stream at another rate; the worklet then converts it.
      context?.close().catch(() => {});
      context = new Context();
      source = context.createMediaStreamSource(stream);
    }
    await context.audioWorklet.addModule("/web/mic-worklet.js");
    const node = new AudioWorkletNode(context, "mic-frames", { numberOfOutputs: 1 });
    source.connect(node);
    node.connect(context.destination);  // Silent output; keeps the node running.
    await context.resume();
    let kept = [];
    let queue = Promise.resolve();
    let closed = false;
    let t = 0;
    node.port.onmessage = ({ data: samples }) => {
      // Frames can arrive in bursts, so time advances by frame length unless it has drifted.
      const arrived = performance.now();
      const at = Math.abs(arrived - t - FRAME_MS) > 200 ? arrived : t + FRAME_MS;
      t = at;
      queue = queue.then(async () => {
        if (closed) return;
        const rms = rmsOf(samples);
        const prob = await vad.detect(samples, rms);
        if (closed) return;
        kept.push({ t: at, samples });
        if (at - kept[0].t > KEEP_MS) kept = kept.filter((item) => at - item.t <= KEEP_MS);
        onFrame(at, { prob, rms });
      }).catch((error) => console.error("[Saakh mic]", error));
    };
    return {
      slice: (from, to) => encodeMono16kWav(
        kept.filter((item) => item.t > from && item.t <= to).map((item) => item.samples),
      ),
      close() {
        closed = true;
        node.port.onmessage = null;
        source.disconnect();
        node.disconnect();
        context.close().catch(() => {});
      },
    };
  }

  // Plays one reply as its sentences arrive, without gaps, and can fade out at once.
  function createReplyPlayer({ onStart, onEnd, onFail }) {
    const context = output();
    const gain = context.createGain();
    gain.connect(context.destination);
    const sources = new Set();
    let chain = Promise.resolve();
    let nextAt = 0;
    let started = false;
    let complete = false;
    let stopped = false;

    const maybeEnd = () => {
      if (!stopped && complete && !sources.size) { stopped = true; onEnd(); }
    };

    // Browsers keep sound suspended until the page is tapped. Waiting for ever would be silence.
    async function audible() {
      if (context.state === "running") return true;
      await Promise.race([context.resume(), new Promise((resolve) => window.setTimeout(resolve, 1000))]);
      return context.state === "running";
    }

    return {
      push(encoded) {
        chain = chain.then(async () => {
          if (stopped) return;
          const bytes = Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0));
          const buffer = await context.decodeAudioData(bytes.buffer);
          if (!(await audible())) throw new Error(`audio_output_${context.state}`);
          if (stopped) return;
          const source = context.createBufferSource();
          source.buffer = buffer;
          source.connect(gain);
          nextAt = Math.max(nextAt, context.currentTime + 0.01);
          source.start(nextAt);
          nextAt += buffer.duration;
          sources.add(source);
          source.onended = () => { sources.delete(source); maybeEnd(); };
          if (!started) { started = true; onStart(context.outputLatency || context.baseLatency || 0); }
        }).catch((error) => { console.error("[Saakh playback]", error); onFail(); });
      },
      // No more sentences will come.
      finish() { chain = chain.then(() => { complete = true; maybeEnd(); }); },
      stop(fadeMs = 0) {
        if (stopped) return;
        stopped = true;
        const end = context.currentTime + fadeMs / 1000;
        gain.gain.setValueAtTime(1, context.currentTime);
        gain.gain.linearRampToValueAtTime(0, end);
        for (const source of sources) { source.onended = null; source.stop(end); }
        sources.clear();
      },
    };
  }

  // Generated call tones (Web Audio, no audio files).
  const tones = (() => {
    let ringTimer = null;
    let ringNodes = [];

    let context = null;
    const ready = () => { context = output(); return context; };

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
      // Quiet and short, so that it can play over Saakh's voice. It never stops the other sounds.
      message() {
        if (!ready()) return;
        const earlier = ringNodes;
        ringNodes = [];
        beep([1047], 0, 0.09, 0.05);
        beep([1568], 0.11, 0.16, 0.05);
        ringNodes = earlier;
      },
      ended() {
        if (!ready()) return;
        stopRing();
        for (const start of [0, 0.22, 0.44]) beep([480], start, 0.16, 0.06);
      },
    };
  })();

  // Starts the 17 MB download before the call, so it does not lengthen the ringing.
  const warmUp = () => { loadSilero().catch(() => {}); };

  return { warmUp, createVad, encodeMono16kWav, openMicrophone, createReplyPlayer, output, tones };
})();
