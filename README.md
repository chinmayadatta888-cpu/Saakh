# Saakh

Saakh is a voice-first AI business partner for small and first-time founders in India. The owner talks, in Tamil, Telugu or English, and Saakh
answers like a partner who knows the shop: what to charge, whether an order is safe, who still owes money. It remembers the shop between calls
and can send a card with the figures. Built for GHCI 2027, Founder's Edge, Round 2.

Three rules shape it:

- **The model never does arithmetic.** Python calculates, and a check stops a sentence with a figure that came from nowhere.
- **It says it is an AI**, in its first words and whenever it is asked.
- **It never advises on household savings.** Python refuses the question before a model sees it, and no such reply is spoken.

## What is real and what is simulated

| Part | Status |
| --- | --- |
| Speech recognition and voice | **Real.** Sarvam `saaras` and `bulbul`, live. |
| Answers | **Real.** Live language models with Python tools. If every model fails, a fixed sentence written in advance answers. |
| Calculations, records, memory, cards, QR codes | **Real.** Computed and stored on this computer. |
| Market prices | **Real** web search when `TAVILY_API_KEY` is set. Otherwise a model's guess, and Saakh says so. |
| The phone call | **SIMULATED.** It runs in the browser. There is no phone number and no phone network. |
| The phone on the page, its apps and its number | **SIMULATED.** Only Phone, Messages and Settings do anything. |
| SMS messages | **SIMULATED.** They appear only inside the phone on the page. Nothing is sent to anyone. |
| WhatsApp messages | **Drafts only.** Saakh writes the words. Nothing is sent. |
| Sample business | **SYNTHETIC.** Made-up shops. Every card made from them says "Sample data". |
| Offline demo at `/?demo=pushback` | **SYNTHETIC and prepared in advance.** No service is called. |
| "Talk to a person" | **Not built.** The page says so. |

## Set it up on Windows

You need Windows 10 or 11, Python 3.10 (the version it was tested with), Chrome or Edge, a microphone and a Sarvam API key. Headphones help.

1. Clone the repository and open PowerShell in its folder.
2. Create the environment and install the packages:

   ```powershell
   py -3.10 -m venv venv
   ```

   ```powershell
   .\venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Make your settings file:

   ```powershell
   Copy-Item .env.example .env
   ```

4. Make a value for `PHONE_HASH_KEY`:

   ```powershell
   .\venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
   ```

5. Open `.env` in Notepad. Fill in `PHONE_HASH_KEY` and `SARVAM_API_KEY`. Git ignores this file; never commit it.
6. Start the server:

   ```powershell
   .\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

7. Open `http://localhost:8000`. The app starts without keys too. Lines with `SETUP:` in the window say what is missing and what it stops.

### Settings in `.env`

| Name | Needed | Purpose |
| --- | --- | --- |
| `SARVAM_API_KEY` | Yes | Speech in, speech out and the first language model |
| `PHONE_HASH_KEY` | Yes | At least 32 characters. Encrypts personal text. If it is lost, saved personas cannot be read |
| `GEMINI_API_KEY` | No | The models that take over when Sarvam's fails |
| `TAVILY_API_KEY` | No | Web search for market prices |
| `DATA_GOV_IN_API_KEY` | No | Live prices from government mandis |
| `DAILY_BUDGET_INR` | No | Estimated rupees a day, 100 by default. After that no paid call is made |
| `USAGE_LEDGER_PATH` | No | Where the usage counts are kept |
| `PUBLIC_BASE_URL` | No | The address in card links and QR codes |
| `CARD_EXPIRY_DAYS` | No | Life of a private card link, 30 by default |
| `LLM_CHAIN` | No | Models to try, in order |
| `BRAIN`, `ADVICE_PLANNER_ENABLED`, `PHONE_PIN_LOGIN` | No | Older or unfinished parts. Leave as they are |
| `TTS_SPEAKER_TA`, `_TE`, `_EN` and `TTS_PACE_TA`, `_TE`, `_EN` | No | Voice and speed per language |

## Run the demo

1. Choose a language at the top right.
2. On the phone, open **Phone → Saakh → Call**. Read the note, tap **I agree** and allow the microphone.
3. Say your name, then hang up.
4. Open **Settings → Load sample business (synthetic)**.
5. Call again and follow [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

Without keys or internet, open `http://localhost:8000/?demo=pushback`, then **Phone → Saakh → Open offline demo · DEMO ONLY**.

To start again, use **Settings → Privacy & Saakh Card → Delete my data and start fresh**.

### If a call does not work

This makes one tiny call to each service, which costs a little, and prints statuses only, never keys:

```powershell
$env:ALLOW_LIVE_TESTS = '1'; .\venv\Scripts\python.exe -m scripts.check_live
```

### Open a card on a real phone

Make the call on the computer, because browsers allow the microphone only on `localhost` or HTTPS. Use the phone for the cards.

1. Connect the computer to the phone's hotspot. College, office and guest Wi-Fi often keep devices apart.
2. Start the server for the network. It prints the address that the QR codes encode.

   ```powershell
   .\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```

3. Ask for a new card and scan its QR code, or type the address below it.

If it does not open, run this in a second window. It shows what blocks the phone, and the firewall command for a private network:

```powershell
.\venv\Scripts\python.exe -m scripts.network_check
```

With `--host 0.0.0.0`, anyone on that network can open Saakh and spend your credits, up to `DAILY_BUDGET_INR`. Go back to `127.0.0.1` afterwards.

## Run the tests

```powershell
.\venv\Scripts\python.exe -m pytest
```

They need no keys and no internet, and cannot make paid calls. The browser's turn-taking tests also run if Node.js is installed.

Only the running server may call paid services. Scripts are refused unless `ALLOW_LIVE_TESTS=1` is set in that window; it is never read from
`.env`. See today's use and its estimated cost:

```powershell
.\venv\Scripts\python.exe -m scripts.usage_report
```

The evaluation scripts are `scripts/run_golden_suite.py` (questions in three languages with checks), `scripts/run_bakeoff.py` (model comparison)
and `scripts/measure_latency.py`. Their results are in [docs/eval](docs/eval).

## Known limitations

- **It is a prototype, not ready for real founders.** Use invented data only: speech and text go to outside services, and some may
  use them to improve their products ([docs/privacy_terms_check.md](docs/privacy_terms_check.md)).
- Everything runs on one computer with one SQLite file. Names, calls and notes are encrypted; sales figures and customers' names are not
  ([docs/privacy_security.md](docs/privacy_security.md)).
- A persona belongs to one browser. Clearing the browser's data loses access to it. There is no login.
- The checks on replies follow rules. They catch figures without a source, but not every wrong judgement. Advice can be wrong.
- The guard on household savings recognises common wordings, not every possible one.
- Noisy rooms and speakers near the microphone can confuse the automatic turn-taking. Headphones help, and there is a tap-to-talk fallback.
- Most of the wording in Tamil and Telugu has not been reviewed by a second native speaker.
- The cost estimates use published rates that were not compared with a bill.
- A private card opens for anyone who has its link, until it expires. On a local network the link is plain `http`.

## Find your way around

| Where | What |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it works, with a diagram |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | The demo conversation in English and Telugu |
| [docs/privacy_security.md](docs/privacy_security.md) | What is stored, encrypted, sent and deleted |
| [docs/phase7_checklist.md](docs/phase7_checklist.md) | Checks by hand before a demo |
| `app/`, `web/`, `tests/`, `scripts/` | Server, page, tests, tools |

## License and privacy

- Saakh's code is under the [MIT License](LICENSE). Parts made by others keep their own licences, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- [docs/privacy_terms_check.md](docs/privacy_terms_check.md) shows which data goes to which provider and what their terms say about it.
