# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Run tests (the whole suite passes — nothing to ignore)
PYTHONPATH=. .venv/bin/pytest

# Run a single test file
PYTHONPATH=. .venv/bin/pytest tests/test_store.py

# Lint
.venv/bin/ruff check scraper/ tests/

# Install dev deps
pip install -e ".[dev]"

# Keep AGENTS.md in sync after editing this file (a test enforces it)
PYTHONPATH=. .venv/bin/python scripts/sync_agents_md.py
```

**No local dev environment.** The app runs on Hetzner, managed by Coolify. Do not attempt to start the server locally for verification — read templates and code directly instead. The app is a FastAPI server (uvicorn) on port 8000 in production. `ADMIN_PASSWORD` env var must be set or the admin UI is inaccessible.

## Architecture

The scraper discovers community groups for each `(city, topic)` pair:

1. **Search** (`search.py`): DataForSEO only (`DataForSEOClient`, live or standard mode). Quota errors (`SearchQuotaError`) permanently skip the provider for the run via `FallbackSearchClient` (kept as a single-provider wrapper so a fallback can be re-added with one line).
2. **Fetch** (`fetch.py`): `httpx` + `trafilatura` to extract clean page text. Blocked domains (Facebook, Instagram, TikTok, LinkedIn, YouTube, Reddit, Twitter/X) return `None` immediately. The dormant Playwright fetcher was removed 2026-09-24: the image never installed `playwright`, so enabling it would have crashed every run.
3. **Extract** (`extract.py`): `FallbackExtractor` is the single failure path (typed errors, circuit breaker, retry). Its `primaries` list comes from `pipeline.build_extractor()` — **the one place a chain is assembled**. With `router.enabled` in `config/providers.yaml` that is the free-tier fleet ordered best-quality-first and vetoed per provider by the persisted quota ledger; otherwise it is the single `DeepSeekExtractor`.
4. **Store** (`store.py` → `db.py`): Upsert to SQLite `communities` table, merging `source_urls` on conflict.

The full run is orchestrated by `pipeline.py:run_pipeline()`. Modes:
- `full`: search → fetch → extract → enrich (default; labelled "Smart" in the UI)
- `ai_only`: re-extract from cached page texts, no web requests
- `search_only`: search + fetch + cache raw text, zero LLM calls (the saver collector)

(The former `revalidate`, `recategorize`, and description-maintenance admin flows were deleted 2026-07-23 — the focus is low-cost world indexing. Historical `revalidate` rows may still appear in `runs`.)

## Rules that hold everywhere

These are the few facts whose violation costs money or data no matter which file you touch. The reasoning behind each is in the matching `.claude/rules/` file.

- **No paid LLM calls.** Three switches guard it — `router.allow_paid: false`, `router.daily_budget_usd: 0.00`, `enabled: false` on DeepSeek and `openrouter_paid` — and the ~$10.80 OpenRouter balance shares the free key and must not be spent (a negative balance 402s the free tier too). Reverse all three only deliberately.
- **A provider failure is never cached.** Search and extraction errors raise and the pair/page is retried; caching an empty result under the current fingerprint is permanent silent data loss. A deterministic content failure is bounded by the quarantine instead.
- **Every retry in a priority queue needs a bound, and every per-pass cap counts only what it exists to limit.** Unbounded, the head of the order starves everything behind it while each pass looks healthy (2026-11 collector and guides post-mortems).
- **One worker runs everything** (`_worker_loop`, no scheduler, a pass ≤ 2 h); do not add a second boot task or cron.
- **The deploy is gated by CI** (`.github/workflows/ci.yml`: ruff, wiki lint, the full test suite). A red run means production did not change.

## Where the detail lives

Topic rules load on their own when you read a matching file; read the file directly when you work on the topic from elsewhere.

| Rules file | Covers |
|---|---|
| `.claude/rules/worker.md` | The continuous worker, time box, country priority, done-pair filter, schedule flags |
| `.claude/rules/guides.md` | Daily data guides: gates, pass cap, fact packet, prose gate, titles, language normalisation, render-time rules |
| `.claude/rules/llm-fleet.md` | Model routing, paid ceiling, our own GPU, gateway, extractor failure rules, quarantine, `max_tokens`, prompt overrides, false positives |
| `.claude/rules/search.md` | Topic tiering, world expansion, adding a country, district search, search cost rules, undecoded bodies |
| `.claude/rules/public-web.md` | Topic labels, sitemap, page weight, listing UX, answer engines, person pages, outclicks |

**Cache**: everything goes through `cache.py` (a thin facade over `db.py`). Each scraped URL gets a row in `cache_pages`. The extraction cache is fingerprint-keyed: SHA-256[:12] of `SYSTEM_PROMPT + model_name`. Changing either invalidates all cached extractions automatically.

**Web app** (`web/app.py`): single FastAPI app serving two domains from one container. Public router (`_fastapi`) and admin router (`admin`, gated by `_BasicAuth` ASGI middleware). `_detect_site(request)` reads the `Host` header and returns `"meetapedia"` or `"kozossegek"`. `lang_context(request)` injects site-aware variables (`site`, `site_name`, `site_url`, `lang`, `locale`, `map_url`, `about_url`, `explore_url`, `submit_url`, `map_center`) into every public template. `_site_cities(request)` filters cities by domain (HU-only vs. all). Shared runtime state lives in `web/state.py:app_state` singleton.

`app_state.cities` and `app_state.topics` are **dataclass objects** — always use `city.name`, `city.country` (NOT `city["name"]`). Dict-style access causes a 500 on any route that touches them.

`app_state.current_city` / `current_topic` are set by the `on_pair_start` callback during pipeline runs (cleared in `finally`). Consumed by `/admin/api/coverage/current` for the live jump-to-active feature.

## Key Files

| File | Purpose |
|---|---|
| `scraper/main.py` | Entry point: scheduler + uvicorn |
| `scraper/pipeline.py` | Run orchestration |
| `scraper/extract.py` | LLM prompts, schemas, extractors |
| `scraper/db.py` | All SQLite access; `init_db()` is safe to call repeatedly |
| `scraper/models.py` | `CommunityRecord` pydantic model with auto-cleanup validator |
| `scraper/web/app.py` | All HTTP routes (~3700 lines) |
| `scraper/duplicates.py` | Duplicate detection; admin UI at `/admin/duplicates` |
| `scraper/wrong_city.py` | Wrong-city detection (text mentions another known city); admin UI at `/admin/wrong-city`; both under the "Data quality" nav group |
| `scraper/false_positives.py` | CRUD + prompt injection for false positive rules |
| `scraper/providers.py` | Free-tier LLM provider catalogue loader + generic OpenAI-compatible extractor |
| `scraper/router.py` | Quota-aware model router: `QuotaLedger` (persisted per-day budget) + `ModelRouter` (pre-generation selection) |
| `scraper/web/api.py` | Public OpenAI-compatible gateway at `/v1/*` (Bearer auth via `ROUTER_API_KEY`) |
| `scraper/web/static/js/listing.js` | Shared public-site widgets: accent-insensitive autocomplete + A-Z/free-text list filter |
| `scraper/web/schema.py` | JSON-LD schema generation for public pages |
| `scraper/web/i18n.py` | Translations; `lang_context(request)` injects `t`, `lang`, `topic_labels` etc. into every public template |
| `config/cities.yaml` | City list: `name`, `country`, `locale`, `search_variants` |
| `config/topics.yaml` | Topic list: `name`, per-locale `search_terms` |
| `config/settings.yaml` | Model/API/cache/schedule config; `pipeline.country_priority` orders the saver windows |
| `config/waves.yaml` | Prepared expansion waves (new cities, extra topics); the worker opens the next one when nothing is left to search (`scraper/waves.py`) |
| `config/countries.yaml` | Generated by `scripts/import_world.py`: searchable countries by population, DataForSEO location, search language (read by `scraper/countries.py`) |
| `config/providers.yaml` | Free-tier provider catalogue: models, quality scores, rate limits, router policy |
| `scraper/web/templates/_listing_filter.html` | `filter_bar()` macro — import it and call it above any listing; listing.js auto-wires it |
| `scraper/web/templates/coverage.html` | City×topic matrix; JS class toggle (`.active-row`, `.active-topic`) drives live cell states — use CSS `<style>` block, not Tailwind, for JS-dynamic styles |
| `docs/wiki/` | LLM wiki (Karpathy + OKF + llm-wiki-seed): hacks, post-mortems, decisions, integrations, runbooks |

## LLM Wiki

`docs/wiki/` is the persistent knowledge base. Before non-trivial work, skim
`docs/wiki/index.md` for relevant pages (plus `glossary.md`/`faq.md`). The maintenance
rules — when to capture what, page format, same-commit discipline — live in
`docs/wiki/CLAUDE.md` and `docs/wiki/SCHEMA.md`. Wiki updates land in the **same
commit** as the code change that triggered them; validate with
`PYTHONPATH=. .venv/bin/python scripts/lint_wiki.py` before committing.

## Important Patterns

**i18n**: all public templates receive `t('key')` via `lang_context(request)`. Translation keys live in `i18n.py` in two dicts (English base, then per-language overrides merged on top). New keys need both English (required) and Hungarian (primary market). Missing keys fall back to English silently.

**Database init**: `db.py:init_db()` uses `CREATE TABLE IF NOT EXISTS` + `ALTER TABLE ... ADD COLUMN` guards everywhere. It is safe to call on every request. Call it at the start of any route that touches a table that might not exist on older production DBs.

**Jinja2 macros**: macros must be defined **before** they are called in templates. Jinja2 does not hoist macro definitions. Defining a macro after its call site causes `UndefinedError` at render time — silently if the calling branch is never reached (e.g., inside `{% if records %}`).

**Community identity**: `community_id` = SHA-256[:12] of `name.lower()|city.lower()`. Stable across re-runs. `record_key` = `norm(name)|norm(city)|norm(topic)` (unique DB key).

**Stop/cancel pattern**: long-running routes (pipeline runs) must use `asyncio.create_task()` and store the task in `app_state._run_task`. `BackgroundTasks` (FastAPI) cannot be cancelled. `asyncio.CancelledError` is a `BaseException` in Python 3.8+, so `except Exception` will NOT catch it — always use `finally` for cleanup.

**CSS build**: `scraper/web/static/css/app.css` is gitignored. Docker builds it from `input.css` via `pytailwindcss` at image build time. For local dev, maintain `app.css` manually. Committing `input.css` changes is sufficient for production.

**Two-domain nav active-state**: nav links in `public_base.html` use `or` prefix checks for both HU and EN paths (e.g. `_p.startswith('/terkep') or _p.startswith('/map')`). Add both prefixes when introducing a new route that exists on both domains.

## Adding Things

**New city**: add to `config/cities.yaml` (name, country, locale, search_variants). Also add coordinates to `CITY_COORDS` dict in `app.py` for the map page.

**New topic**: add to `config/topics.yaml` (name, per-locale search_terms). Add to `TOPIC_ICONS` and `TOPIC_LABELS` dicts in `app.py`. Add label to `get_topic_labels()` in `i18n.py` for each supported language.

**New i18n key**: add to the English dict first, then add Hungarian translation. Other languages fall back to English automatically.

**New DB column**: add `ALTER TABLE ... ADD COLUMN IF NOT EXISTS ...` guard inside `init_db()` in `db.py`. The guard makes it safe to deploy without manual migration.

## Deployment

Runs on Coolify (Hetzner) via Docker. Persist only `/app/data` (SQLite). **`/app/config` is not persisted** — it ships in the image, so `settings.yaml`, `providers.yaml`, `cities.yaml` and `topics.yaml` come from git and an edit made on the server is lost at the next deploy (established 2026-08-18: a repository change reached production, and the admin UI's settings edit did not survive). Every editor at `/admin/config` (settings, cities, topics) is read-only for that reason; the city and topic editors kept silently losing edits until 2026-09-24. Do not mount a volume over the entire `/app/` tree. Required env vars: `ADMIN_PASSWORD`. Optional API keys: `DEEPSEEK_API_KEY`, `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD`. Email notifications (`/subscribe`, `/report-not-community`, `/suggest-edit`, `/claim-community`): `RESEND_API_KEY`, `FEEDBACK_EMAIL` (recipient), `RESEND_FROM` (sender, e.g. `noreply@kozossegek.com`). All optional — missing = silent no-op.
