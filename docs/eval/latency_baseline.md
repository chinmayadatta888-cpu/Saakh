# End-to-end latency baseline

**Status:** pending the developer's live run. The repo currently has no tracked
synthetic audio clip under 30 seconds. No live call or spend was made for this
baseline.

When a synthetic Tamil clip is available at
`samples/synthetic/latency.wav`, the script runs five end-to-end turns in a
temporary database. It requires `RUN_LIVE=1`, reads `SARVAM_API_KEY` only from
the PowerShell process environment, disables `.env` loading, and stops before a
projected spend above ₹9.50. It reports STT, extraction, insight, TTS and total
latencies as minimum, median and maximum, plus estimated per-turn and total
cost. It stores no audio or transcript in this report.

| Stage | Min ms | Median ms | Max ms |
|---|---:|---:|---:|
| STT | pending | pending | pending |
| Extract | pending | pending | pending |
| Insight | pending | pending | pending |
| TTS | pending | pending | pending |
| Total | pending | pending | pending |

No private founder recording may be used. The input file must be synthetic.
