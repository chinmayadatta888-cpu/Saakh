# Third-party notices

Saakh's own code is under the MIT License ([LICENSE](LICENSE)). This page lists the work of others that it ships, loads or installs.
It was checked on 2 January 2027. It is a record of what the packages declare, not legal advice.

## Needs your attention: not clearly permissive

| Part | Licence | How Saakh uses it | Why it is listed |
|---|---|---|---|
| `mutagen` 1.48.1 | **GPL-2.0-or-later** | Installed by `pip`, not copied into this repository. `app/stt.py` and `app/pipeline.py` import it to measure audio that is not WAV. | A copyleft licence. Distributing a bundle that contains it (an installer, a container image) can bring GPL conditions for the whole bundle. |
| `sarvamai` 0.1.50 | **None declared** | Installed by `pip`. Every Sarvam call goes through it. | The package has no licence field and no licence file. PyPI shows none, and the repository address it gives was not publicly reachable (404). Sarvam's [EULA](https://www.sarvam.ai/eula) names its SDKs as licensed software. |
| `certifi` 2026.11.20 | MPL-2.0 | Installed by `pip`, unchanged. | Weak copyleft: changes to its own files must be shared under the MPL. Saakh changes none. |
| Eigen, inside ONNX Runtime | MPL-2.0 | Listed in ONNX Runtime's own notices. | Weak copyleft, as above. The vendored files are unchanged copies of Microsoft's build. |

Everything else below declares a permissive licence.

## Shipped in this repository

All four files in `web/vendor/vad/` are byte-for-byte the files of the npm packages named here. Their licence texts are kept beside them.

| Files | Source | Licence | Text |
|---|---|---|---|
| `ort.wasm.min.js`, `ort-wasm-simd-threaded.mjs`, `ort-wasm-simd-threaded.wasm` | npm `onnxruntime-web` 1.31.1, © Microsoft Corporation | MIT | [licence](web/vendor/vad/onnxruntime-LICENSE.txt), [its third-party notices](web/vendor/vad/onnxruntime-ThirdPartyNotices.txt) |
| `silero_vad_v5.onnx` (the speech detector) | The Silero VAD model, © 2020-present Silero Team | MIT | [licence](web/vendor/vad/silero-vad-LICENSE.txt) |
| The same file, as packaged | npm `@ricky0123/vad-web` 0.0.31, © 2022-present ricky0123 | ISC | [licence](web/vendor/vad/vad-web-LICENSE.txt) |

The ONNX Runtime notices cover the whole project at version 1.31.1, so they name more parts than the web build contains.

## Loaded by the browser, not shipped

The app's page loads these fonts from Google Fonts. No font file is in this repository. Saakh Card pages use the phone's own fonts.

| Font | Copyright | Licence |
|---|---|---|
| Inter | 2020 The Inter Project Authors | [SIL Open Font License 1.1](https://github.com/google/fonts/blob/main/ofl/inter/OFL.txt) |
| Noto Sans Tamil | 2022 The Noto Project Authors | [SIL Open Font License 1.1](https://github.com/google/fonts/blob/main/ofl/notosanstamil/OFL.txt) |
| Noto Sans Telugu | 2022 The Noto Project Authors | [SIL Open Font License 1.1](https://github.com/google/fonts/blob/main/ofl/notosanstelugu/OFL.txt) |

If the font files are ever copied into the repository, the OFL text must be kept with them.

## Installed by pip

These are the packages pinned in `requirements.txt`. None is copied into this repository. Unless marked, each installs its own licence text
in its `.dist-info` folder.

| Package | Version | Declared licence |
|---|---|---|
| `annotated-doc` | 0.0.6 | MIT |
| `annotated-types` | 0.8.0 | MIT |
| `anyio` | 4.16.0 | MIT |
| `certifi` | 2026.11.20 | MPL-2.0 |
| `cffi` | 2.1.1 | MIT-0 |
| `click` | 8.5.1 | BSD-3-Clause |
| `colorama` | 0.4.6 | BSD-3-Clause |
| `cryptography` | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| `exceptiongroup` | 1.3.2 | MIT |
| `fastapi` | 0.162.5 | MIT |
| `h11` | 0.16.0 | MIT |
| `httpcore` | 1.0.9 | BSD-3-Clause |
| `httpx` | 0.29.0 | BSD-3-Clause |
| `idna` | 3.22 | BSD-3-Clause |
| `iniconfig` | 2.3.1 | MIT |
| `mutagen` | 1.48.1 | **GPL-2.0-or-later** |
| `opentelemetry-api` | 1.46.2 | Apache-2.0 |
| `packaging` | 26.4 | Apache-2.0 OR BSD-2-Clause |
| `pluggy` | 1.7.0 | MIT |
| `pycparser` | 3.11 | BSD-3-Clause |
| `pydantic` | 2.14.4 | MIT |
| `pydantic_core` | 2.50.5 | MIT |
| `Pygments` | 2.21.1 | BSD-2-Clause |
| `pytest` | 9.2.0 | MIT |
| `python-dotenv` | 1.2.4 | BSD-3-Clause |
| `python-multipart` | 0.0.32 | Apache-2.0 |
| `qrcode` | 8.3.1 | BSD-3-Clause |
| `sarvamai` | 0.1.50 | **None declared, no licence text installed** |
| `starlette` | 1.7.0 | BSD-3-Clause |
| `tomli` | 2.5.0 | MIT |
| `typing-inspection` | 0.4.5 | MIT |
| `typing_extensions` | 4.16.0 | PSF-2.0 |
| `uvicorn` | 0.54.0 | BSD-3-Clause |
| `websockets` | 16.1.1 | BSD-3-Clause |

## Checking again

Install `pip-licenses` in a separate environment, so that it does not join the project, and point it at the project's Python:

```powershell
pip-licenses --python=.\venv\Scripts\python.exe --from=mixed --with-system --with-urls --format=markdown
```
