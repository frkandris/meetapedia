---
type: Post-mortem
title: SQLite Connections Were Never Closed, and the Site Went Dark (2026-12-27)
description: "`with _connect()` only commits; a sqlite3.Connection references itself, so each one stayed open until a full garbage collection. The container ran out of file descriptors and both sites timed out."
tags: [incident, sqlite, performance, event-loop, deployment]
timestamp: 2026-12-27
resource: scraper/db.py
---

# SQLite Connections Were Never Closed, and the Site Went Dark (2026-12-27)

*The worker was busy, the healthcheck was green, and no page answered.*

## Summary

Both sites timed out for minutes at a time on 2026-12-26 and 12-27. The log held
11,811 `[Errno 24] Too many open files` between 04:12 and 05:37 UTC, in six
bursts, and the container had restarted three times since the previous deploy.
It was found by accident, while checking an unrelated push.

## Root cause

`with sqlite3.connect(...) as conn` commits or rolls back. It does **not** close.
All 148 uses of `_connect` relied on refcounting to close, and that never
happens: the connection's statement cache refers back to the connection, so the
object is a cycle and waits for a full garbage collection. With the collector
switched off, 100% of the connections the test suite opened were still open.

A process holding ~3 GB runs a full collection rarely. In between, descriptors
piled up (25 to 140 on the database within one quiet minute) against a soft
limit of 1024, together with the client sockets queueing behind a blocked loop.

## Fix

- `_connect` returns a `_ClosingConnection`, whose `with` block closes. The
  checkpoint SQLite runs when the last connection closes is switched off, or a
  quiet site would checkpoint and delete the WAL after every query.
- The process lifts its own descriptor limit to 65,536 at boot.
- `scraper/loop_watch.py` logs `event_loop_blocked` with the stack of whatever
  holds the loop for over 2 s.

## The second half: a blocked loop

Closing connections took the database descriptors from 25-140 to 11-16, but
`/healthz` still stalled, up to 10 s. The watchdog named the cause within two
minutes: public pages. Their handlers were `async def` without awaiting
anything, so every query and every megabyte of rendered HTML ran on the one loop
that the worker, `/healthz` and all other visitors share.

- Public page handlers are plain `def` now. FastAPI runs those on a thread, at
  most `PAGE_THREADS` (8) at a time.
- `idx_comm_visible_city_topic` answers the per-city counts nearly every page
  asks for (0.2-0.3 s each on 120,000 communities without it).

## Follow-up: /people (same day)

The people index took 9.9 s. It matched all 43,000 people against all 120,000
groups on every visit, just to fill the city picker, and ran `init_db` first,
which can wait for the writer lock. The picker's cities are kept for an hour and
refreshed behind the visitor (`people_cities`, warmed at boot); a picked city is
read live by index, about 7 ms.

## Lessons

- An `async def` handler that awaits nothing is a synchronous one that also
  stops everybody else.
- `with` on a `sqlite3` connection is a transaction, not a lifetime.
- The healthcheck's 25 s timeout let a site no visitor could use pass as healthy.

Related: [[2026-08-healthz-db-query-outage]], [[continuous-worker]].
