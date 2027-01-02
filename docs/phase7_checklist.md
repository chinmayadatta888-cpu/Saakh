# Phase 7 manual test checklist

Run the server from PowerShell in `D:\saakh`:

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open `http://localhost:8000` on the laptop. A phone browser needs HTTPS before it will allow microphone access. Use a properly hosted HTTPS copy for phone testing. Do not install a tunnel or change browser or computer security settings for this checklist.

## Laptop browser

- [ ] Home screen shows inside the phone frame with no page scrollbar; the clock is correct. A dummy app shows "Demo app".
- [ ] Switch தமிழ், తెలుగు, English at the top right; every string in the phone changes, and the choice survives reload.
- [ ] Phone → Contacts → Saakh → Call. Without consent, the consent screen appears first, with one line and "I agree". Going back creates no profile.
- [ ] Allow the microphone. Hear the ring tone, then the connected tone; "calling…" becomes a running timer.
- [ ] Say nothing: Saakh greets once, about 1.5 seconds after the timer starts.
- [ ] Call again and speak straight after the connected tone: no greeting. Say only "hello" / "vanakkam" / "namaste": one short introduction.
- [ ] Talk with no button. Pause for just under a second in mid-sentence, then go on: it stays one turn.
- [ ] Talk over Saakh: the voice stops at once and your first words appear in the caption.
- [ ] With headphones, then with laptop speakers: Saakh must not interrupt itself. If it does twice, the headphones hint appears.
- [ ] Turn on "Fallback: tap to talk" on the contact screen: the talk button appears on the call and works. Turn it off again.
- [ ] Press the ` key on localhost (or open with `?dev=1`): the latency table appears, in ms from the end of your speech.
- [ ] Mute and Hold each stop listening and show their state; End call plays the ended tone and returns to the contact.
- [ ] Deny the microphone: the call says so, Saakh still greets, and the tap button appears. Allow it and tap: the button goes away.
- [ ] Stop the server with the page still open and call: the call ends with "Saakh's server is not answering".
- [ ] Privacy & Saakh Card: share and stop sharing the card. "Delete my data and start fresh" asks once, without a PIN.
- [ ] First call, say nothing: Saakh introduces itself once and asks your name. Answer with just your name.
- [ ] Say "call me Ravi anna", "from now on your name is Sakhi", "talk shorter": each one works in the same reply, and still after a server restart.
- [ ] End the call, wait half a minute, call again: it greets you by name, without an introduction, with at most one open item.
- [ ] Ask "Are you a real person?": it says it is an AI, under its new name.
- [ ] Say "delete everything", then "yes": it starts again and asks your name.
- [ ] `/?demo=pushback`: Phone → Saakh → Open offline demo shows the synthetic story.

## Cards and messages

- [ ] Settings → Load sample business (synthetic), on a fresh persona. Loading it again is refused.
- [ ] In a call say "send me yesterday's sales": Saakh says one line without a question, a sound plays, and the banner slides down. The call goes on.
- [ ] Say it in Telugu ("నిన్నటి అమ్మకాలు నాకు పంపు") and in Tamil ("நேத்து விற்பனையை எனக்கு அனுப்பு"): the message and the card are in that language.
- [ ] Ask only "how much did I sell yesterday?": Saakh answers and sends nothing.
- [ ] Say "send me the sales": Saakh asks which days, once.
- [ ] Tap the banner: the thread opens while the call continues. Return to call works. The badge goes away after reading.
- [ ] Run `python -m scripts.network_check`, open its `/health` address on a real phone, then scan the QR of a card. On college Wi-Fi use the phone's hotspot.
- [ ] Settings → Business card: approve two items, one with its price. Open the public link: nothing else is shown.
- [ ] Delete the data: the thread is empty and the old links say that the card is not available.

## Phone browser over HTTPS

- [ ] Below 520 px the frame disappears and the screen fills the viewport.
- [ ] Microphone, tones, and returned audio work.
- [ ] No real call is placed; the call stays labelled `SIMULATED CALL`.

## Current boundary

Confirmed entries are append-only. “No” discards pending facts before any database write. Card sharing is under the Saakh contact; printing is done from the public card page.
