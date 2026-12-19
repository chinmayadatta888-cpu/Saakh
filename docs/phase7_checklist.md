# Phase 7 manual test checklist

Run the server from PowerShell in `D:\saakh`:

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open `http://localhost:8000` on the laptop. A phone browser needs HTTPS before it will allow microphone access. Use a properly hosted HTTPS copy for phone testing. Do not install a tunnel or change browser or computer security settings for this checklist.

## Laptop browser

- [ ] Visit in a fresh browser profile. Confirm the language picker shows தமிழ், తెలుగు, and English in native script.
- [ ] Choose each language in turn. Confirm consent, AI disclosure, simulator labels, examples, controls, errors, read-back labels, and support placeholder all use only that chosen language.
- [ ] Confirm the consent speech uses the chosen language after tapping Hear consent. Confirm declining consent creates no profile.
- [ ] Choose “No”. Confirm the page says no profile was created and does not continue to recording.
- [ ] Reload, accept consent, and confirm the call page opens in the saved language. Check that the private browser token and language remain in local storage after reload.
- [ ] Change from one language to another. Confirm the founder's saved language changes without a PIN and no previous-language labels remain.
- [ ] Confirm the localized AI notice and simulated keypad-phone label are clear. The English option must say `SIMULATED CALL`.
- [ ] Tap the large microphone button and allow microphone access. Confirm the listening state, listening chime, visible countdown, stop button, thinking tone, and success cue.
- [ ] Speak a short note in each selected language. Confirm the upload is a mono, 16 kHz WAV and every reply stays in the selected language.
- [ ] Confirm a new conversation begins with a greeting that clearly identifies Saakh as AI, then asks about business only.
- [ ] Leave a sale price or quantity out. Confirm Saakh asks one short clarification question and the picture read-back appears before saving.
- [ ] Confirm “Yes” saves the pending facts and “No” discards them, clears the picture, and asks you to say the details again.
- [ ] Test the “Why”, price what-if, “What should I do”, “Done”, and “Talk to a person” chips. Confirm the what-if says it assumes the same number of units and does not predict demand.
- [ ] Leave the microphone running. Confirm it stops at 30 seconds and does not record longer.
- [ ] Confirm returned speech uses the selected language and starts after the tap that began the turn. If the browser blocks playback, confirm the replay button works after a tap.
- [ ] Try a silence or unclear note. Confirm the page tells the user exactly what short business sentence to say next and never displays a raw exception.
- [ ] Confirm `insufficient_data` asks for more recorded business days and does not offer a made-up comparison.
- [ ] Open Details and confirm stage timings, estimated cost, and incomplete count are readable.
- [ ] Confirm no PIN is requested for an ordinary voice turn. Open Private settings and test setting a PIN; then test changing it with the current PIN.
- [ ] Test deletion with a wrong PIN, then with the correct PIN and confirmation checkbox. Confirm the profile is deleted and the page returns to consent.
- [ ] Tap “Talk to a person”. Confirm it clearly says that live human support is not connected.
- [ ] Deny microphone permission. Confirm the page explains exactly how to allow the site microphone permission and how to retry.
- [ ] Reload through `http://localhost:8000` and confirm microphone access works on localhost without HTTPS.

## Phone browser over HTTPS

- [ ] Open the hosted page over HTTPS. Test Tamil and Telugu fonts, language switching, large controls, high contrast, and the one-handed layout.
- [ ] Test consent speech and buttons, microphone permission, recording, countdown, stop, and returned audio.
- [ ] Rotate the phone and confirm the countdown and microphone control remain visible.
- [ ] Deny microphone access once. Follow the page's browser-permission instructions and retry.
- [ ] Confirm audio playback works or the replay button appears when autoplay is blocked.
- [ ] Confirm no real phone call is placed; the keypad phone remains labelled `SIMULATED CALL`.

## Current boundary

Confirmed entries are append-only. “No” discards pending facts before any database write. The Phase 8 card, QR, and sharing control are not part of this page.
