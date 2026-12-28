# Saakh

Saakh is a voice helper for small business owners in Tamil, Telugu, and English. Its mentor mode guides a short business conversation, reads facts back for confirmation, and explains only what the saved business records support.

The backend connects speech, structured records, local insights and spoken replies. The browser call page is a clearly labelled simulator; it does not place a real phone call.

## Languages

Choose Tamil (தமிழ்), Telugu (తెలుగు), or English on the first screen. Saakh keeps the chosen language for consent, page labels, error messages, insight text, and spoken replies, even when the note contains mixed languages. Use **Change language** at any time; it updates the saved preference without asking for a PIN. Tamil and Telugu use code-mix speech recognition by default; English uses the same-language transcription mode.

## Windows setup

Use an approved Python installation, version 3.10 or newer. Create a virtual environment named `venv` in the project folder and install the packages listed in `requirements.txt` through your approved setup process.

Open PowerShell in the project folder and run the local tests.

```powershell
Set-Location D:\saakh
.\venv\Scripts\python.exe -m unittest discover -s tests -q
```

## What is simulated

- The demo founder and four weeks of business records are made up.
- Most automated tests use made-up records and simulated service responses.
- The browser keypad and ringing animation are a simulated call, not a real telephone connection.
- Mock corroboration is planned to demonstrate a second source confirming a record.
- Local test boards and their saved example runs are outside the application source.
- Phone microphone use requires HTTPS. Laptop microphone use works on `localhost`.

## Run the API

Set the service settings in your local `.env` file. The app loads that file when it starts. Keep it out of Git.

```powershell
Set-Location D:\saakh
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

The API runs at `http://127.0.0.1:8000`. Interactive endpoint details are available at `/docs`.

The optional business advice planner uses `sarvam-105b-conversations` and deterministic local tools for product margin and credit-order cash-gap calculations. To enable it, set `ADVICE_PLANNER_ENABLED=true` in `.env`; keep `SARVAM_API_KEY` only in that private file. The model's replies are checked locally and fall back to the existing offline insight template if verification fails. Automated tests use fake model responses and make no paid calls.

Open `http://localhost:8000` for the browser call page. The phone simulator does not place real calls. See `docs/phase7_checklist.md` for laptop and phone checks and the microphone permission cases.

- `GET /health` checks that the API is running.
- `POST /api/consent` records consent before Saakh creates a profile.
- `POST /api/converse` accepts text or a short audio clip and guides one step of a conversation. Facts stay pending until the founder confirms them.
- `POST /api/turn` is the internal record-and-insight engine; the conversation page uses `/api/converse` for read-back before saving.
- `POST /api/turn_text` accepts a transcript for a consented caller profile.
- `POST /api/pin` sets a four-digit PIN. Changing a PIN requires the current PIN.
- `POST /api/delete-my-data` deletes a profile and its saved records after PIN verification.
- `GET /api/founders/{slug}/summary` returns only opted-in totals. Sharing is off by default.

The conversation response includes the session stage, localized reply, reply audio, tap-to-answer chips, pending facts where applicable, and timings. After confirmation, entries are appended with grade C and a hash chain. See `docs/demo_conversation.md` for synthetic scripts in all three languages and `docs/phase7_checklist.md` for manual browser checks. Cost estimates use configured speech and extraction rates; they are estimates and do not include taxes.

Run the full suite with `.\venv\Scripts\python.exe -m pytest` from PowerShell.

## Optional live mentor voice check

Preview the scripted replies without a network call by running `.\venv\Scripts\python.exe -m scripts.live_mentor_demo --dry-run`. After revoking the previously exposed service key and replacing it only in the private local environment, run `.\venv\Scripts\python.exe -m scripts.live_mentor_demo --key-rotated`. The live check uses fake local speech recognition and synthetic extraction, then makes six live speech-synthesis requests: two replies in each supported language. The script estimates each request and stops before the estimated total would reach ₹10. It writes only to a temporary database and never confirms or saves the pending synthetic facts.
