---
paths:
  - "scraper/search.py"
  - "scraper/fetch.py"
  - "scraper/db.py"
  - "scraper/pipeline.py"
  - "scraper/countries.py"
  - "config/cities.yaml"
  - "config/topics.yaml"
  - "config/countries.yaml"
  - "scripts/import_*.py"
  - "scripts/add_core_search_terms.py"
  - "scripts/repair_undecoded_pages.py"
  - "tests/test_search*.py"
  - "tests/test_fetch.py"
  - "tests/test_undecoded_pages.py"
---

# Search, fetch and the city/country catalogue: tiering, world expansion, districts, cost rules

Moved verbatim from CLAUDE.md on 2026-11-18; loaded when a matching file is read.

**Topic tiering**: cities with `topic_tier: core` in `cities.yaml` (260 small Swedish kommuner, ~1,976 German Städte under 100k, and 968 Hungarian settlements under 10k added 2026-08-16) only run `pipeline.core_topics` from `settings.yaml`; tiered-out pairs are fully frozen (no search, no re-extraction). `_tier_allows()` in `pipeline.py` is the single gate, also used by `/admin/api/search/jobs`.

**The world expansion (2026-10-23) imports every searchable country in waves by city size** — `scripts/import_world.py --min-pop 100000 --apply --write-coords` added 3,169 cities ≥100k in 146 countries, all `topic_tier: core`; the next waves are the same command at 15,000 and 1,000. It regenerates `config/countries.yaml` (ISO code, Wikidata population, DataForSEO `location_code`, `search_language`), which places every search by the **city's country** (`DataForSEOClient.search(country=…)`) — the old language table sent every Spanish-speaking city's search to Spain. Countries DataForSEO cannot place (Russia, Iran, Taiwan, Hong Kong, Cuba, Syria, Sudan) are not imported. Core search terms for every language a core city uses come from `scripts/add_core_search_terms.py`. A bare YAML `locale: no` is the boolean False; read locales through `config.yaml_locale()`. See `docs/wiki/pages/decisions/world-expansion.md`.

**Waves are queued ahead (2026-12-26).** `config/waves.yaml` lists the next batches in order: city files built by `scripts/build_waves.py`, then one extra topic at a time for core-tier cities outside `pipeline.country_priority`. When no pair is left to search the worker opens the next one (`waves.open_next_wave`, table `open_waves`) and `load_config` applies it. Never rename an open wave. A city added by hand to `cities.yaml` must not share a slug with a prepared one; `tests/test_waves.py` checks, and also that every wave topic has terms in every core-tier language (add them in `scripts/wave_search_terms.yaml`, then `scripts/add_core_search_terms.py --apply`). The daily report states what is left (`waves.queue_status`). See `docs/wiki/pages/decisions/expansion-waves-queue.md`.

**Adding a country**: use `scripts/import_cities.py <country> --min-pop N --apply --write-coords`. It is additive (never rewrites existing entries), resolves accent-fold slug collisions with a `(Region)` suffix, and tiers small settlements. A new locale needs three things or it degrades silently: `search_terms` in `topics.yaml`, an entry in `LOCALE_TO_DATAFORSEO_LOCATION` (`search.py`), and i18n labels.

**Search depth (2026-10-23)**: a city with `search_districts` in cities.yaml gets one extra query per district per pair and two extra fetch slots per district (≤60, `pipeline._pages_for`); pairs searched before are deepened in place and judged by `get_fully_processed_pairs(max_pages_by_city=…)`. Domains that never yielded a community (`db.get_low_yield_domains`, ≥15 pages) and `fetch.low_yield_patterns` join the blocked list for each search run. See `docs/wiki/pages/decisions/district-search.md`.

**Search cost rules**: DataForSEO has a daily ceiling, `search.daily_budget_usd` (1.0 since 2026-10-23; absent = none, 0 = no paid searches), and `search.core_queries_per_pair: 1` caps a `topic_tier: core` city at one paid query per pair: `search.SearchBudget` adds each response's reported `cost` to the `dataforseo_microusd` daily counter and raises `SearchQuotaError` before posting once the day's spend reaches it — the run's search stops, nothing is cached, extraction carries on, 00:00 UTC resets it. Every *successful* search is saved to `search_cache` — even empty results and Full Refresh runs (an unsaved empty search is re-paid every run). Provider failures raise (`SearchQuotaError` / `ExtractorUnavailableError`) and are NOT cached: the pair/page is skipped with a `search_failed`/`extract_failed` pair-log counter and retried next run. Never convert these errors to empty results — caching an empty extraction under the current fingerprint is permanent silent data loss. `FallbackSearchClient.search_all(stop_after=…, usable=…)` stops issuing paid queries once `search_max_pages` *fetchable* URLs are collected — a blocked social URL never counts. Production uses `dataforseo_mode: standard` with `standard_priority: 1` (normal queue, ~$0.6/1K) together with `pipeline.search_concurrency`; the poll window follows the priority (25 min on normal). DataForSEO charges at task_post, so a task still queued at the deadline is kept in `search._PENDING_TASKS` and resumed by the next attempt instead of being posted again, and 40102 ("No Search Results") is a cacheable empty answer, not a wait. **A searched pair whose every URL fails to fetch is retried at most `pipeline.collect_max_pair_attempts` (3) passes** (`search_cache.collect_attempts`, `db.note_failed_collection`), then counts as collected — and, with no page, as done. Unbounded, 1,022 such pairs filled every collector turn from 2026-11-06 and nothing new was searched for a week (`docs/wiki/pages/post-mortems/2026-11-collector-stuck-on-dead-pairs.md`).

**Undecoded bodies are refused at fetch time.** The fetcher must never offer an encoding httpx cannot decode: `Accept-Encoding: br` without the `brotli` package cached ~28% of pages as binary noise (found 2026-09-24), which html2text accepted and the extractor read. `fetch.looks_undecoded()` rejects a body by its U+FFFD share; `scripts/repair_undecoded_pages.py` (dry run by default) forgets the affected pages and reopens their search pairs so `search_only` re-downloads them without a new search.
