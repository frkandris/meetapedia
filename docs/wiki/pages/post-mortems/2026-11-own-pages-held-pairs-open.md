---
type: Post-mortem
title: Our Own Listing Pages Held 1,188 Finished Pairs Open
description: Search lists stored before kozossegek.com joined the blocked list still named our own pages; the extraction loop skips them, the done-pair filter counted them, so 1,188 finished pairs were re-run every pass from 2026-11-23 while the catalogue had run out of new work.
tags: [worker, done-pairs, fetch, blocked-domains, extraction]
timestamp: 2026-11-28
resource: scraper/db.py
---
# Our Own Listing Pages Held 1,188 Finished Pairs Open

*Two checks disagreed about which URLs count, and the pair could never finish.*

## Symptom

From 2026-11-23 to 2026-11-28 the pipeline added no communities: every
`ai_only` pass logged `remaining=1188`, served every page from the extraction
cache and finished with `new_records=0` (`worker_extraction_idle`
`consecutive_empty` reached 455). Every `search_only` turn ended in about two
seconds with `remaining=0` and `pipeline_all_pairs_done`. Nothing logged an
error.

## Root cause

Two things at once, only one of them a bug.

- **The catalogue ran out.** The last `search_cache` row was written on
  2026-11-22: every pair of the ≥100,000 wave of [[world-expansion]] was
  searched and collected (61,602 pairs done). The collector had nothing to do
  — the same state as 2026-10-11, before that wave was imported.
- **1,188 finished pairs stayed open.** Their search lists were stored before
  2026-09-25, when `kozossegek.com` (and `meetapedia.com`) joined
  `fetch.blocked_domains`, so they still named our own listing pages, which
  had been scraped. `_run_ai_only` drops blocked URLs before extracting
  (`pipeline.py`, "The blocked list applies to pages cached before a domain
  joined it"), so those pages are never extracted. `get_fully_processed_pairs`
  did not drop them, read them as unextracted, and kept the pair outstanding
  for good. Measured in production on 2026-11-28: all 1,188 open pairs were
  open only because of a blocked page — 1,342 kozossegek.com and 12
  meetapedia.com URLs.

Each pass therefore re-walked the same 1,188 pairs from the head of
`pipeline.country_priority` (Ózd, Hungary, first), paid a preflight call, and
found nothing — the extraction side looked busy while there was no work.

## Fix

`get_fully_processed_pairs(blocked_domains=…)` drops blocked URLs **before**
the `max_pages` cap, the same list the extraction loop filters with; the
pipeline and `/v1/backlog` pass `config.fetch_blocked_domains`. Before the cap,
because a blocked URL never takes a fetch slot (`search_all(usable=…)`), so the
cap must count the pages extraction actually reads.

This empties the `ai_only` list. It does not bring new communities: that needs
new pairs — the next wave of [[world-expansion]].

## Lesson

A "done" check and the loop it gates must filter with the same rule. Every
time the loop learns to skip something (a blocked domain, a quarantined page, a
dead pair — [[2026-11-collector-stuck-on-dead-pairs]]), the done check has to
learn it in the same change, or the skipped item becomes permanent work.
