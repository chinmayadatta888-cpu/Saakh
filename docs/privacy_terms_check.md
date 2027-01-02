# Privacy and terms check

**Checked on 2 January 2027**, from Saakh's code and the providers' own pages. Every page below was read on that date.
This is a record of what we found, not legal advice. Where a page could not be read or was unclear, it says "not verified".

## The result

- **Use invented details only.** Two providers may use what we send to improve their products unless something is changed first: Sarvam (until
  the account opts out) and Tavily. Gemini does so too if the key is on the free tier.
- **Which Gemini tier this key is on: not verified.** The code cannot see it. Until the owner of the key confirms it in Google AI Studio, treat it
  as the free tier.
- Deleting data in Saakh deletes Saakh's copy. It does not reach copies that a provider keeps. The consent text says so.

## What leaves the computer

Nothing the owner says is sent before they agree to the consent text. The fonts are the one thing that loads earlier.

| What | Goes to | When | Code |
|---|---|---|---|
| **Audio:** the recording of each thing the owner says | Sarvam speech to text (`saaras:v4`) | Every spoken turn. Saakh's temporary file is deleted straight after. | `app/stt.py`, `app/main.py` |
| **Text:** every sentence Saakh speaks. It can hold names and amounts. | Sarvam text to speech (`bulbul:v3`) | Every spoken reply | `app/tts.py` |
| **Text and personal facts:** the owner's words and recent conversation; their name and preferences; remembered facts and call notes; cash in hand; customers who owe money, by name and amount; planned payments; weekly totals; the last 8 records | Sarvam language model (`sarvam-105b-conversations`) | Every turn that needs the model | `app/agent.py`, `app/context.py` |
| The same | Gemini API (`gemini-3.5-flash-lite`, then `gemini-3.1-flash-lite`) | Only when the model before it in the chain fails or is paused, and only if `GEMINI_API_KEY` is set | `app/providers.py`, `app/gemini.py` |
| **Text and personal facts:** the words of the call, up to 30 remembered facts, open items | The same model chain | Once after a call, to write its notes | `app/call_notes.py` |
| **Text:** up to the last 2,000 characters of what the owner said | The same model chain | In the background, up to 3 times, to learn the type of business | `app/prices.py` |
| **Price query:** item, unit, place and year, such as "buffalo price in Tamil Nadu India 2027 rupees per animal". No name, no amount, no conversation. | Tavily, if `TAVILY_API_KEY` is set | On a price question, and in the background for up to 3 main items once the type of business is known. Not if a recent price is saved. | `app/prices.py` |
| **Price query:** the same item, unit and place, with the web results | The same model chain | After a search, or to ask for a guess when there is none | `app/prices.py` |
| **Price query:** commodity and state | data.gov.in, only if `DATA_GOV_IN_API_KEY` is set | Farm produce sold by weight | `app/prices.py` |
| **No words:** IP address, browser details and the address of the page | Google Fonts | When the app's page opens, **before** consent | `web/index.html` |

- The item in a price query is written by the model. It is asked for a product name, but nothing blocks a person's name there.
- All model requests in Gemini's format carry `"store": false`. Sarvam's chat request has no such setting in our code.
- There is no CDN for scripts. The speech detector runs in the browser from our own files. Saakh Card pages load nothing from other sites.
- "Listen" on the consent screen uses the browser's own voice and reads only the fixed consent text. Whether a given browser makes that voice
  online: not verified.

## Sarvam: speech, voice and the first language model

| Question | What the official pages say |
|---|---|
| Training or improvement | **Yes, by default.** The privacy policy says inputs, prompts and outputs are used to train and improve its models unless the customer opts out in the account settings or by email. The Token Factory page says the same. The older EULA says the opposite (only with opt-in), but adds that the Terms of Service win in a conflict, and those point to the privacy policy. **We assume yes until the account has opted out.** |
| Is our account opted out? | **Not verified.** Only the account owner can see it. |
| Retention | Inputs and outputs: 30 days after last access by default, and the customer can change it. Usage logs: 1 year or longer. Zero retention exists for Token Factory on request. |
| Where | India, and it may be transferred to other countries. |
| Children | Not for under-18s without verifiable consent from a parent. |
| Other people's data | The customer must have the rights and consents for any personal data they send, including that of third parties. |
| Advice | The terms forbid tailored professional advice, financial advice included, without a qualified professional's involvement and clear disclosure of AI. Saakh discloses that it is an AI. No professional reviews its replies. |
| Not verified | The Data Processing Addendum (given on request only). Whether the Trust Center's statement that one customer's data never trains models for other customers covers a normal API account, since the privacy policy reads differently. |

Sources: [privacy policy](https://www.sarvam.ai/privacy-policy) (updated 29 July 2026), [terms of service](https://www.sarvam.ai/terms-of-service)
(effective 29 July 2026), [EULA](https://www.sarvam.ai/eula) (22 May 2026), [Token Factory](https://www.sarvam.ai/token-factory),
[Trust Center](https://www.sarvam.ai/trust-center). Accessed 2 January 2027.

## Gemini API: the fallback language model

| Question | Free tier ("Unpaid Services") | Paid tier (project with active billing) |
|---|---|---|
| Training or improvement | **Yes.** Google uses prompts and responses to improve its products, and human reviewers may read them. It tells developers not to submit sensitive, confidential or personal information. | No, unless the developer shares logs or joins the Contributor Tier. |
| Stored interactions | 1 day by default. Saakh sends `"store": false`, which opts out. | 55 days by default. The same opt-out applies. |
| Abuse monitoring | Prompts and outputs are kept for 55 days. The page does not separate the tiers. | The same. |
| How long data used for improvement is kept | Not verified: the pages read do not say. | Does not apply. |

Both tiers:

- The developer must be 18 or older, and the app must not be directed at, or likely to be used by, under-18s.
- The API is for professional or business purposes, not consumer use.
- In the European Economic Area, Switzerland and the United Kingdom, an app may be offered to users only on the paid tier.
- Google says not to rely on the service for financial or other professional advice.

**The tier we run: not verified.** No setting, log or file in this project shows it. `scripts/bakeoff_config.json` also says "unverified".
To check, open the key's project in Google AI Studio and see whether billing is active. Then write the answer here:

- Tier, checked by, and date: ______________________

Sources: [additional terms](https://ai.google.dev/gemini-api/terms) (effective 23 March 2026),
[abuse monitoring](https://ai.google.dev/gemini-api/docs/usage-policies), [data logging](https://ai.google.dev/gemini-api/docs/logs-policy),
[zero data retention](https://ai.google.dev/gemini-api/docs/zdr), [Interactions API](https://ai.google.dev/gemini-api/docs/interactions),
[pricing](https://ai.google.dev/gemini-api/docs/pricing). These addresses now open on `aistudio.google.com`. Accessed 2 January 2027.

## Tavily: web search for prices

| Question | What the official pages say |
|---|---|
| Training or improvement | **Yes.** The terms let Tavily and its AI providers use queries to train and improve models and services. The pages read give no opt-out for an account like ours. |
| Sharing | A query may be passed to other search providers, under their own policies. |
| Retention | No fixed period for queries. They are kept while needed or until a valid deletion request. |
| Personal data | Certain sensitive data must not be sent, such as government ID numbers, health and financial account details. We send only the item, unit, place and year. |
| Our users | We must give any needed privacy notices and get any needed consents, and bind end users to rules at least as strict as its acceptable use policy. **Saakh shows no such terms of use today.** |
| Saving prices | Nothing found that allows or forbids saving results. Saakh saves numbers, dates and links. |

Sources: [terms](https://www.tavily.com/terms) (updated 4 May 2026), [privacy policy](https://www.tavily.com/privacy) (24 November 2025),
[acceptable use policy](https://www.tavily.com/acceptable-use-policy) (21 October 2026). Accessed 2 January 2027.

## data.gov.in: mandi prices, only if its key is set

| Question | What the official pages say |
|---|---|
| Training or improvement | Not mentioned. |
| What it records | Site visits: IP address, browser, time and pages. Whether API calls are recorded the same way: not verified. |
| Retention | Not verified: no period is given. |
| Using the data | Under the Government Open Data License - India, for commercial and other purposes, with attribution. Saakh names the source and links to it. |

Sources: [policies](https://www.data.gov.in/policies), [terms of use](https://www.data.gov.in/terms-of-use), [licence](https://www.data.gov.in/Godl).
Accessed 2 January 2027.

## Google Fonts: the app's page

| Question | What the official pages say |
|---|---|
| What it receives | IP address, the address asked for, browser and system details, and the referring page. It sets and logs no cookies. |
| Use | To serve the fonts and for security. Google says it does not use it for profiles or targeted advertising. |
| Retention | Not verified: the page gives no period. |

Keeping the font files in this repository would end these requests. The fonts' licence allows it.

Source: [Google Fonts FAQ, privacy](https://fonts.google.com/faq#privacy). Accessed 2 January 2027.

## The consent text

The app shows this before the first call, in the chosen language. `tests/test_persona.py` fails if the text here and in the app differ.

> I'm Saakh, an AI. To answer you, I send your voice, your words and what I remember about you and your business to outside online services. They may keep these and use them to improve their services. I also save what you tell me, so I can help you next time. You can delete my copy at any time, but that does not delete theirs. This is a demo, so please use made-up details only.

| The text says | Because |
|---|---|
| Voice, words and remembered facts go to outside online services | The table above |
| They may keep them and use them to improve their services | Sarvam by default, Tavily, and Gemini's free tier |
| Saakh saves what the owner says | `docs/privacy_security.md` |
| Deleting removes only Saakh's copy | The providers' own retention, above |
| Made-up details only | The result above. This is a rule for the demo, which the app cannot enforce. |

A persona that agreed to an earlier wording is not asked again.

## Before any real founder uses it

These are open. None has been done.

1. Opt the Sarvam account out of training, and set or ask for the shortest retention.
2. Confirm that Gemini is on the paid tier, or remove `GEMINI_API_KEY` so that it is never used.
3. Decide how to keep under-18s out. The app does not ask for an age today.
4. Get advice on consent for customers whose names and debts the owner mentions, and on the limits that providers set on financial advice.
5. Write terms of use and a privacy notice for users, which Tavily's terms expect.
