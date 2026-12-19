"""Tests for the Tempus client, cache, circuit breaker and error reporting (no network)."""
import html
import json
import unittest
from unittest import mock

import requests

import tempus_client as tc
import main
import app as flask_app


class FakeResponse:
    def __init__(self, status=200, text="", headers=None, payload=None):
        self.status_code = status
        self.text = text
        self.headers = headers or {}
        self._payload = payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.cookies = requests.cookies.RequestsCookieJar()

    def request(self, method, url, **kwargs):
        self.calls += 1
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def page(props=None, version="v1"):
    data = {"props": props or {}, "version": version}
    return FakeResponse(200, f'<div id="app" data-page="{html.escape(json.dumps(data))}"></div>')


class ClientTests(unittest.TestCase):
    def setUp(self):
        tc.clear_cache()
        tc._blocked_until = 0.0
        self.sleep = mock.patch("time.sleep").start()
        self.addCleanup(mock.patch.stopall)

    def use_session(self, responses):
        fake = FakeSession(responses)
        self.refresh_calls = []

        def get_session(refresh=False):
            if refresh:
                self.refresh_calls.append(True)
            return fake

        mock.patch.object(tc, "get_session", side_effect=get_session).start()
        return fake

    def test_retry_with_fresh_session_after_403(self):
        fake = self.use_session([FakeResponse(403, "denied"), page({"swimmer": {"name": "A"}})])
        data, stale = tc.fetch_swimmer_page(1, 2026)
        self.assertEqual(data["props"]["swimmer"]["name"], "A")
        self.assertIsNone(stale)
        self.assertEqual(fake.calls, 2)
        self.assertEqual(self.refresh_calls, [True])      # new session after the 403
        self.assertEqual(self.sleep.call_count, 1)        # backed off once

    def test_persistent_block_raises_and_trips_circuit_breaker(self):
        fake = self.use_session([FakeResponse(403)] * 3)
        with self.assertRaises(tc.TempusBlocked):
            tc.fetch_swimmer_page(1, 2026)
        self.assertEqual(fake.calls, 3)
        with self.assertRaises(tc.TempusBlocked):          # fails fast, no new request to Tempus
            tc.fetch_swimmer_page(2, 2026)
        self.assertEqual(fake.calls, 3)

    def test_cache_avoids_second_request(self):
        fake = self.use_session([page({"x": 1})])
        tc.fetch_swimmer_page(1, 2026)
        tc.fetch_swimmer_page(1, 2026)
        self.assertEqual(fake.calls, 1)

    def test_cache_can_be_disabled(self):
        fake = self.use_session([page(), page()])
        with mock.patch.object(tc, "CACHE_TTL", 0):
            tc.fetch_swimmer_page(1, 2026)
            tc.fetch_swimmer_page(1, 2026)
        self.assertEqual(fake.calls, 2)

    def test_stale_copy_is_served_when_tempus_fails(self):
        self.use_session([page({"x": 1}), FakeResponse(403), FakeResponse(403), FakeResponse(403)])
        tc.fetch_swimmer_page(1, 2026)
        saved_at, mono, data = tc._cache[("1", 2026)]
        tc._cache[("1", 2026)] = (saved_at, mono - 10_000, data)   # older than the fresh TTL
        data2, stale_since = tc.fetch_swimmer_page(1, 2026)
        self.assertEqual(data2["props"], {"x": 1})
        self.assertEqual(stale_since, saved_at)

    def test_network_errors_are_retried_then_reported(self):
        self.use_session([requests.ConnectionError("boom")] * 3)
        with self.assertRaises(tc.TempusError) as ctx:
            tc.fetch_swimmer_page(1, 2026)
        self.assertNotIsInstance(ctx.exception, tc.TempusBlocked)

    def test_404_is_not_retried(self):
        fake = self.use_session([FakeResponse(404)])
        with self.assertRaises(tc.TempusError):
            tc.fetch_swimmer_page(1, 2026)
        self.assertEqual(fake.calls, 1)


class MainTests(unittest.TestCase):
    def setUp(self):
        tc.clear_cache()
        tc._blocked_until = 0.0
        mock.patch("time.sleep").start()
        self.addCleanup(mock.patch.stopall)

    def test_swimmer_data_reports_block(self):
        with mock.patch.object(main, "fetch_swimmer_page", side_effect=tc.TempusBlocked(403)):
            result = main.fetch_swimmer_data("1", 2026)
        self.assertTrue(result["blocked"])
        self.assertEqual(result["error"], tc.BLOCKED_MESSAGE)

    def test_swimmer_data_carries_stale_marker(self):
        props = {"swimmer": {"name": "A", "id": 1, "class_name": "Herrar"}, "results_short": {"data": []},
                 "results_long": {"data": []}}
        with mock.patch.object(main, "fetch_swimmer_page", return_value=({"props": props}, 1234.0)):
            result = main.fetch_swimmer_data("1", 2026)
        self.assertEqual(result["stale_since"], 1234.0)
        self.assertEqual(result["gender"], "M")

    def test_evolution_reports_missing_years(self):
        props = {"swimmer": {"name": "A", "id": 1}, "results_short": {"data": []}, "results_long": {"data": []}}

        def fake(swimmer_id, year):
            if year in (2021, 2022):
                raise tc.TempusBlocked(403)
            return {"props": props}, None

        with mock.patch.object(main, "fetch_swimmer_page", side_effect=fake):
            result = main.fetch_swimmer_evolution("1", start_year=2020, end_year=2024)
        self.assertEqual(result["missing_years"], [2021, 2022])

    def test_evolution_all_blocked_is_an_error(self):
        with mock.patch.object(main, "fetch_swimmer_page", side_effect=tc.TempusBlocked(403)):
            result = main.fetch_swimmer_evolution("1", start_year=2020, end_year=2022)
        self.assertTrue(result["blocked"])

    def test_search_never_turns_a_block_into_no_results(self):
        engine = main.SwimmerSearchEngine()
        with mock.patch.object(engine, "_query_tempus", side_effect=tc.TempusBlocked(403)):
            with self.assertRaises(tc.TempusBlocked):
                engine.search("Anna")

    def test_search_keeps_partial_results(self):
        engine = main.SwimmerSearchEngine()
        hit = [{"id": "5", "name": "Anna B", "birth_year": 2000, "club": "", "gender": ""}]
        with mock.patch.object(engine, "_query_tempus", side_effect=[tc.TempusBlocked(403), hit]):
            self.assertEqual(engine.search("Anna"), hit)

    def test_search_recovers_after_csrf_failure(self):
        engine = main.SwimmerSearchEngine()
        init = page({}, version="v9")
        ok = FakeResponse(200, payload={"props": {"swimmers": {"data": [
            {"id": 7, "first_name": "Anna", "last_name": "B", "birth_year": 2000,
             "swim_clubs_label": "SK", "class_name": "Damer"}]}}})
        bad = FakeResponse(419, "csrf")
        with mock.patch.object(main, "tempus_request", side_effect=[init, bad, init, ok]) as req:
            result = engine._query_tempus(first_name="Anna")
        self.assertEqual(result[0]["id"], "7")
        self.assertEqual(req.call_count, 4)    # init, POST (419), re-init, POST (200)

    def test_session_is_not_created_at_import_time(self):
        self.assertFalse(main.SwimmerSearchEngine().ready)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = flask_app.app.test_client()

    def test_search_blocked_is_503_not_empty_list(self):
        with mock.patch.object(flask_app, "search_swimmers", side_effect=tc.TempusBlocked(403)):
            resp = self.client.get("/api/search?q=anna")
        self.assertEqual(resp.status_code, 503)
        self.assertTrue(resp.get_json()["blocked"])

    def test_swimmer_blocked_is_503(self):
        with mock.patch.object(flask_app, "fetch_swimmer_data", return_value={"error": "x", "blocked": True}):
            self.assertEqual(self.client.get("/api/swimmer/1").status_code, 503)

    def test_evolution_blocked_is_503(self):
        with mock.patch.object(flask_app, "fetch_swimmer_evolution", return_value={"error": "x", "blocked": True}):
            self.assertEqual(self.client.get("/api/swimmer/1/evolution").status_code, 503)


if __name__ == "__main__":
    unittest.main()
