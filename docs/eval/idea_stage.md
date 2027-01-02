# Idea-stage suite and trailing questions, live

**Date:** 2027-01-02. Synthetic founders only. Run with `.\venv\Scripts\python.exe -m scripts.run_golden_suite --system ideas`
(or `live`), and add `--record` to refresh the answers that the offline test repeats.

The run, and the offline test, fail when more than 20% of a suite's replies end in a question. The share is measured on
Saakh's own sentences, before Python adds the note about where a price came from.

The gates check length, that the model (not the fallback) answered, and that prices carry their source. They do not
judge whether the advice is good, so read the replies. Web prices differ from one search to the next.

Tavily's terms, read on 2027-01-02, neither allow nor forbid saving results, as far as we found. Saakh saves only numbers, dates and links.
They do let Tavily use the queries to improve its services ([privacy_terms_check.md](../privacy_terms_check.md)).
