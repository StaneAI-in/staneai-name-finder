# StaneAI Business Name Finder

Enter a tagline in English or Hinglish and select **Name Search**. Five tabs open together, each aiming for ten different names. Wordplay pairs Gemini with Datamuse, Market pairs Groq with Serper, Discovery pairs OpenRouter with Tavily, Minimal pairs Gemini with SearchApi, and Story pairs Groq with Jina Reader using a Wikipedia reference. Each new name identifies the model provider and key slot that returned it. A tab reports the reason if generation fails. Refresh one tab to get a new batch while keeping the others. Restrictive filters can yield fewer than ten.

Select **Add to bucket**, then **Shortlist**, then **Finalize**. All three lists persist across searches and server restarts in `.local/selections.sqlite` without an application-imposed selection limit. The Finalize name tab offers web, domain and Google Play checks on demand. The separate **Generate research report** action retains the detailed research, comparison, export and favorites workflow.

Gemini, Groq and OpenRouter each accept four keys. The server starts with slot 1, skips rejected keys and exhausted quotas, then tries the next eligible provider. Keys sharing a quota group share its rate-limit cooldown. Give independently limited slots distinct `*_KEY_n_QUOTA_GROUP` values in `.env`. Unassigned slots share a group. Each provider enforces its own limits. [Gemini quotas](https://ai.google.dev/gemini-api/docs/rate-limits) · [Groq rate limits](https://console.groq.com/docs/rate-limits) · [OpenRouter limits](https://openrouter.ai/docs/api_reference/limits)

## Open the app

On Windows, double-click **Start Name Finder.cmd**. Alternatively run the commands below and visit http://127.0.0.1:8765.

```powershell
python app.py
```

Python 3.11+ is required. This single-owner app binds to loopback. Keep the terminal open while using it. To change the port set STANEAI_PORT before starting. The public API and browser use the same automatic workflow. Older saved reports can still be opened, compared and refined. Use **Analysis** to inspect sources, save or reject names, request refinements or recheck current evidence.

## Provider setup and costs

Keys belong in the local .env file. The server reads changes on restart. Copy .env.example only when creating a new configuration. Settings displays account eligibility separately from runtime evidence. Each run may send a shortened brief to an eligible model, words to vocabulary providers, keywords and finalist names to search providers, and prospective domains to registration providers.

Under **Settings → API connections**, a provider can be enabled for free-only use after the owner confirms every configured key has paid overages blocked at that provider. This saves the local confirmation across restarts. Clearing the checkbox withdraws it. Provider-side billing settings are managed on the provider account.

- By default, FREE_ONLY=true and ALLOW_PAID_APIS=false. OpenRouter uses the free router model. All new names in search, reports and refinements come from eligible naming APIs. Settings shows which provider keys loaded and which are eligible. Gemini, Groq and optional Cerebras require an eligible account and the allowlisted default model under the free-only policy.
- HARD_CAPPED_FREE_PROVIDERS is a server-admin declaration for accounts whose provider-side billing is disabled or hard-limited to zero. For example, add groq only after confirming that setting on the Groq account. An API key alone does not establish eligible free usage. Do not list a service whose overage policy is unknown. An unverified Google Play account still receives manual search links. SerpApi can also establish eligibility from its free-plan account endpoint.
- Search considers configured SearXNG, eligible Serper, Tavily, SearchApi, SerpApi, Brave and anonymous Mwmbl. One provider answers each query, with bounded fallback and selective corroboration of potential conflicts. AUTO_PROVIDER_FALLBACK=false stops fallback after a failed attempt.
- Free model keys follow the provider's quota. To add a lower local UTC daily cap, set `DAILY_REQUESTS_PER_MODEL_KEY` or `DAILY_PROVIDER_REQUESTS`. SQLite reserves each attempt before sending it. Research defaults to 100 attempts per provider per day. Metered accounts require both FREE_ONLY=false and ALLOW_PAID_APIS=true.
- Datamuse, Free Dictionary and Wikipedia contribute lexical or reference evidence. A configured, eligible Jina account can read a selected supported public article. The web search snippet remains available if extraction is skipped. Rankings never treat a missing domain registration record as confirmed availability.
- Optional SearXNG runs separately. On Windows, use an existing instance or a Docker installation following the official guide. Bind the host port to 127.0.0.1, enable json under search.formats and set SEARXNG_BASE_URL to the actual loopback URL, for example http://127.0.0.1:8080. Restart StaneAI and generate a shortlist to test the connection. Hosted providers work without Docker. [SearXNG installation](https://docs.searxng.org/admin/installation-docker.html) · [Search API](https://docs.searxng.org/dev/search_api.html)
- Google Play checks use the selected country, default IN. Change the storefront under Naming preferences. The check links to same-title and similar-title matches and excludes flagged names from winner selection. See each record for time, scope and limitations. IP India, MCA, WIPO and social-handle links support manual review.

## Development

The UI is buildless HTML, CSS and JavaScript. Runtime uses the Python standard library for the automatic workflow. Install requirements.txt for the retained SDK adapter and test suite. Optionally install requirements-optional.txt for native RapidFuzz acceleration. The standard-library edit-distance implementation works offline.

```powershell
python -m unittest discover -s tests -v
python -m compileall -q app.py launch.py backend tests
python -m tabnanny app.py launch.py backend tests
node --check dist/app.js
tsc --noEmit --allowJs --checkJs --target es2022 --lib es2022,dom,dom.iterable dist/app.js
```

Run `python tests/run_e2e.py` from the project directory with Node.js and Playwright Core installed. Set `BROWSER_PATH` to the Chromium executable and, for an external installation, `PLAYWRIGHT_CORE` to the module directory. The runner starts a loopback server with temporary databases and simulated upstream responses. Desktop and mobile cases cover quota failover, saving and verifying a name, research, refinement, JSON export, provider outage and recovery.

For installation on another workstation, copy the project without .env or .local, install Python, configure the new account locally, and start the loopback server. Multi-user hosting requires authentication, owner isolation, durable jobs, shared quotas and a production server. [Architecture](ARCHITECTURE.md) · [API](API.md) · [Integration review and notices](THIRD_PARTY_NOTICES.md) · [Implementation status](PLAN.md)
