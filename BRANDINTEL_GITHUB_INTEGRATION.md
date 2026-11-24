# BrandIntel AI — GitHub integration specification for Codex

This is an implementation addendum to BRANDINTEL_API_FIRST_CODEX_PROMPT.md. If the previous specification conflicts with this addendum, use this addendum for repository integrations. Inspect the existing project and preserve working functionality. Implement a single automatic API-first naming workflow; no user-selectable research modes, paid-by-default providers, or custom model training. Do not replace the existing application with a third-party demo.

## Repository inventory and implementation choices

| Repository | Role | Integration approach |
|---|---|---|
| https://github.com/searxng/searxng | Self-hosted metasearch | Optional internal HTTP JSON search adapter. Use official setup documentation; enable JSON output, restrict network exposure, and configure timeouts. |
| https://github.com/BerriAI/litellm | Multi-provider LLM gateway | Optional server-side gateway if the existing provider abstraction needs it. Keep direct Gemini, Groq, OpenRouter adapters if simpler. Explicitly allowlist free models, never assume the gateway enforces free pricing. |
| https://github.com/unclecode/crawl4ai | Web content extraction | Optional isolated service or hosted free-tier adapter. Fetch selected public competitor pages only; enforce URL and egress protections. |
| https://github.com/NaturalNode/natural | Node.js NLP | Use the package for phonetics, tokenization and string similarity; add tests and multilingual limitations. |
| https://github.com/rapidfuzz/RapidFuzz | Python fuzzy matching | Use only if the existing Python backend or optional worker justifies it; otherwise use a suitable TypeScript equivalent and avoid duplicate services. |
| https://github.com/thorwhalen/brand | Naming and scoring workbench | Apache-2.0 at time of review; evaluate candidate generation, phonetic scoring and availability modules in isolation. Audit small-project maturity and external provider behavior. Do not rely on US-centric registry checks for Indian names. |
| https://github.com/vruntime-labs/nameforge | Naming algorithm reference | MIT at time of review; inspect current implemented features, not roadmap promises. Port useful audited rule-based logic and official trademark portal shortcuts; do not treat links as completed checks. |
| https://github.com/dwyl/english-words | Vocabulary dataset | Optional curated word subset; inspect source data terms and licenses. Filter inappropriate, obscure and irrelevant words. |
| https://github.com/firecrawl/firecrawl | Alternative extraction service | Optional only if needed; review self-hosting capability and licensing, and prefer a single extraction adapter at first. |

These repositories were shortlisted from public descriptions, not fully security-audited or execution-tested. Recheck current repository documentation, dependency versions, licenses and usage terms before adopting code. Preserve notices and attribution. Do not copy code with incompatible licensing. Record pinned versions or commit SHAs and third-party notices. Do not clone every repository into the application root or execute arbitrary upstream installation scripts without inspection. Prefer published packages and stable official APIs.

## Target workflow

1. Accept tagline/business brief and optional preferences. Extract a structured brand profile with existing AI APIs.
2. Research market naming patterns, competitors and linguistic roots using a common search-provider interface. Use Serper, Tavily, Brave, SerpAPI, SearchAPI or SearXNG as configured; select one provider per query, fail over on failures or exhausted quota, and cross-check selected high-value findings only.
3. Enrich vocabulary with Datamuse, Dictionary and Wikimedia when useful. Use audited deterministic naming algorithms for portmanteaus, syllable combinations, phonetics and word blends. Keep language and cultural limitations explicit.
4. Generate a diverse candidate pool through existing free-tier Gemini/Groq/OpenRouter/Cerebras integrations, together with deterministic generation. Do not train or download a local LLM. Never send secrets or private business details unnecessarily to third-party services.
5. Normalize Unicode, remove duplicates, compare edit distance and phonetic similarity, and reject irrelevant/generic/offensive names. Use language-aware scoring where feasible; English phonetics cannot reliably verify Hindi/Sanskrit pronunciation.
6. Rank survivors with the existing weighted brand score and separate conflict-risk and verification-coverage scores. Shortlist only the strongest candidates for live checks.
7. Run exact-name, industry, regional and similar-name searches. Use permitted domain registration and registrar checks; DNS/RDAP absence alone is not proof of availability. Include official IP India/WIPO/MCA manual links if authorized automated access is unavailable. Never label a candidate legally cleared or guaranteed unique.
8. Return top 10 names and one provisional winner, with name meaning, pronunciation, tagline suggestions, score breakdown, source URLs, evidence timestamp, verification status and limitations. If verification is incomplete, report that explicitly.

## Provider architecture

Retain existing framework and routes. Add or adapt modules for `search`, `extract`, `llm`, `vocabulary`, `candidate-generation`, `similarity`, `verification`, `ranking`, and `cache`. Use typed contracts, Zod/schema validation where appropriate and a common error/status model. Keep search and LLM provider selection independent. Support optional integrations through feature flags and health checks; missing credentials must not prevent use of working providers.

Suggested environment variables (only add those actually implemented):

```env
FREE_ONLY=true
ALLOW_PAID_APIS=false
AUTO_PROVIDER_FALLBACK=true
ENABLE_CACHE=true
GEMINI_API_KEY=
GROQ_API_KEY=
OPENROUTER_API_KEY=
CEREBRAS_API_KEY=
SERPER_API_KEY=
TAVILY_API_KEY=
BRAVE_SEARCH_API_KEY=
SERPAPI_API_KEY=
SEARCHAPI_API_KEY=
SEARXNG_BASE_URL=
LITELLM_BASE_URL=
LITELLM_API_KEY=
CRAWL4AI_BASE_URL=
FIRECRAWL_API_KEY=
```

Enforce cost controls in backend code, not merely environment variables. Track quotas, reject models/providers with unknown or paid pricing in free-only mode, respect retry-after, cap requests and tokens, and stop before paid overages. Configure provider-side spending controls or disable billed providers if free-only usage cannot be assured. Self-hosted services still incur infrastructure/electricity costs and upstream search limits. Do not claim unlimited free service.

## Security and implementation order

- Inspect existing source, git status and dependency manifests; do not delete user changes. Update PLAN.md with the selected integration approach.
- First implement provider adapters and the existing core naming pipeline, then add Natural or an equivalent deterministic similarity engine. Evaluate Brand/NameForge code in a separate review location before adoption.
- Add SearXNG and Crawl4AI as optional services only if needed. For Windows development, document native or Docker setup where supported; do not make Docker compulsory for users who use hosted APIs.
- Cache normalized queries and candidate checks with provider-specific TTLs; bound concurrency, timeout, retry and cancellation. Preserve partial results and show genuine progress.
- Validate all remote content as untrusted data. Protect against SSRF (private IP ranges, DNS rebinding, redirects, unsafe schemes), prompt injection, secrets leakage and unbounded scraping. Respect robots, provider terms, access restrictions and rate limits. Never bypass authentication or CAPTCHA.
- Update .env.example, README.md, third-party notices and API documentation. Store keys only server-side; do not commit actual secrets.
- Add unit tests for normalization, phonetics, deterministic generation, scoring and risk separation. Add mocked provider tests for rate limits, paid model rejection, missing credentials, fallback, malformed results, cancellation and unknown verification. Test end-to-end tagline-only workflow and run build, lint, typecheck and relevant tests.

## Completion criteria

Implement working code, not just a plan. Report exactly which libraries/services were integrated, which were rejected and why, selected versions/licenses, test results, actual live checks (only when authorized credentials are available), limitations and required setup. Do not claim live integration succeeded based on mocked tests. Keep the single automatic research workflow, free-first provider policy and existing product UI. Do not commit, push or deploy to external services unless the user explicitly requests it.
