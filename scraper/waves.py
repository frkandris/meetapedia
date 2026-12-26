"""Expansion waves prepared ahead, opened one at a time when the last runs dry.

The collector searches a finite catalogue, and twice it finished one and idled
until somebody noticed: 2026-11-22 (eleven days) and 2026-12-23. The next batch
was an import, a commit and a deploy away each time. So the batches are
prepared in advance in `config/waves.yaml`, in the order to open them, and the
worker opens the next one itself when nothing is left to search.

Two kinds of wave:

* **cities** — new cities (`config/waves/<file>.jsonl`, one JSON object per
  line, written by `scripts/build_waves.py`), searched for the core topics;
* **topic** — one more topic for the `topic_tier: core` cities outside
  `pipeline.country_priority`, and only where `topics.yaml` has terms in the
  city's language: without them the search would run in English and be paid for
  all the same.

Which waves are open lives in the database (`open_waves`), because `config/`
ships in the image. `load_config` applies the open ones, so a restart, the
website and the worker all see the same catalogue.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from .db import (count_collected_since, get_collected_pairs, get_open_waves,
                 record_open_wave)
from .pipeline import CityConfig, PipelineConfig, TopicConfig, _tier_allows

# Not imported from `.config`, which imports this module.
CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"


@dataclass(frozen=True)
class Wave:
    name: str
    cities: str = ""
    topic: str = ""


def load_waves(config_dir: Path = CONFIG_DIR) -> list[Wave]:
    """Every prepared wave, in opening order."""
    path = config_dir / "waves.yaml"
    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [Wave(name=str(w["name"]), cities=str(w.get("cities") or ""),
                 topic=str(w.get("topic") or "")) for w in raw.get("waves") or []]


def wave_cities(wave: Wave, config_dir: Path = CONFIG_DIR) -> list[CityConfig]:
    if not wave.cities:
        return []
    lines = (config_dir / "waves" / wave.cities).read_text(encoding="utf-8").splitlines()
    out = []
    for c in map(json.loads, filter(None, lines)):
        coords = c.get("coords")
        out.append(CityConfig(
            name=c["name"], country=c["country"], locale=c["locale"],
            search_variants=c["search_variants"], topic_tier="core",
            coords=tuple(coords) if coords else None))
    return out


def apply_waves(cities: list[CityConfig], topics: list[TopicConfig], waves: list[Wave],
                deep_countries: list[str], config_dir: Path = CONFIG_DIR) -> list[CityConfig]:
    """The catalogue with `waves` open. City waves first, whatever the order:
    a topic wave covers the cities an earlier wave added."""
    out = list(cities)
    taken = {c.name for c in out}
    for wave in waves:
        for city in wave_cities(wave, config_dir):
            # Added to cities.yaml by hand since the wave was built.
            if city.name not in taken:
                taken.add(city.name)
                out.append(city)
    terms = {t.name: t.search_terms for t in topics}
    opened = [w.topic for w in waves if w.topic in terms]
    if opened:
        deep = set(deep_countries)
        for city in out:
            if city.topic_tier == "core" and city.country not in deep:
                city.extra_topics = frozenset(
                    t for t in opened if city.locale in terms[t])
    return out


def open_waves(db_path: Path, config_dir: Path = CONFIG_DIR) -> list[Wave]:
    names = get_open_waves(db_path)
    return [w for w in load_waves(config_dir) if w.name in names]


def uncollected_pairs(cities: list[CityConfig], topics: list[TopicConfig],
                      config: PipelineConfig) -> int:
    """How many pairs of this catalogue the collector still has to search."""
    done = get_collected_pairs(config.db_path, config.search_max_pages)
    return sum(1 for c in cities for t in topics
               if _tier_allows(c, t.name, config.core_topics) and (c.name, t.name) not in done)


def open_next_wave(db_path: Path, cities: list[CityConfig], topics: list[TopicConfig],
                   config: PipelineConfig, config_dir: Path = CONFIG_DIR) -> Wave | None:
    """Open the next prepared wave if the current catalogue is fully collected.

    Asks the database what is left, not the run that just ended: a run that
    fetched nothing may have hit the daily budget or been preempted before its
    first pair (2026-12-03, 19,212 pairs waiting), and opening on that would
    empty the queue in an afternoon.
    """
    if uncollected_pairs(cities, topics, config):
        return None
    names = get_open_waves(db_path)
    wave = next((w for w in load_waves(config_dir) if w.name not in names), None)
    if wave is not None:
        record_open_wave(db_path, wave.name)
    return wave


def queue_status(db_path: Path, cities: list[CityConfig], topics: list[TopicConfig],
                 config: PipelineConfig, deep_countries: list[str],
                 config_dir: Path = CONFIG_DIR) -> dict:
    """What the daily report says about the queue.

    `left` counts the pairs still to search in the open catalogue, `waiting`
    those of the waves not open yet; `per_day` is the last seven days' average.

    Pass a freshly loaded catalogue, never the running one: `apply_waves`
    writes to the city objects, and the collector's must not learn the topics
    of a wave that is not open.
    """
    opened = get_open_waves(db_path)
    waves = load_waves(config_dir)
    left = uncollected_pairs(cities, topics, config)
    everything = apply_waves(cities, topics, waves, deep_countries, config_dir)
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    current = next(reversed(opened), "")
    return {
        "current": current,
        "opened_at": opened.get(current, ""),
        "left": left,
        "waiting_waves": sum(1 for w in waves if w.name not in opened),
        "waiting": uncollected_pairs(everything, topics, config) - left,
        "per_day": count_collected_since(db_path, week_ago) / 7,
    }
