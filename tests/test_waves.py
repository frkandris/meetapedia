"""The collector ran out of prepared work twice (2026-11-22, 2026-12-23) and
idled for days. Waves queue the next batches; the worker opens them itself."""
import json
from collections import Counter

import pytest
import yaml

from scraper import waves
from scraper.config import CONFIG_DIR, load_config, yaml_locale
from scraper.db import get_open_waves, init_db, record_open_wave, save_search_cache
from scraper.db import mark_search_collection_complete
from scraper.identity import public_slug
from scraper.pipeline import CityConfig, TopicConfig, _queries_for, _tier_allows


@pytest.fixture
def world(tmp_path):
    """One searched city, one topic wave behind a city wave."""
    (tmp_path / "waves").mkdir()
    (tmp_path / "waves" / "small.jsonl").write_text(json.dumps({
        "name": "Smallville", "country": "France", "locale": "fr",
        "search_variants": ["Smallville"], "coords": [1.0, 2.0]}) + "\n")
    (tmp_path / "waves.yaml").write_text(yaml.safe_dump({"waves": [
        {"name": "w-small", "cities": "small.jsonl"}, {"name": "w-chess", "topic": "chess"}]}))
    db = tmp_path / "t.db"
    init_db(db)
    cfg = load_config(db)[2]
    cfg.core_topics = ["choir"]
    cities = [CityConfig(name="Lyon", country="France", locale="fr",
                         search_variants=["Lyon"], topic_tier="core")]
    topics = [TopicConfig("choir", {"fr": ["chorale"], "uk": ["хор"]}),
              TopicConfig("chess", {"fr": ["échecs"]})]
    return tmp_path, db, cfg, cities, topics


def _collect(db, city, topic):
    save_search_cache(db, city, topic, [], [topic])
    mark_search_collection_complete(db, city, topic)


def test_the_next_wave_opens_only_when_nothing_is_left_to_search(world):
    d, db, cfg, cities, topics = world
    assert waves.open_next_wave(db, cities, topics, cfg, d) is None
    assert get_open_waves(db) == {}

    _collect(db, "Lyon", "choir")
    assert waves.open_next_wave(db, cities, topics, cfg, d).name == "w-small"
    cities = waves.apply_waves(cities, topics, waves.open_waves(db, d), [], d)
    assert [c.name for c in cities] == ["Lyon", "Smallville"]
    assert cities[1].coords == (1.0, 2.0)
    # The new city is waiting, so the topic wave stays shut.
    assert waves.open_next_wave(db, cities, topics, cfg, d) is None

    _collect(db, "Smallville", "choir")
    assert waves.open_next_wave(db, cities, topics, cfg, d).name == "w-chess"
    cities = waves.apply_waves(cities[:1], topics, waves.open_waves(db, d), [], d)
    assert all(_tier_allows(c, "chess", cfg.core_topics) for c in cities)

    for c in cities:
        _collect(db, c.name, "chess")
    assert waves.open_next_wave(db, cities, topics, cfg, d) is None  # none prepared


def test_a_topic_wave_skips_deep_countries_and_languages_without_terms(world):
    d, _, cfg, _, topics = world

    def city(name, country, locale):
        return CityConfig(name=name, country=country, locale=locale,
                          search_variants=[name], topic_tier="core")
    out = waves.apply_waves(
        [city("Lyon", "France", "fr"), city("Lviv", "Ukraine", "uk"),
         city("Bő", "Hungary", "fr")],
        topics, [waves.Wave("w-chess", topic="chess")], ["Hungary"], d)
    assert [c.name for c in out if _tier_allows(c, "chess", cfg.core_topics)] == ["Lyon"]
    # Still one paid query per pair.
    assert _queries_for(out[0], cfg) == cfg.core_queries_per_pair


def test_load_config_serves_the_open_waves(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    before = load_config(db)[0]
    wave = next(w for w in waves.load_waves() if w.cities)
    record_open_wave(db, wave.name)
    after = load_config(db)[0]
    assert len(after) == len(before) + len(waves.wave_cities(wave))


def test_the_prepared_waves_are_sound():
    """A wave opens unattended, so what an import's review would catch has to
    be caught here."""
    prepared = waves.load_waves()
    assert len({w.name for w in prepared}) == len(prepared)
    topics = {t["name"]: {yaml_locale(k) for k in t["search_terms"]} for t in yaml.safe_load(
        (CONFIG_DIR / "topics.yaml").read_text(encoding="utf-8"))["topics"]}
    settings = yaml.safe_load((CONFIG_DIR / "settings.yaml").read_text(encoding="utf-8"))
    core = settings["pipeline"]["core_topics"]
    assert all(w.topic in topics and w.topic not in core for w in prepared if not w.cities)

    listed = yaml.safe_load((CONFIG_DIR / "cities.yaml").read_text(encoding="utf-8"))["cities"]
    new = [c for w in prepared for c in waves.wave_cities(w)]
    slugs = Counter(public_slug(n) for n in [c["name"] for c in listed] + [c.name for c in new])
    assert not [s for s, n in slugs.items() if n > 1]
    assert not {c.locale for c in new if any(c.locale not in topics[t] for t in core)}
    # A topic wave skips a language without terms: 27 of them were left out of
    # all 23 topic waves until 2026-12-26, some 68,000 pairs.
    deep = settings["pipeline"]["country_priority"]
    spoken = {yaml_locale(c["locale"]) for c in listed
              if c.get("topic_tier") == "core" and c["country"] not in deep}
    spoken |= {c.locale for c in new}
    assert not {(w.topic, loc) for w in prepared if w.topic
                for loc in spoken - topics[w.topic]}


def test_the_queue_status_counts_open_and_waiting_work(world):
    d, db, cfg, cities, topics = world
    _collect(db, "Lyon", "choir")
    wave = waves.open_next_wave(db, cities, topics, cfg, d)
    cities = waves.apply_waves(cities, topics, waves.open_waves(db, d), [], d)
    q = waves.queue_status(db, cities, topics, cfg, [], d)
    assert q["current"] == wave.name and q["opened_at"]
    assert q["left"] == 1          # Smallville/choir
    assert q["waiting_waves"] == 1
    assert q["waiting"] == 2       # chess in both cities
    assert q["per_day"] == pytest.approx(1 / 7)


@pytest.mark.parametrize("left,waiting,per_day,warned", [
    (4_700, 160_000, 800, False), (900, 0, 800, True), (0, 0, 800, True), (10, 0, 0, False)])
def test_the_report_warns_before_the_queue_runs_dry(left, waiting, per_day, warned):
    from scraper.report import _wave_queue_html
    html = _wave_queue_html({"current": "cities-10000", "opened_at": "2026-12-26T08:21:53",
                             "left": left, "waiting": waiting, "waiting_waves": 25,
                             "per_day": per_day})
    assert "cities-10000" in html and "2026-12-26 óta" in html
    assert ("⚠️" in html) is warned
    assert _wave_queue_html(None) == ""  # the report goes out without it
