# Repository integration review

The application uses its existing Python backend and browser UI. The shortlist below was evaluated separately from the runtime. No source files from the reviewed naming projects were copied into the product. An optional service adapter does not install or redistribute that service.

| Repository | Decision and scope |
| --- | --- |
| [SearXNG](https://github.com/searxng/searxng) | Integrated the documented GET /search JSON protocol as an optional loopback-only service. The hosting project is AGPL-3.0-or-later. The API documentation reviewed identified revision a7163d091. No server distribution is bundled. [Protocol](https://docs.searxng.org/dev/search_api.html) |
| [RapidFuzz](https://pypi.org/project/RapidFuzz/3.14.3/) | Optional published package pinned at 3.14.3, MIT. The adapter uses normalized Levenshtein similarity. The wheel was unavailable in this environment, so the tested runtime uses the equivalent Python implementation. Preserve the package's upstream MIT notice if redistributing its binaries. |
| [Natural](https://github.com/NaturalNode/natural) | Evaluated as a Node NLP alternative. The Python verification path owns tokenization, spelling and phonetic matching, so the project adds no Node backend or duplicate service. |
| [Brand](https://github.com/thorwhalen/brand) | StaneAI adapts the consonant–vowel pattern idea from this Apache-2.0 project. Its own implementation extracts letter pairs from the current brief’s vocabulary and combines them with a root or another pair. Each resulting candidate carries the method and source into the shortlist. The code runs locally without an upstream package. [Reviewed generator](https://github.com/thorwhalen/brand/blob/master/brand/_generators.py) |
| [NameForge](https://github.com/vruntime-labs/nameforge) | Reviewed the MIT project's v0.2.0-alpha.1 description, its static distribution and the distinction between current and planned features. Individual JS source files could not be retrieved here for a complete audit. No NameForge code was adopted. Blending and registry links are independently implemented. |
| [LiteLLM](https://github.com/BerriAI/litellm) | Existing direct model adapters already support server-side validation and model policy. No proxy or package added. |
| [Crawl4AI](https://github.com/unclecode/crawl4ai) and [Firecrawl](https://github.com/firecrawl/firecrawl) | Additional crawler services would duplicate extraction and add external fetch surfaces. Retained one restricted Jina integration. No crawler installed or code imported. |
| [english-words](https://github.com/dwyl/english-words) | No dataset imported. Existing seed vocabulary and requested word APIs avoid an unfiltered corpus and unreviewed data terms. |

The previously installed OpenAI SDK 2.32.0 (Apache-2.0) and Pydantic 2.13.4 (MIT) are pinned for the retained adapter and its tests. The active Python 3.13.1 standard-library path supplies local generation, storage and HTTP. All original project branding remains its owner's material.
