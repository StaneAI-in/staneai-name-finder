# Local API

All mutation routes accept JSON on the same loopback origin. The public workflow accepts business preferences. Research modes, engine and provider settings from older clients are normalized to current server policy.

| Route | Contract |
| --- | --- |
| GET /api/settings | Configuration flags, free-only status, eligible model order, search order, observed provider connection health and naming styles. No credentials. |
| POST /api/brand/analyze | A brief object. Returns a fast local preview of brand attributes. Full research requests also attempt cloud inference. |
| POST /api/research/start, /api/names/generate, /api/names/refine | Start the automatic workflow. Returns HTTP 202 with an opaque id. Refinement supports previously rejected names, style, length and similar-name cues. |
| GET /api/research/status?id=… | Actual completed stages and state. Completed jobs include a report. |
| POST /api/research/cancel | Supply id. In-flight requests may finish before cancellation is observed. |
| POST /api/names/verify | Supply a brief and candidate name. Refreshes provider evidence using server policy and quotas. |
| POST /api/names/compare | Completed run id and an array of up to five names. |
| POST /api/report/export | Completed run id. Returns the full JSON report. The browser can export its locally updated copy. |
| POST /api/history/clear | Clears in-process research and SQLite evidence cache. Daily request counters survive history deletion. |

Minimum input

The name search studio starts with `POST /api/studio/start` using the same brief. Poll `GET /api/studio/board?id=…` for independent tab states and call `POST /api/studio/refresh` with `id` and `tab` to replace one batch. A search board stays in server memory. Selection buckets live in SQLite. `GET /api/studio/selections` reads the selection list. POST to the same path with a board id, candidate name and stage 1 to add it. Subsequent moves include the name and adjacent numeric stages `from` and `stage` (0 remove, 1 bucket, 2 shortlist, 3 final). `POST /api/studio/verify` checks a saved selection by its id using the saved brief.

```json
{"brief":"Ghar jaisa lunch for office teams"}
```

Optional preferences include industry, audience, services, vision, geography (market), positioning, style, language, keywords, exclusions, word/character limits, preferred domain extensions and a two-letter play_country code. See backend/pipeline.py for field names and bounds.

A report includes mode=automatic, actual naming engine, profile source, semantic cues, checked sources, provider failures, the candidate pool size, up to ten names and an optional provisional winner. Each name includes branding score and breakdown, conflict-risk assessment (risk_score is nullable), coverage, intended meaning, pronunciability guidance, design recommendations and source-level evidence with timestamps. A zero observed conflict score describes the evidence returned by bounded checks. Registry and social availability require their own evidence.

Invalid requests return 400, invalid origins 403, excessive bodies 413 and rate-limited starts 429. If generation fails, a studio tab returns `state=error` with an empty `names` array and a diagnostic message. A research job returns `state=failed` with an error. A successful generation can still produce partial research evidence.

Each new studio result and report finalist includes `name_source` and the successful `key_slot` (1 through 4). Studio `usage` and report `generation` include `key_events` with the provider, slot number and reason for a skipped or exhausted key. The report’s `engine` identifies the provider that supplied the candidate batch.

Older saved reports can contain local suggestions with a `technique` attribution. New automatic reports have `generation.pattern_candidates=0`.
