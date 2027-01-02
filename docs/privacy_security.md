# What Saakh stores, and how it is protected

This describes the prototype as the code works today. It is not a promise about a later product.

## Who a persona is

A persona is made when someone taps "I agree". Nothing about a person is stored before that. The browser keeps a random id in
its local storage, and the database keeps only a keyed hash of it. There is no PIN and no phone login in the prototype.
The older phone and PIN code is still there, switched off by `PHONE_PIN_LOGIN=false`.

**Limits.** Whoever uses the same browser profile is the same persona. Clearing the browser's storage loses access to the persona,
but does not delete its rows. To delete them, use "Delete my data and start fresh" first.

## What is encrypted in `saakh.db`

AES-256-GCM, with a key derived from `PHONE_HASH_KEY` in the environment. Each text is bound to its persona, so a row that is
copied to another persona cannot be read there.

| Encrypted | Where |
| --- | --- |
| The owner's name, a custom form of address, Saakh's chosen name | `preferences` |
| Remembered facts: business, place, products with costs and prices, who owes money, goals, limits, decisions | `facts.details` |
| The words of a call until its notes are written | `call_messages.content` |
| Call notes and open items | `call_notes` |
| The running conversation | `conversation_sessions.state_json` |
| Transcripts of confirmed records | `turns.transcript`, `turns.extraction` |

## What is NOT encrypted

- **Confirmed records** (`entries`): dates, items, amounts, and **the names of customers**. They are hash-chained, so a change can be
  detected, but anyone who can open the file can read them.
- `open_threads`, `business_commitments`, `business_cash_positions`, `product_costs`, `insights`.
- The `founders` row: a display name if an older flow set one, the language, and the time of consent.
- Settings that are not text of a person: sir/garu/anna/akka, reply length, formality. Also the kind, date and confidence of each fact, and the days of use.
- The names of things whose market price was looked up (`price_facts`, `price_searches`).
- Rows written before encryption was added. They are still read, and were not rewritten.
- The whole file: there is no full-database encryption. Turn on disk encryption on the computer for that.

**The key is on the same computer as the database**, in the server's environment. Encryption helps if the database file alone is
copied or shared. It does not help against someone who controls the computer or can read its environment. If the key is lost or
changed, encrypted text cannot be recovered and saved personas are not found.

## What leaves the computer

- The recorded speech goes to Sarvam for recognition, and the reply text goes to Sarvam for the voice.
- Each turn sends the model (Sarvam, or Gemini as a fallback) the conversation, recent records, preferences and remembered facts, in readable form over HTTPS.
  After a call, the words of that call are sent once more to write the notes.
- A price question sends the item and the region to the search provider.

Use synthetic data only with these services. See `privacy_terms_check.md` for their terms.

## How long things are kept

- The words of a call are deleted when its notes are written. If no model could write them, they are deleted at the first attempt made more than 7 days later.
- The newest 24 messages of each session stay in its encrypted state until the persona is deleted.
- Facts, notes and preferences stay until the persona is deleted or the owner corrects them.

## Deleting

"Delete my data and start fresh", or saying "delete everything" and then yes, removes every row of the persona in one transaction
and starts an empty one. SQLite overwrites the deleted rows (`secure_delete`). The consent, the language and the browser id carry over to the new persona.
A notes job that is still running for the old persona cannot write anything afterwards.

It does not reach copies of the file that someone made earlier, or what the providers keep under their own terms.

## Logs

Logs hold times, model names, counts, the names of changed settings, and the amounts in a reply with where each came from.
They hold no words of the owner or of Saakh, no names, and no keys. `tests/test_isolation.py` checks this, for the calls it makes.

## Keeping personas apart

Every read and write of memory takes the persona's id from the browser id, never from the request. A session id of another persona is
ignored and a new session is started. `tests/test_isolation.py` checks reading, changing, deleting and ending another persona's call.
