"""Connections must close with their `with` block, and loop stalls must be named.

2026-12-27: every `_connect` leaked until a full garbage collection, the
container ran out of file descriptors and both sites went dark for minutes.
"""
import asyncio
import gc
import resource
import sqlite3
import time

import pytest
import structlog

from scraper import loop_watch
from scraper.db import _connect, get_total_community_count, init_db


def _is_closed(conn) -> bool:
    try:
        conn.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return True
    return False


def test_with_block_commits_then_closes(tmp_path):
    db = tmp_path / "a.db"
    with _connect(db) as conn:
        conn.execute("CREATE TABLE t (a)")
        conn.execute("INSERT INTO t VALUES (1)")
    assert _is_closed(conn)
    with _connect(db) as conn:
        assert conn.execute("SELECT a FROM t").fetchall() == [(1,)]


def test_with_block_rolls_back_then_closes_on_error(tmp_path):
    db = tmp_path / "a.db"
    with _connect(db) as conn:
        conn.execute("CREATE TABLE t (a)")
    with pytest.raises(RuntimeError):
        with _connect(db) as conn:
            conn.execute("INSERT INTO t VALUES (1)")
            raise RuntimeError("boom")
    assert _is_closed(conn)
    with _connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM t").fetchone() == (0,)


def test_queries_leave_no_open_connection_without_gc(tmp_path, monkeypatch):
    db = tmp_path / "a.db"
    init_db(db)
    opened = []
    real = sqlite3.connect
    monkeypatch.setattr("scraper.db.sqlite3.connect",
                        lambda *a, **kw: opened.append(real(*a, **kw)) or opened[-1])
    gc.disable()
    try:
        for _ in range(20):
            get_total_community_count(db)
    finally:
        gc.enable()
    assert len(opened) == 20
    assert all(_is_closed(c) for c in opened)


def test_blocked_loop_is_reported_with_the_blocking_function():
    def the_culprit():
        time.sleep(1.2)

    async def scenario():
        task = asyncio.create_task(loop_watch.watch_loop(stall_s=0.3))
        await asyncio.sleep(0.05)
        the_culprit()
        await asyncio.sleep(0.05)
        task.cancel()

    with structlog.testing.capture_logs() as logs:
        asyncio.run(scenario())
    stalls = [e for e in logs if e["event"] == "event_loop_blocked"]
    assert len(stalls) == 1
    assert "the_culprit" in stalls[0]["stack"]


def test_open_file_limit_is_raised_but_never_lowered(monkeypatch):
    state = {"v": (1024, 524288)}
    monkeypatch.setattr(resource, "getrlimit", lambda _: state["v"])
    monkeypatch.setattr(resource, "setrlimit", lambda _, v: state.update(v=v))
    assert loop_watch.raise_open_file_limit() == 65536
    state["v"] = (100_000, 524288)
    assert loop_watch.raise_open_file_limit() == 100_000
