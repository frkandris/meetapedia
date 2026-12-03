---
type: Post-mortem
title: The District Check Ate Every Collector Turn
description: After wave 2 of the world expansion the collector logged its done-pair filter and then sat 16 minutes in the district check — 360 separate thread hops on a loop busy rendering city pages — and by the time it finished the extraction park had expired, so every turn was preempted before its first pair.
tags: [worker, collector, event-loop, districts, search]
timestamp: 2026-12-03
resource: scraper/pipeline.py
---
# The District Check Ate Every Collector Turn

*A per-pair `await` that is cheap offline is not cheap on a busy event loop.*

## Symptom

On 2026-12-03, after wave 2 of [[world-expansion]] added 19,212 pairs, every
`search_only` turn logged `done_pair_filter … seconds≈0.8`, then nothing for
about 16 minutes, then `pairs_skipped_fully_processed remaining=19212` and at
once `run_window_closed` with `fetched=0`. No `search_cache` row and no
`dataforseo_microusd` spend that day. `/healthz` took 24 s to answer.

## Root cause

`_pairs_needing_districts` (search_only only, see [[district-search]]) checked
the ~360 done pairs of district cities with one `_off_loop` call **each**:
the shared DB lock, an executor slot, then a turn back on the event loop.
Offline the whole check takes 0.4 s. In production the loop was saturated by
public city-page renders — `py-spy dump` (run via `docker exec --privileged`)
showed the main thread in `_nearby_cities` → `get_city_totals` (a synchronous
0.17 s query per render) in every sample — so each hop waited ~2.7 s.

Meanwhile the extraction park (`extract_idle_until`, 900 s) ran out. The
collector's turn was not "alternating", so `worker_should_stop` returns
`quota and extract_ready`: true the moment the check finished, and the run
stopped before its first pair. Before the import the same stretch took 73 s,
short enough to leave the collector most of its 15 minutes.

## Fix

The check runs as one synchronous function behind a single `_off_loop`
(`pipeline._pairs_needing_districts`), so its cost no longer scales with the
loop's latency. Test: `tests/test_search_depth.py::test_the_district_check_takes_one_thread_hop_for_every_pair`.

Not changed: `get_city_totals` still runs on the loop for every city page.

## Lesson

A loop of `await`s over N items costs N × the loop's latency, not N × the
work. Batch the items into one off-loop call before the loop gets busy, and
when a pass that should take seconds takes minutes, take a stack dump before
reading more code.
