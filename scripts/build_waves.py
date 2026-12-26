#!/usr/bin/env python3
"""Prepare the expansion waves the worker opens by itself.

Writes one `config/waves/cities-<N>.jsonl` per population cut, holding the
cities of at least N people that neither `cities.yaml` nor a larger cut has.
`config/waves.yaml` lists the waves in opening order and is edited by hand;
a file it does not name is never opened. See `scraper/waves.py`.

    python scripts/build_waves.py --cuts 10000,5000,1000 \\
        --cache /tmp/wikidata --locations locations.json

`--cache` keeps each country's Wikidata answer, so a run cut short resumes and
other cuts cost no new query. `--locations` is as in `import_world.py`. Do not
rebuild a file whose wave is already open: its cities have been searched.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from scripts import import_world as world  # noqa: E402
from scripts.import_cities import CITIES_YAML, existing_names  # noqa: E402

WAVES_DIR = ROOT / "config" / "waves"


def fetch(country: dict, min_pop: int, cache: Path) -> dict[str, dict]:
    path = cache / f"{country['iso2']}.json"
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved["min_pop"] <= min_pop:
            return saved["cities"]
    cities = world.fetch_cities(country, min_pop)
    path.write_text(json.dumps({"min_pop": min_pop, "cities": cities}), encoding="utf-8")
    return cities


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cuts", required=True, help="population cuts, e.g. 10000,5000,1000")
    ap.add_argument("--cache", required=True, type=Path)
    ap.add_argument("--locations")
    args = ap.parse_args()
    cuts = sorted((int(c) for c in args.cuts.split(",")), reverse=True)
    args.cache.mkdir(parents=True, exist_ok=True)

    from scraper.identity import public_slug
    settings = yaml.safe_load((ROOT / "config/settings.yaml").read_text(encoding="utf-8"))
    deep = set(settings["pipeline"].get("country_priority") or [])
    countries = [c for c in world.build_countries(
        world._load_locations(args.locations), world._iso_names_from_app())
        if c["name"] not in deep]

    # Three at a time: the public endpoint allows five per client.
    with ThreadPoolExecutor(3) as pool:
        found = list(pool.map(lambda c: fetch(c, cuts[-1], args.cache), countries))

    text = CITIES_YAML.read_text(encoding="utf-8")
    slugs = {public_slug(n) for n in existing_names(text)}
    coords = world._existing_coords()
    locales = world._existing_locales(text)
    listed = {c["name"]: set(re.findall(
        rf'- name: "?([^"\n]+)"?\n\s+country: "?{re.escape(c["name"])}"?\n', text))
        for c in countries}

    WAVES_DIR.mkdir(exist_ok=True)
    for cut in cuts:
        lines = []
        for country, cities in zip(countries, found):
            new, _ = world.pick_new(
                {n: i for n, i in cities.items() if i["pop"] >= cut},
                country, listed[country["name"]], slugs, coords)
            # cities.yaml quotes Norwegian ("no" is a YAML boolean); JSON must not.
            locale = (locales.get(country["name"]) or country["search_language"]).strip('"')
            lines += [json.dumps({
                "name": name, "country": country["name"], "locale": locale,
                "search_variants": world.variants(info, country), "coords": info["coord"],
            }, ensure_ascii=False) for name, info in new]
        (WAVES_DIR / f"cities-{cut}.jsonl").write_text(
            "".join(line + "\n" for line in lines), encoding="utf-8")
        print(f"cities-{cut}: {len(lines)} new cities")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
