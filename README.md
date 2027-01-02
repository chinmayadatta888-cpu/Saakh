# Saakh

Saakh is a voice helper for small business owners in Tamil, Telugu, and English. Its mentor mode guides a short business conversation, reads facts back for confirmation, and explains only what the confirmed business records support.

The website is one on-screen phone, and its call screen is clearly marked **SIMULATED**. They do not place a real phone call. Saakh always discloses that it is an AI assistant and does not advise on household savings.

## Windows setup

Use Python 3.10 or newer and the project virtual environment. If `venv` has not been provisioned yet, create it through your approved Python setup process. After that, run project Python commands through `venv`.

```powershell
Set-Location D:\saakh
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m pytest
```

## Architecture

- The browser records a short note and sends it to FastAPI. Speech recognition and structured fact extraction use configured services when enabled.
- Extracted facts stay pending until the founder confirms them. Confirmed entries go to SQLite with grade C and a hash chain.
- The planner can use `sarvam-105b-conversations` to choose deterministic Python tools. Python computes product margins, cash gaps, and message drafts; the model does not calculate.
- A verifier checks claims before speech. Tamil and Telugu replies are rewritten in the selected language and checked again; English skips rewriting. TTS receives the final selected-language reply.
- The Saakh Card shares opted-in aggregates only. It hides names and household details and can display a QR code for the public card.
- Tests set `ADVICE_PLANNER_ENABLED=false`. The offline pushback replay is a separate synthetic fixture for recording fallback.

## What is simulated

- **Synthetic demo data · DEMO ONLY:** demo founders, business records, cash figures, replies, and WhatsApp drafts are fictional.
- The pushback preflight uses a temporary SQLite database. The cached browser replay makes no provider call, creates no profile, saves no business data, and does not send a WhatsApp message.
- **SIMULATED:** the on-screen phone, its apps and the call do not make a telephone call.
- Automated tests use synthetic inputs and fake service responses. Pytest keeps the planner disabled and makes no paid calls. Optional live checks can contact paid providers.
- Mock corroboration is not implemented; it remains a planned demonstration feature.
- Laptop microphone access works on `localhost`. A phone browser needs HTTPS.

## Run the API

Set any needed service settings in the private local `.env` file. Saakh loads it at startup; keep it out of Git. The pushback replay does not require an API key.

```powershell
Set-Location D:\saakh
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API runs at `http://127.0.0.1:8000`; interactive endpoint details are at `/docs`. Open `http://localhost:8000` for the on-screen phone: Phone → Saakh → Call. See `docs/phase7_checklist.md` for microphone and browser checks.

If a call misbehaves, check every live service with one tiny call each. It prints statuses and setting names, never keys. It uses paid services, so it needs the switch described under "Spending":

```powershell
$env:ALLOW_LIVE_TESTS = '1'
.\venv\Scripts\python.exe -m scripts.check_live
```

`LLM_CHAIN` lists the agent's models in order, separated by commas. The default is `sarvam-105b-conversations,gemini-3.5-flash-lite,gemini-3.1-flash-lite`, and a fixed template answers if all of them fail; names must start with `gemini-` or `sarvam-`. A model that fails or takes longer than `GEMINI_TIMEOUT_SECONDS` (5) passes the turn to the next one. After two failures in a row, a provider or model is skipped for 60 seconds. The log line of a failure says `cause=rate_limited` (429), `cause=overloaded` (503) or `cause=timeout`. To see which models answer now, add `--models name1,name2 --repeat 3`. The server log and the latency overlay name the model that answered each turn and how many model calls it took. `scripts.run_golden_suite --system live` scores the chain on synthetic founders, and `--system ideas` on people with no business yet; both fail when over 20% of replies end in a question.

Advice goes through `app/calculator.py`: options, credit terms with their break-even, margins on price or on cost, and chained sums. A number may be spoken if the owner said it, the records or a tool gave it, or Python can work it out from the owner's own figures (their percentage, a half, a quarter). After two answers that fail this check, the model answers once more in words with the owner's numbers only. If that fails too, a fixed piece of advice on the topic is given. Rerun single questions with `--system advice --only en_margin_credit`.

Market prices come from `app/prices.py`: saved prices (4 days), live mandi prices if `DATA_GOV_IN_API_KEY` is set, a Tavily web search if `TAVILY_API_KEY` is set, then a labelled guess. Only numbers, dates and links are saved. Searches are limited to 15 a day per visitor and 900 a month. `SPEECH_TIMEOUT_SECONDS` (15) and `CHAT_FALLBACK_TIMEOUT_SECONDS` (5, for Sarvam's model) bound the rest.

The call is hands-free. `web/turn.js` decides whose turn it is and holds every threshold in `CONFIG`; `web/audio.js` runs the self-hosted Silero detector in `web/vendor/vad/`. Test the turn logic with `node --test tests/turn.test.js` (pytest runs it too when Node is installed).

## Spending

Only the running web server may call Sarvam, Gemini, Tavily or data.gov.in. Tests and scripts are refused (`app/paid.py`) unless `ALLOW_LIVE_TESTS=1` is set in that terminal window, which prints a loud warning. It is never read from `.env`. `ALLOW_LIVE_TESTS=0` also turns the services off for the server.

Every call is counted per provider and day in `usage.db` (numbers only, no keys, audio or text). See today's totals and estimated cost:

```powershell
.\venv\Scripts\python.exe -m scripts.usage_report
```

The rates are in `config/usage_rates.json` and are marked unverified. They ignore free quotas.

When the day's estimate reaches `DAILY_BUDGET_INR` (default 100, India time), the server makes no more paid calls and the caller is told that today's limit is reached. Calls already in progress can go slightly over. For a public deployment, point `USAGE_LEDGER_PATH` at a disk that survives restarts, or the day's count starts again from zero, and keep one shared file for all server processes.

## Cards on a real phone

Ask Saakh for a card in a call, such as "send me yesterday's sales". It arrives as a SIMULATED SMS inside the phone on the page. To open the
link or the QR code on a real phone, both must be on the same Wi-Fi and the server must accept connections from the network:

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

At startup the server prints the address that the QR codes encode, and each card shows its full address under the QR code. `PUBLIC_BASE_URL` is
used as it is when set. Otherwise it is the address of the adapter with the default route; WSL, VirtualBox, VMware, Hyper-V and VPN adapters are
skipped. If the server does not accept connections from the network, the log and every card say that a phone cannot open it. A new network means
a new address: old messages follow it, but a QR code that was already printed or photographed does not.

If the phone cannot open the card, leave the server running and run this in a second window:

```powershell
.\venv\Scripts\python.exe -m scripts.network_check
```

1. Type the `/health` address that it prints on the phone, with `http://` in front. If it shows `{"ok":true}`, the network is fine.
2. College, office and guest Wi-Fi often keep devices apart. Nothing on this computer changes that. Turn on the hotspot of the phone, connect
   this computer to it, restart the server and open a new card. The computer then uses the mobile data of the phone.
3. Windows Firewall may ask about Python the first time. Allow it for the type of network you are on. For a network marked as Private, you can
   also run this once in PowerShell as administrator:

   ```powershell
   New-NetFirewallRule -DisplayName "Saakh 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private -RemoteAddress LocalSubnet
   ```

   Remove it afterwards with `Remove-NetFirewallRule -DisplayName "Saakh 8000"`.

With `--host 0.0.0.0`, anyone on that network can open the whole simulator and use your paid services, up to `DAILY_BUDGET_INR`. Go back to
`127.0.0.1` when you are done. The microphone works only on `localhost` or HTTPS, so make the call on this computer and use the phone for the cards.

## Show the synthetic Saakh Card

Seed the repeatable, shared demo card and print the exact card and QR URLs.

```powershell
.\venv\Scripts\python.exe -m scripts.show_card
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The QR and card links use `PUBLIC_BASE_URL` when configured, for example
`http://192.168.1.42:8000` or an HTTPS public origin. Otherwise they use the
detected private LAN IPv4 address and port 8000. The address encoded in the QR
also appears below it. If detection selects a VPN, use `--lan-ip` followed by
the laptop's Wi-Fi IPv4 address for the helper, or configure `PUBLIC_BASE_URL`
for both the server and helper. Restart the server after changing it.

Open the card on a phone connected to the same network. If Windows Firewall
prompts, allow the server on **private networks**. College Wi-Fi may block
device-to-device access. In that case, connect the laptop and phone to a phone
hotspot and run the helper again for the new address.

The optional business advice planner uses deterministic local tools for product margin and credit-order cash-gap calculations. Set `ADVICE_PLANNER_ENABLED=true` in `.env` to enable it. Keep `SARVAM_API_KEY` only in that private file. Planner output is checked locally and falls back to an offline template when verification fails.

## Pushback demo for recording

Run the deterministic preflight first. It seeds synthetic cash and commitments in a temporary database, verifies the ₹5,800 gap, and prints the selected-language reply and WhatsApp draft.

```powershell
Set-Location D:\saakh
.\venv\Scripts\python.exe -m scripts.pushback_demo --language ta-IN
```

Use `--language en-IN` or `--language te-IN` to preview the other languages. For the browser recording, start the API in one PowerShell window, then:

1. Open `http://localhost:8000/?demo=pushback` on the laptop.
2. Select Tamil, Telugu, or English at the top right.
3. Open Phone → Saakh and choose **Open offline demo · DEMO ONLY**. This displays the prepared pushback story without creating a profile or saving anything.
4. To check automatic fallback, first load this demo page, then use the normal consent and recording path. If a request fails, the demo URL shows the cached synthetic story and labels it as a fallback. A request may have reached the server before the connection failed, so check the live record before retrying. The regular URL never substitutes synthetic results for a founder’s conversation.

The cached fallback covers Wi-Fi or provider hiccups while the page is open. It cannot load the page if the local FastAPI server is stopped.

## API endpoints

- `GET /health` checks whether the API is running.
- `POST /api/consent` records consent before profile creation.
- `POST /api/converse` guides one step of the conversation. Facts stay pending until confirmed.
- `POST /api/turn` is the internal record-and-insight engine; the browser uses `/api/converse` for read-back before saving.
- `POST /api/turn_text` accepts a transcript for a consented caller profile.
- `POST /api/call/end` starts the notes of a finished call in the background.
- `POST /api/pin` sets or changes a four-digit PIN. Only with `PHONE_PIN_LOGIN=true`.
- `POST /api/delete-my-data` wipes this persona and starts an empty one. See `docs/privacy_security.md`.
- `POST /api/undo` undoes the latest confirmed turn once.
- `GET /api/founders/{slug}/summary` returns opted-in totals.
- `GET /c/{token}` is a private card until it expires, and `GET /b/{slug}` is a public business card. Both are pages with a QR code.
- `POST /api/messages` and `POST /api/messages/read` serve the simulated SMS thread of this persona.
- `POST /api/business-card`, `/approve` and `/stop` show, publish and take down the business card.
- `POST /api/sample-business` fills an empty persona with the synthetic shop.
- `GET /card/{slug}` and `GET /api/card/{slug}` serve the aggregate Saakh Card; its QR SVG is at `/api/card/{slug}/qr`.

Run the full test suite from PowerShell with `.\venv\Scripts\python.exe -m pytest`.

## Conversation brain

`BRAIN=agent` is the default. It uses the models in `LLM_CHAIN` and
reads `GEMINI_API_KEY` from the runtime environment. Sarvam still handles speech.
Set `BRAIN=legacy` to restore the previous conversation pipeline.
Keep keys private and restart the server after changing settings.

To probe function calling with a small paid request, set the key in the
PowerShell process and run one of these commands explicitly.

```powershell
.\venv\Scripts\python.exe -m scripts.probe_gemini --run-live --model gemini-3.8-flash
.\venv\Scripts\python.exe -m scripts.probe_gemini --run-live --model gemini-4-hydrogen
```

The synthetic text demo has an estimated ₹9.50 budget guard and makes live
Gemini requests when run. It does not call speech services.

```powershell
.\venv\Scripts\python.exe -m scripts.live_agent --lang te
```

Use `--lang ta` or `--lang en` for Tamil or English. Actual billing can differ
from the conservative estimate. The agent uses rule-based number checks and
does not guarantee semantic correctness of every model response.

## Optional mentor voice preview

Preview scripted mentor replies without a network call using `.\venv\Scripts\python.exe -m scripts.live_mentor_demo --dry-run`. Its optional live mode makes six paid speech-synthesis requests and is not needed for this pushback demo or for pytest.
