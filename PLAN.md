# Implementation status

The supplied GitHub integration addendum governs repository choices. The naming app has its own repository and uses the original StaneAI logo.

| Milestone | Implementation and verification |
| --- | --- |
| Unify the workflow | The create, refine and recheck HTTP routes use server-owned policy. A tagline initiates one automatic workflow. Existing saved briefs remain readable. |
| Research and generation | The router uses eligible model keys for new candidates and can use remaining quota to enrich the brand profile. Top finalists receive bounded exact, regional, spelling and conflict checks. |
| Free-only execution | Unknown account pricing is denied by default. Eligibility, fixed model allowlists, per-provider atomic daily request quotas, token caps and retry-after handling apply on the server. SerpApi has a separate free-plan check. |
| Repository integration | Optional loopback SearXNG adapter and optional RapidFuzz 3.14.3 acceleration. Independent Python similarity, roman-script phonetics and word blending remain available offline. Decisions and audit limitations are in THIRD_PARTY_NOTICES.md. |
| Interface | New responsive brief form, editable market/style, contextual sample identities, dark/light themes, clearer evidence and conflict reporting. Retained saved names, history, comparison, JSON export and feedback. |
| Verification | Tests cover routing failures, free-only policy, model allowlists, daily caps, 429 cooldown, malformed data, cancellation, Unicode, deterministic generation, partial research, HTTP and browser workflows. |

Live evidence depends on provider connectivity. Manual trademark and company-registry checks remain visible. Specialized phonetic and linguistic review for Hindi and Sanskrit and production multi-user hosting remain open.
