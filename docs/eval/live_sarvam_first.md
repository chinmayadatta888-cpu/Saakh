# Golden Founder Suite, live: Sarvam first

**Date:** 2027-01-02. **Chain:** sarvam-105b-conversations, gemini-3.5-flash-lite, gemini-3.1-flash-lite, template.
**Data:** synthetic founders only. Two runs of the 19 scenarios, 38 turns, all answered by Sarvam.

| Measure | Result |
|---|---|
| Hard gates passed | 37/38 (97.4%); 19/19 and 18/19 |
| Time to first audio, median | 1,280 ms |
| Time to first audio, p90 | 1,825 ms |
| Turns with one model call | 31/38, mean 1.21 |
| Replies longer than 3 sentences | 6/38 |

Time to first audio runs from the server receiving the text to the first audio leaving it. A caller also waits for
the end-of-speech silence (1,300 ms), during which the speech is already being transcribed.

The failed gate is the polarity rule: "the real number is a bit lower" (after the gas bill) was read as a claim
that sales fell.

The gates check facts, not judgment. They passed "The gas bill isn't in there, so that's the real profit", which is
wrong. Read the replies before trusting the pass rate. The Tamil and Telugu wording needs a native speaker's review.

Run it again with `.\venv\Scripts\python.exe -m scripts.run_golden_suite --system live` (about a minute, a few rupees).
