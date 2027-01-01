# Phase 7 manual test checklist

Run the server from PowerShell in `D:\saakh`:

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open `http://localhost:8000` on the laptop. A phone browser needs HTTPS before it will allow microphone access. Use a properly hosted HTTPS copy for phone testing. Do not install a tunnel or change browser or computer security settings for this checklist.

## Laptop browser

- [ ] Home screen shows inside the phone frame with no page scrollbar; the clock is correct. A dummy app shows "Demo app".
- [ ] Switch தமிழ், తెలుగు, English at the top right; every string in the phone changes, and the choice survives reload.
- [ ] Phone → Contacts → Saakh → Call. Without consent, the consent screen appears first; decline creates no profile.
- [ ] Allow the microphone. Hear the ring tone, then the connected tone; "calling…" becomes a running timer.
- [ ] Speak after the greeting (hands-free) and also with tap-to-talk; replies stay in the selected language.
- [ ] Mute and Hold each stop listening and show their state; End call plays the ended tone and returns to the contact.
- [ ] Deny the microphone; the contact screen explains how to allow it.
- [ ] Privacy & Saakh Card: set a PIN, share and stop sharing the card, delete data.
- [ ] `/?demo=pushback`: Phone → Saakh → Open offline demo shows the synthetic story.

## Phone browser over HTTPS

- [ ] Below 520 px the frame disappears and the screen fills the viewport.
- [ ] Microphone, tones, returned audio and the replay button work.
- [ ] No real call is placed; the call stays labelled `SIMULATED CALL`.

## Current boundary

Confirmed entries are append-only. “No” discards pending facts before any database write. Card sharing is under the Saakh contact; printing is done from the public card page.
