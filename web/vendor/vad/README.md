Self-hosted voice activity detection. No file here is fetched from a CDN at runtime.

| File | Source | Licence |
|---|---|---|
| `ort.wasm.min.js`, `ort-wasm-simd-threaded.mjs`, `ort-wasm-simd-threaded.wasm` | npm `onnxruntime-web` 1.31.1, `dist/` (Microsoft) | MIT |
| `silero_vad_v5.onnx` | npm `@ricky0123/vad-web` 0.0.31, `dist/` (model by Silero Team) | package ISC, model MIT |

`web/audio.js` runs the model directly through ONNX Runtime, so the rest of `vad-web` is not needed.
