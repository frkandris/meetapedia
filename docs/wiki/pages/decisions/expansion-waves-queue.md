---
type: Decision
title: Expansion Waves Are Queued Ahead and Open Themselves
description: The collector ran out of catalogue and idled for days in November and again in December 2026, so the next batches now ship in config/waves.yaml and the worker opens one whenever nothing is left to search.
tags: [expansion, worker, collector, cities, topics, cost]
timestamp: 2026-12-26
resource: scraper/waves.py
---
# Expansion Waves Are Queued Ahead and Open Themselves

*A finite catalogue behind a continuous worker needs a queue, not a reminder.*

## The situation that forced it

Wave 1 of [[world-expansion]] was finished on 2026-11-22 and wave 2 on
2026-12-23. Both times every run after that reported success with 0 pairs until
the operator noticed the empty daily reports. Nothing was broken: the next
batch was an import, a commit and a deploy away.

## The decision

`config/waves.yaml` lists prepared waves in opening order. After a collector
turn that fetched nothing, the worker counts the pairs still to search
(`waves.open_next_wave`); at zero it records the next wave in the `open_waves`
table, reloads the catalogue and carries on.

- **City waves** (`config/waves/cities-<N>.jsonl`, built by
  `scripts/build_waves.py`): 807 cities of
  ≥10,000 people, 1,038 of ≥5,000 and 1,041 of ≥1,000, ~17,300 pairs.
- **Topic waves**: one more topic for the core-tier cities outside
  `pipeline.country_priority`. 23 of them, mostly
  6,918 pairs each, ordered by communities per city measured on the 634 cities
  that run all topics.

They run under the unchanged `search.daily_budget_usd` of $1 and one paid query
per pair, about $0.00063 each: ~163,600 pairs and ~$103 in all, about six
months at the 915 pairs a day wave 2 averaged.

## Why it is built this way

- **The queue is asked, not the run.** A turn that fetched nothing may have hit
  the daily budget or been preempted before its first pair
  ([[2026-12-district-check-starved-collector]]); opening on that signal would
  empty the queue in an afternoon.
- **Open waves are stored in the database**, because `config/` ships in the
  image and is lost at every deploy.
- **One wave at a time, not everything at once.** The worker walks countries by
  priority, so one large catalogue would finish India's villages before
  reaching small countries — the reason for waves in the first place.
- **Topic waves exist because small cities run out.** Wikidata types few places
  as "city" below 15,000 people. The core cities search 6 of 36 topics, so
  topics are the larger reserve.
- **A topic wave skips a language `topics.yaml` has no terms for**: the search
  would silently run in English and still be paid for. Adding terms before the
  wave opens widens it; adding them after reopens those pairs.
- **Hungary, Germany, Indonesia and Sweden keep their core tier**: their small
  settlements were restricted deliberately ([[cost-optimization-2026-07]]).

## Adding more

Append to `config/waves.yaml`. Never rename an open wave: the name is what the
table remembers. Which are open:
`SELECT * FROM open_waves ORDER BY opened_at`.
