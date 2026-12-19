# Saakh

Saakh is a voice helper for small business owners in Tamil, Telugu, and English. The prototype turns spoken business notes into facts and uses recorded numbers to make a simple, spoken insight.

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

Open `http://localhost:8000` for the browser call page. The phone simulator does not place real calls. See `docs/phase7_checklist.md` for laptop and phone checks and the microphone permission cases.

- `GET /health` checks that the API is running.
- `POST /api/consent` records consent before Saakh creates a profile.
- `POST /api/turn` accepts a short audio clip for a consented browser profile.
- `POST /api/turn_text` accepts a transcript for a consented caller profile.
- `POST /api/pin` sets a four-digit PIN. Changing a PIN requires the current PIN.
- `POST /api/delete-my-data` deletes a profile and its saved records after PIN verification.
- `GET /api/founders/{slug}/summary` returns only opted-in totals. Sharing is off by default.

The turn response includes the transcript, extracted facts, saved-entry count, one insight in the selected language with its calculated basis, reply audio, a summary link, stage timings, incomplete-record count, and an estimated cost. Cost estimates use configurable rates for speech recognition, extraction tokens, and speech synthesis. They are estimates from service usage and do not include taxes.

Run the free tests with `.\venv\Scripts\python.exe -m unittest discover -s tests -q` from PowerShell.
