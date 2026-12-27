"""/people must not match every person against every group per visit."""
import time

import pytest
from fastapi.testclient import TestClient
from people_seed import seed_groups

from scraper.config import CityConfig
from scraper.db import init_db, upsert_persons
from scraper.models import PersonRecord
from scraper.web import app as web_app
from scraper.web.state import app_state

KOZ = {"host": "kozossegek.com"}


def _add(db, name, city):
    upsert_persons(db, [PersonRecord(
        name=name, role="leader", city=city, topic="running",
        community_name=f"{city} Futók", source_url="https://a.test",
        extracted_at="2026-01-01T00:00:00+00:00").model_dump()])
    seed_groups(db)


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "scraper.db"
    init_db(path)
    _add(path, "Kovács János", "Budapest")
    monkeypatch.setattr(app_state, "db_path", path)
    monkeypatch.setattr(app_state, "cities", [
        CityConfig(name=n, country="Hungary", locale="hu", search_variants=[])
        for n in ("Budapest", "Debrecen", "Szeged")])
    monkeypatch.setattr(web_app, "_PEOPLE_CITIES_CACHE", {})
    return path


@pytest.fixture
def reads(monkeypatch):
    calls = []
    real = web_app.get_publishable_persons
    monkeypatch.setattr(web_app, "get_publishable_persons",
                        lambda p, city=None: calls.append(city) or real(p, city))
    return calls


def test_the_full_scan_runs_once_and_a_city_reads_only_itself(db, reads):
    client = TestClient(web_app.app)
    assert 'value="Budapest"' in client.get("/emberek", headers=KOZ).text
    client.get("/emberek", headers=KOZ)
    page = client.get("/emberek?city=budapest", headers=KOZ).text
    assert "Kovács János" in page
    assert reads == [None, "Budapest"]


def test_the_picker_offers_only_cities_with_people(db):
    page = TestClient(web_app.app).get("/emberek", headers=KOZ).text
    assert 'value="Debrecen"' not in page


def test_a_picked_city_is_live_even_when_the_picker_is_older(db):
    client = TestClient(web_app.app)
    client.get("/emberek", headers=KOZ)
    _add(db, "Nagy Éva", "Debrecen")
    page = client.get("/emberek?city=Debrecen", headers=KOZ).text
    assert "Nagy Éva" in page
    assert 'value="Debrecen" selected' in page


def test_an_expired_list_is_served_at_once_and_refreshed_behind(db, monkeypatch):
    assert web_app.people_cities(db) == {"Budapest"}
    _add(db, "Nagy Éva", "Debrecen")
    monkeypatch.setattr(web_app, "_PEOPLE_CITIES_TTL", -1.0)
    assert web_app.people_cities(db) == {"Budapest"}
    monkeypatch.setattr(web_app, "_PEOPLE_CITIES_TTL", 3600.0)
    deadline = time.monotonic() + 5
    while web_app.people_cities(db) != {"Budapest", "Debrecen"}:
        assert time.monotonic() < deadline, "never refreshed"
        time.sleep(0.02)
