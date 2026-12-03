"""Deeper search where the city is large, and no fetch slots for dead domains.

Every city got 36 topics × five fetched pages: London 62 communities, Lagos 31
(2026-10-23). London's top fetched domains were visitlondon.com, Wikipedia and
timeout.com — none ever yielded a community.
"""
import json
from pathlib import Path

from scraper.db import (get_fully_processed_pairs, get_low_yield_domains,
                        get_search_cache_queries, init_db, save_search_cache)
from scraper.fetch import _is_blocked
from scraper.pipeline import CityConfig, PipelineConfig, _pages_for, district_queries


def _cfg(db: Path) -> PipelineConfig:
    from scraper.config import load_config
    return load_config(db)[2]


def test_tourism_portals_match_by_pattern_not_by_name():
    pats = ["re:^(www\\.)?visit[a-z-]*\\.", "timeout.com"]
    assert _is_blocked("https://www.visitlondon.com/things", pats)
    assert _is_blocked("https://visitberlin.de/x", pats)
    assert _is_blocked("https://www.timeout.com/london", pats)
    assert not _is_blocked("https://revisited.org/", pats)
    assert not _is_blocked("https://choir.example/", pats)


def test_low_yield_domains_are_measured_from_the_cache(tmp_path):
    import sqlite3
    db = tmp_path / "t.db"
    init_db(db)
    with sqlite3.connect(db) as c:
        for i in range(16):
            c.execute("INSERT INTO cache_pages(url_hash,url,city,topic,domain,extract_fingerprint,"
                      "records_count,data) VALUES(?,?,?,?,?,?,?,'{}')",
                      (f"d{i}", f"https://dead.example/{i}", "X", "choir", "dead.example", "fp", 0))
            c.execute("INSERT INTO cache_pages(url_hash,url,city,topic,domain,extract_fingerprint,"
                      "records_count,data) VALUES(?,?,?,?,?,?,?,'{}')",
                      (f"l{i}", f"https://live.example/{i}", "X", "choir", "live.example", "fp",
                       1 if i == 0 else 0))
    assert get_low_yield_domains(db, 15) == {"dead.example"}


def test_districts_add_one_query_each_and_more_fetch_slots(tmp_path):
    london = CityConfig(name="London", locale="en", search_variants=["London"],
                        search_districts=["Hackney", "Camden"])
    plain = CityConfig(name="Bath", locale="en", search_variants=["Bath"])
    cfg = _cfg(tmp_path / "t.db")
    assert district_queries(london, ["choir", "chorus"]) == [
        "choir Hackney London", "choir Camden London"]
    assert district_queries(plain, ["choir"]) == []
    assert _pages_for(plain, cfg) == cfg.search_max_pages
    assert _pages_for(london, cfg) == cfg.search_max_pages + 4


def test_a_deep_pair_is_not_done_on_its_first_five_pages(tmp_path):
    """Judged on five URLs a deepened pair read as done while the rest of its
    fetched pages waited unextracted."""
    import hashlib
    import sqlite3
    db = tmp_path / "t.db"
    init_db(db)
    urls = [f"https://c{i}.example/" for i in range(8)]
    save_search_cache(db, "London", "choir", urls, ["choir London", "choir Hackney London"])
    with sqlite3.connect(db) as c:
        for i, u in enumerate(urls):
            h = hashlib.sha256(u.encode()).hexdigest()[:16]
            c.execute("INSERT INTO cache_pages(url_hash,url,city,topic,scraped_at,"
                      "extract_fingerprint,records_count,data) VALUES(?,?,?,?,?,?,?,?)",
                      (h, u, "London", "choir", "2026-10-23", "fp" if i < 5 else None,
                       1 if i < 5 else None, json.dumps({"records": []})))
    assert ("London", "choir") in get_fully_processed_pairs(db, "fp", max_pages=5)
    assert ("London", "choir") not in get_fully_processed_pairs(
        db, "fp", max_pages=5, max_pages_by_city={"London": 8})
    assert "choir Hackney London" in get_search_cache_queries(db, "London", "choir")


def test_the_pilot_cities_ship_with_districts():
    from scraper.config import load_config
    cities = {c.name: c for c in load_config(Path("/nonexistent.db"))[0]}
    for name in ("London", "New York", "Lagos", "Beijing"):
        assert cities[name].search_districts


def test_a_failed_district_query_is_retried_and_paid_results_are_kept(tmp_path):
    import asyncio
    from types import SimpleNamespace

    from scraper.pipeline import _deepen_with_districts
    from scraper.search import SearchUnavailableError

    db = tmp_path / "t.db"
    init_db(db)
    save_search_cache(db, "London", "choir", ["https://old.example/"], ["choir London"])
    city = CityConfig(name="London", locale="en", search_variants=["London"],
                      search_districts=["Hackney", "Camden"])

    class _Search:
        async def search(self, q, **kw):
            if "Camden" in q:
                raise SearchUnavailableError("task timed out")
            return [SimpleNamespace(url="https://www.facebook.com/hackneychoir"),
                    SimpleNamespace(url="https://hackney-choir.example/")]

    cfg = SimpleNamespace(db_path=db, search_concurrency=4, search_results_per_query=10,
                          fetch_blocked_domains=["facebook.com"])
    urls = asyncio.run(_deepen_with_districts(_Search(), cfg, city, "choir",
                                              ["choir"], ["https://old.example/"]))
    # Blocked URLs are not stored: the done-pair filter caps the stored list,
    # and a never-fetched URL would push fetched pages past the cap (Codex P1).
    assert urls == ["https://old.example/", "https://hackney-choir.example/"]
    ran = get_search_cache_queries(db, "London", "choir")
    assert "choir Hackney London" in ran and "choir Camden London" not in ran


def test_zero_disables_the_measured_low_yield_list(tmp_path):
    """`low_yield_min_pages: 0` once meant COUNT(*) >= 0: block every
    zero-yield domain (Codex P2)."""
    db = tmp_path / "t.db"
    init_db(db)
    assert get_low_yield_domains(db, 0) == set()


def test_indexed_attack_probes_are_never_fetched():
    """Someone else's SQL-injection scan, indexed by a search engine, must not
    be replayed from our address."""
    from scraper.fetch import looks_like_probe
    assert looks_like_probe("https://x.example/stores.php?district=999999.9%20union%20all%20select%201,2,3")
    assert looks_like_probe("https://x.example/?city=%27%20and%201=1")
    assert _is_blocked("https://x.example/?q=1+AND+SLEEP(5)", [])
    assert not looks_like_probe("https://choir.example/select-your-voice-part")
    assert not looks_like_probe("https://club.example/events?from=2026-10-01")


def test_the_district_check_takes_one_thread_hop_for_every_pair(tmp_path, monkeypatch):
    """One `_off_loop` per done pair cost 16 minutes under a busy event loop
    (2026-12-03): the collector was preempted before its first pair."""
    import asyncio
    from types import SimpleNamespace

    from scraper import pipeline

    db = tmp_path / "t.db"
    init_db(db)
    london = CityConfig(name="London", locale="en", search_variants=["London"],
                        search_districts=["Hackney"])
    bath = CityConfig(name="Bath", locale="en", search_variants=["Bath"])
    topics = [SimpleNamespace(name=n, search_terms={"en": [n]}) for n in ("choir", "chess", "yoga")]
    save_search_cache(db, "London", "choir", [], ["choir London", "choir Hackney London"])
    save_search_cache(db, "London", "chess", [], ["chess London"])

    hops = []
    real = pipeline._off_loop

    async def _counting(fn, *a, **kw):
        hops.append(fn)
        return await real(fn, *a, **kw)

    monkeypatch.setattr(pipeline, "_off_loop", _counting)
    done = {("London", "choir"), ("London", "chess"), ("London", "yoga"), ("Bath", "choir")}
    out = asyncio.run(pipeline._pairs_needing_districts(
        SimpleNamespace(db_path=db), [london, bath], topics, done))
    assert out == {("London", "chess"), ("London", "yoga")}
    assert len(hops) == 1
