# Architecture

A single-user browser client calls the loopback Python HTTP API. All keys and routing decisions stay on the server. The UI polls real stage completions and supports cancel, retry, comparison, history, favorites and export.

1. Public routes normalize legacy controls through backend/workflow.py. Validation and orchestration use backend/pipeline.py. Deterministic analysis preserves the brief's explicit constraints. An eligible cloud provider can contribute a validated profile.
2. backend/integrations.py adapts model, search, vocabulary and extraction responses. The router deduplicates queries, performs bounded fallback and carries forward partial evidence. SearXNG is an optional admin-configured loopback integration. Jina targets are restricted to supported public sources. Responses are treated as data and rendered as text.
3. The public workflow generates proposals through the naming APIs. backend/naming.py filters and scores their responses. backend/similarity.py provides optional RapidFuzz acceleration and an equivalent fallback. English phonetic comparisons are approximate. Non-ASCII names use Unicode-aware comparison.
4. Finalists receive web, Google Play, domain and manual registry evidence. The strongest eligible candidate is provisional; insufficient evidence yields a ranked shortlist pending verification. Availability, brand score and observed risk are separate.
5. backend/policy.py gates outbound HTTP destinations and account/model eligibility. SQLite tracks daily attempts. HTTP 429 responses record retry-after cooldowns, and transient connectivity failures back off. All requests have timeouts, bounded response sizes and redirect restrictions. Server code sends read-only requests to the registrar. No tool executes page content.
6. Research evidence is cached in .local/research.sqlite with provider-specific TTLs. Daily usage resides in .local/quotas.sqlite. Jobs stay in memory, while saved reports and favorites are browser-local. The API uses a static-file allowlist, body limits, origin checks and queue limits.

New shortlists require a usable response from an eligible naming API. Saved reports and selections retain their original sources. See README.md and THIRD_PARTY_NOTICES.md for deployments, versions and source-review boundaries.
