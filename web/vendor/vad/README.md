Self-hosted voice activity detection. No file here is fetched from a CDN at runtime.

| File | Source | Licence |
|---|---|---|
| `ort.wasm.min.js`, `ort-wasm-simd-threaded.mjs`, `ort-wasm-simd-threaded.wasm` | npm `onnxruntime-web` 1.31.1, `dist/` (Microsoft) | MIT: `onnxruntime-LICENSE.txt`, and `onnxruntime-ThirdPartyNotices.txt` for what it contains |
| `silero_vad_v5.onnx` | npm `@ricky0123/vad-web` 0.0.31, `dist/` (model by Silero Team) | package ISC: `vad-web-LICENSE.txt`; model MIT: `silero-vad-LICENSE.txt` |

Keep the licence files with these files. The list for the whole project is in `THIRD_PARTY_NOTICES.md`.

`web/audio.js` runs the model directly through ONNX Runtime, so the rest of `vad-web` is not needed.
