#!/usr/bin/env python3
"""One-off: move CLAUDE.md's topic paragraphs into path-scoped .claude/rules/ files.

Run once on 2026-11-18 (commit history keeps the input). Paragraphs move
verbatim; nothing is rewritten. Usage: python tools/claude-md/split_claude_md.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
src = (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()

RULES = {
    "worker": ("The continuous worker: scheduling, time box, country priority, done-pair filter",
               ["scraper/main.py", "scraper/pipeline.py", "scraper/enrich.py", "config/settings.yaml",
                "tests/test_worker_idle.py", "tests/test_saver_schedule.py"],
               [42, 44, 46, 48, 185]),
    "guides": ("Daily data guides: gates, fact packet, prose gate, titles, render-time rules",
               ["scraper/guides.py", "scraper/web/templates/public_guide*.html", "scraper/web/i18n.py",
                "scraper/web/app.py", "tests/test_daily_guides.py", "tests/test_guide_page_ui.py"],
               [50, 52, 54, 56, 58, 60, 62]),
    "llm-fleet": ("LLM fleet: routing, paid ceiling, our own GPU, gateway, extraction failure rules, max_tokens",
                  ["scraper/extract.py", "scraper/providers.py", "scraper/router.py", "scraper/gate.py",
                   "scraper/pipeline.py", "scraper/false_positives.py", "scraper/web/api.py",
                   "config/providers.yaml", "tools/localgpu-governor/**", "scripts/score_candidates.py",
                   "tests/test_router.py", "tests/test_spend_guard.py", "tests/test_extract*.py",
                   "tests/test_localgpu*.py"],
                  [70, 72, 74, 76, 82, 84, (86, 100), 157, 159, 179, 183]),
    "search": ("Search, fetch and the city/country catalogue: tiering, world expansion, districts, cost rules",
               ["scraper/search.py", "scraper/fetch.py", "scraper/db.py", "scraper/pipeline.py",
                "scraper/countries.py", "config/cities.yaml", "config/topics.yaml", "config/countries.yaml",
                "scripts/import_*.py", "scripts/add_core_search_terms.py",
                "scripts/repair_undecoded_pages.py", "tests/test_search*.py", "tests/test_fetch.py",
                "tests/test_undecoded_pages.py"],
               [64, 66, 68, 78, 80, 181]),
    "public-web": ("Public pages: labels, sitemap, page weight, listings, answer engines, people, outclicks",
                   ["scraper/web/**", "tests/test_*page*.py", "tests/test_sitemap*.py",
                    "tests/test_venue_person_pages.py"],
                   [155, 163, 165, 167, 169, 171, 173]),
}

moved: set[int] = set()
out_dir = ROOT / ".claude" / "rules"
out_dir.mkdir(parents=True, exist_ok=True)
for name, (title, paths, items) in RULES.items():
    paras = []
    for item in items:
        lo, hi = item if isinstance(item, tuple) else (item, item)
        paras.append("\n".join(src[lo - 1:hi]))
        moved.update(range(lo, hi + 2))  # the paragraph and its blank line
    head = "---\npaths:\n" + "".join(f'  - "{p}"\n' for p in paths) + "---\n"
    (out_dir / f"{name}.md").write_text(
        f"{head}\n# {title}\n\nMoved verbatim from CLAUDE.md on 2026-11-18; loaded when a matching file is read.\n\n"
        + "\n\n".join(paras) + "\n", encoding="utf-8")

kept = [line for n, line in enumerate(src, 1) if n not in moved]
(ROOT / "CLAUDE.md").write_text("\n".join(kept) + "\n", encoding="utf-8")
print("moved", len(moved), "lines; CLAUDE.md now", len(kept))
