# Architecture

One FastAPI server, one SQLite file and a page in plain HTML, CSS and JavaScript. Only speech, language models and price searches leave the computer.

```mermaid
flowchart LR
  subgraph page["Browser: phone on the page (SIMULATED call)"]
    mic["Microphone"] --> vad["Turn-taking<br/>Silero detector, in the browser"]
    speaker["Speaker"]
    sms["Messages<br/>(SIMULATED SMS)"]
  end

  subgraph server["FastAPI server on this computer"]
    rules["Python first: am I an AI?<br/>household savings, names, delete"]
    agent["Agent"]
    check["Check on every sentence<br/>figures, names, household"]
    tools["Python tools<br/>decision, options, credit, dues, message"]
    price["Price lookup"]
    cards["Cards<br/>page and QR code"]
    db[("SQLite<br/>hash-chained records, memory,<br/>messages, saved prices")]
  end

  stt["Sarvam speech to text"]
  llm["Language models<br/>Sarvam, then Gemini,<br/>then a fixed sentence"]
  tts["Sarvam text to speech"]
  web["Tavily web search<br/>and data.gov.in"]
  phone["Real phone or browser"]

  vad -- "speech" --> stt -- "text" --> rules -- "everything else" --> agent
  agent <--> llm
  agent <--> tools
  agent <--> price <--> web
  agent <--> db
  tools <--> db
  price <--> db
  agent -- "create_card" --> cards <--> db
  cards --> sms
  cards -- "private link" --> phone
  agent --> check -- "sentence by sentence" --> tts --> speaker
  rules -- "fixed answer" --> tts
```

## One turn

1. `web/turn.js` decides when the owner has finished, and `web/audio.js` sends the recording.
2. `app/stt.py` gets the words from Sarvam.
3. `app/mentor.py` answers some things itself, without a model: "are you a real person?", household savings, names and tone, "delete everything".
4. `app/agent.py` gives the rest to the first model that answers, with the shop's records and what Saakh remembers. The model chooses tools by
   meaning; `app/calculator.py`, `app/decision_tools.py`, `app/prices.py` and `app/cards.py` do the work.
5. Each finished sentence is checked before it is spoken. A figure must come from the owner, the records, a tool or a sum that Python can repeat.
   A sentence that fails is written again once; after that a prepared answer takes over.
6. `app/tts.py` turns each sentence into speech while the next one is still being written.

## Parts

| Part | Files | Notes |
| --- | --- | --- |
| Model order and failures | `providers.py`, `failures.py`, `gemini.py`, `sarvam.py` | A model that fails twice in a row is skipped for a minute |
| Records | `store.py`, `chain.py`, `schema.sql` | Saved only after the owner confirms. Each row carries the hash of the one before, so changes can be detected |
| Memory | `memory.py`, `call_notes.py`, `secretbox.py` | Facts and notes after each call, encrypted |
| Prices | `prices.py` | Saved price, then mandi prices, web search, or a guess that is called a guess |
| Cards | `cards.py`, `card_page.py`, `card_routes.py`, `card_urls.py`, `network.py` | Counted from the records at each opening. Only a hash of the link is stored |
| Spending | `paid.py`, `ledger.py` | Only the server may make paid calls, up to a daily budget |
| Sample shops | `sample_business.py` | Synthetic, and labelled on every card |

`BRAIN=legacy` starts the earlier pipeline (`planner.py`, `turn_engine.py`, `rewriter.py`), kept as a way back. Some of its checks are shared.

## Main addresses

| Address | Purpose |
| --- | --- |
| `GET /` and `GET /health` | The page, and whether the server runs |
| `POST /api/consent` | Creates a persona after the owner agrees |
| `POST /api/converse/stream` | One turn of a call, answered sentence by sentence |
| `POST /api/call/end` | Starts the notes of a finished call |
| `POST /api/messages`, `/api/messages/read` | The simulated SMS thread |
| `GET /c/{token}`, `GET /b/{slug}` | A private card, and a public business card |
| `POST /api/business-card`, `/approve`, `/stop` | Show, publish and take down the business card |
| `POST /api/sample-business` | Loads the synthetic shop into an empty persona |
| `POST /api/delete-my-data` | Deletes everything of this persona in one transaction |
| `GET /card/{slug}` | The older card with totals only, if the owner shares it |

Every other address is listed at `/docs` while the server runs.
