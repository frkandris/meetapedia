---
paths:
  - "scraper/web/**"
  - "tests/test_*page*.py"
  - "tests/test_sitemap*.py"
  - "tests/test_venue_person_pages.py"
---

# Public pages: labels, sitemap, page weight, listings, answer engines, people, outclicks

Moved verbatim from CLAUDE.md on 2026-11-18; loaded when a matching file is read.

**Topic labels in templates**: `topic_labels` dict comes from `lang_context` (i18n-aware). `TOPIC_LABELS` in `app.py` is the English fallback. Both are compatible; `lang_context` overrides the explicit kwarg if passed last via `**lang_context(request)`. **That override only protects the key named `topic_labels`.** Any other context key built from `TOPIC_LABELS` — `all_topic_names` on the community page, `topic_label` on the person page — ships English to every language, and the two fallback dictionaries are not even the same: `app.py`'s leaves `hagyomanyorzes`, `baby` and `kisallat` in Hungarian, so the bug showed as a *mixed* list rather than an English one (reported 2026-09-20). Resolve `lang_context(request)` into a local once and build every label from `_lang["topic_labels"]`.

**Venue and person pages are not in the sitemap (since 2026-10-23)** — on a domain with nothing indexed they were 42% of kozossegek's sitemap; they stay live and linked. See `docs/wiki/pages/seo/search-console-2026-10-23.md`. **The sitemap is split above `_SITEMAP_MAX_URLS` (45,000).** The protocol rejects a file over 50,000 URLs whole; meetapedia.com served 64,666 in one `<urlset>` after venue and person pages were added. Above the limit `/sitemap.xml` is a `<sitemapindex>` of `/sitemap-N.xml` parts built from the same cached entry list.

**Public page handlers are plain `def`, not `async def`.** FastAPI runs a `def` handler on a thread; an `async def` one that queries and renders without awaiting holds the event loop the worker and every visitor share (2026-12-27: 2-10 s stalls, both sites timing out). A test enforces it, and `event_loop_blocked` in the log names any new offender.

**Never server-render a list proportional to the database — public templates included.** The Tailwind CDN JIT scans the full initial DOM before the page becomes visible, which is why this was first written for admin pages; the `logs.html` → `/admin/api/logs/history` pattern is the reference. Scoping it to admin cost more than the JIT ever did: a hidden city dropdown was 76% of every one of 42,091 community pages and `/helyszinek` shipped 15.5 MB in 34 s on the event loop (2026-08-21, see `docs/wiki/pages/post-mortems/`). On public pages the cost is crawl budget and availability, not one operator's patience. Load lists from a JSON endpoint (`/api/cities.json`) or link into a per-city page; `tests/test_community_page_weight.py` and `tests/test_public_page_weight.py` hold the line.

**Public listing UX**: every listing page (cities, venues, people, explore) sorts alphabetically server-side and imports `_listing_filter.html` for the shared A-Z bar + free-text filter. `/static/js/listing.js` auto-attaches to each `[data-mp-filter]` block, so listing pages carry no JS of their own; items opt in with `data-name="Real Name"` (the raw name — `MpText.norm()` folds accents and the A-Z bar needs the original first letter). Two traps: `hidden` alone loses to any Tailwind `display` utility, so `public_base.html` declares `[hidden] { display: none !important; }`; and `listing.js` is `defer`red, so page scripts using `MpAutocomplete` must run inside `DOMContentLoaded`. Never use `<datalist>` for suggestions — iOS Safari ignores it entirely.

**Answer engines read a Markdown twin, `llms.txt` and robots content signals** (2026-10-03, `docs/wiki/pages/seo/answer-engines.md`). `_markdown_for_agents` converts any public HTML page to Markdown for `Accept: text/markdown` — one middleware, so a new route is covered without a template; the test walks every sitemap URL. `/llms.txt` takes its sentences from the About page's i18n strings and counts its numbers; it never instructs a model. IndexNow runs once per UTC day only when `INDEXNOW_KEY` is set.

**A person page is published only with a real name and a group listed in that town.** Read people through `db.get_publishable_persons` (people index, person page), never `get_all_persons`: on 2026-10-03 a quarter of person rows led a group not listed in their town, and "Jane Smith" — the extraction prompt's `leader` example — was a person in 39 towns. Filter placeholders with `models.is_placeholder_name`; do not reword the prompt's example, which would re-extract the corpus.

**Outclick tracking never redirects.** Community-detail external CTAs retain their literal `http(s)` `href` and carry `data-outclick`; `/static/js/outclick.js` sends a best-effort `POST /api/outclick` beacon without preventing navigation. The endpoint records only URLs already stored on that visible community and stores no visitor identifier. Never restore the old `/out?url=…` redirect: Google crawled thousands of internal redirect URLs and stopped seeing the direct destination links.
