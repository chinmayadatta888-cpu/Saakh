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
- [ ] Say nothing: Saakh greets once, about 1.5 seconds after the timer starts.
- [ ] Call again and speak straight after the connected tone: no greeting. Say only "hello" / "vanakkam" / "namaste": one short introduction.
- [ ] Talk with no button. Pause for about half a second in mid-sentence, then go on: it stays one turn.
- [ ] Talk over Saakh: the voice stops at once and your first words appear in the caption.
- [ ] With headphones, then with laptop speakers: Saakh must not interrupt itself. If it does twice, the headphones hint appears.
- [ ] Turn on "Fallback: tap to talk" on the contact screen: the talk button appears on the call and works. Turn it off again.
- [ ] Press the ` key on localhost (or open with `?dev=1`): the latency table appears, in ms from the end of your speech.
- [ ] Mute and Hold each stop listening and show their state; End call plays the ended tone and returns to the contact.
- [ ] Deny the microphone: the call says so, Saakh still greets, and the tap button appears. Allow it and tap: the button goes away.
- [ ] Stop the server with the page still open and call: the call ends with "Saakh's server is not answering".
- [ ] Privacy & Saakh Card: set a PIN, share and stop sharing the card, delete data.
- [ ] `/?demo=pushback`: Phone → Saakh → Open offline demo shows the synthetic story.

## Phone browser over HTTPS

- [ ] Below 520 px the frame disappears and the screen fills the viewport.
- [ ] Microphone, tones, and returned audio work.
- [ ] No real call is placed; the call stays labelled `SIMULATED CALL`.

## Current boundary

Confirmed entries are append-only. “No” discards pending facts before any database write. Card sharing is under the Saakh contact; printing is done from the public card page.
