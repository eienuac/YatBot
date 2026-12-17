import math

import pytest
from fastapi.testclient import TestClient

import web
from storage import Store
from test_core import FakeData


def wave(n=400):
    return [100 + 0.15 * i + 8 * math.sin(i / 6) + 3 * math.sin(i / 2.3) for i in range(n)]


@pytest.fixture
def client(tmp_path, monkeypatch):
    d = FakeData()
    for sym in ("BTCUSDT", "THYAO.IS"):
        for itv in ("1d", "4h", "1h", "5m"):
            d.series[(sym, itv)] = wave()
        d.prices[sym] = wave()[-1]
    d.series[("XU100.IS", "1d")] = [1000 + 2 * math.sin(i * 2.1) for i in range(400)]
    monkeypatch.setattr(web, "data", d)
    monkeypatch.setattr(web, "store", Store(str(tmp_path / "w.db")))
    monkeypatch.setattr(web, "PASSWORD", "")
    web.SCAN_CACHE.clear()
    return TestClient(web.app)


def test_index_and_static(client):
    assert "YatBot" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200


def test_analyze(client):
    r = client.get("/api/analyze?q=THYAO").json()
    assert r["symbol"] == "THYAO" and r["unit"] == "₺" and len(r["candles"]) == 400
    assert r["setup"]["verdict"] in ("uygun", "piyasa", "teyit", "izle", "yok", "veri")
    assert r["regime"]["label"] and r["ma200"] and r["rsi"] and "report" in r
    assert client.get("/api/analyze?q=YOKBOYLE").status_code == 404


def test_positions_flow(client):
    r = client.post("/api/positions", json={"symbol": "BTC", "entry": "150", "stop": "140", "partial": True})
    assert r.status_code == 200 and "Pozisyon #1" in r.json()["message"]
    p = client.get("/api/positions").json()["positions"][0]
    assert p["symbol"] == "BTC" and p["stop"] == 140 and p["partial"] and p["partial_target"] == 165
    bad = client.post("/api/positions", json={"symbol": "BTC", "entry": "150", "stop": "200"})
    assert bad.status_code == 400
    assert "%+10.0" in client.delete("/api/positions/1?exit=165").json()["message"]
    assert client.get("/api/positions").json()["positions"] == []


def test_alerts_and_watchlist(client):
    assert client.post("/api/alerts", json={"kind": "alarm", "args": "BTC > 200"}).status_code == 200
    assert client.post("/api/alerts", json={"kind": "kosul", "args": "BTC rsi<99 fiyat>ma50"}).status_code == 200
    assert client.post("/api/alerts", json={"kind": "kosul", "args": "BTC foo<3"}).status_code == 400
    assert client.post("/api/alerts", json={"kind": "hack", "args": ""}).status_code == 400
    d = client.get("/api/alerts").json()
    assert len(d["alerts"]) == 2 and "rsi" in d["indicators"]
    assert client.delete("/api/alerts/1").status_code == 200
    assert client.post("/api/watchlist", json={"symbols": "BTC THYAO"}).status_code == 200
    assert {w["symbol"] for w in client.get("/api/alerts").json()["watchlist"]} == {"THYAO", "BTC"}
    assert client.delete("/api/watchlist/BTC").status_code == 200


def test_backtest(client):
    r = client.get("/api/backtest?q=BTC").json()
    assert r["symbol"] == "BTC" and len(r["strategies"]) == 3 and r["buy_hold"][0]["value"] == 100
    times = [p["time"] for p in r["buy_hold"]]
    assert times == sorted(times)
    r = client.get("/api/backtest?q=BTC&conds=rsi<40").json()
    assert "koşul backtest" in r["text"]
    assert client.get("/api/backtest?q=BTC&conds=rsi<40@4h").status_code == 400


def test_scan(client, monkeypatch):
    import strategy
    st = strategy.Setup("uygun", 100.0, stop=95.0, target=115.0, rr=3.0, regime="yukselen")
    bo = strategy.Breakout(True, 100.0, 92.0, [], "yukselen")
    coverage = {"closed_days": {"bist": "2026-12-16"}, "issues": ["Veri kaynağına erişilemedi."]}
    calls = []
    def fake_scan(data, scope, extra=()):
        calls.append(scope)
        return [("bist", "AAA.IS", st, bo)], 1, strategy.MKT_DATA_MISSING, coverage
    monkeypatch.setattr(web.scanner, "scan", fake_scan)
    r = client.get("/api/scan?scope=bist").json()
    row = r["rows"][0]
    assert row["symbol"] == "AAA" and row["breakout"] and round(row["stop_pct"], 1) == -5.0
    assert r["market"]["ok"] is None and "hesaplanamadı" in r["market"]["detail"]
    assert r["failed"] == 1 and r["closed_days"] == coverage["closed_days"] and r["issues"] == coverage["issues"]
    assert not r["cached"] and r["stale_after"] - r["scanned_at"] == 1800
    cached = client.get("/api/scan?scope=bist").json()
    assert cached["cached"] and cached["scanned_at"] == r["scanned_at"]
    assert not client.get("/api/scan?scope=bist&refresh=1").json()["cached"]
    assert calls == ["bist", "bist"]
    assert client.get("/api/scan?scope=foo").status_code == 400


def test_portfolio_backtest_route(client, monkeypatch):
    def fake_run(store, data, market, mode, days, cash):
        return {"result": [market, mode, days, cash]}

    assert client.get("/api/backtest/portfolio?days=1").status_code == 400
    monkeypatch.setattr(web.portfolio, "run", fake_run)
    assert client.get("/api/backtest/portfolio?market=hepsi&mode=kisa&days=45&cash=30000").json() == {
        "result": ["hepsi", "kisa", 45, 30000]
    }


def test_password(client, monkeypatch):
    monkeypatch.setattr(web, "PASSWORD", "gizli")
    assert client.get("/api/positions").status_code == 401
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/login"
    assert client.post("/login", data={"password": "yanlis"}).status_code == 401
    r = client.post("/login", data={"password": "gizli"}, follow_redirects=False)
    assert r.status_code == 303 and "yb" in r.cookies
    client.cookies.set("yb", r.cookies["yb"])
    assert client.get("/api/positions").status_code == 200


def test_sim_api(client):
    assert client.get("/api/sim").json() == {"sims": [], "max": 4}
    r = client.post("/api/sim", json={"action": "start", "cash": "50000", "mode": "kisa", "market": "bist"})
    assert r.status_code == 200 and "başladı" in r.json()["message"]
    r = client.post("/api/sim", json={"action": "start", "cash": "30000", "mode": "uzun", "market": "bist", "name": "orta"})
    assert r.status_code == 200 and "[orta]" in r.json()["message"]
    sims = client.get("/api/sim").json()["sims"]
    assert [x["id"] for x in sims] == ["kisa-bist", "orta"] and sims[0]["equity"] == 50000 and sims[1]["equity"] == 30000
    assert client.post("/api/sim", json={"action": "sifirla"}).status_code == 400       # hangi simülasyon?
    assert client.post("/api/sim", json={"action": "durdur", "id": "orta"}).status_code == 200
    assert [x["active"] for x in client.get("/api/sim").json()["sims"]] == [True, False]
    assert client.post("/api/sim", json={"action": "sifirla", "id": "kisa-bist"}).status_code == 200
    assert [x["id"] for x in client.get("/api/sim").json()["sims"]] == ["orta"]


def test_chart_timeframes(client):
    for q in ("THYAO", "BTC"):
        for tf in ("1h", "4h", "1w"):
            r = client.get(f"/api/chart?q={q}&tf={tf}")
            assert r.status_code == 200, (q, tf, r.text)
            j = r.json()
            times = [x["time"] for x in j["candles"]]
            assert j["tf"] == tf and len(times) > 1 and times == sorted(times) and len(set(times)) == len(times)
            assert len(j["volume"]) == len(times) and "rsi" in j and "ma20" in j
    w = client.get("/api/chart?q=THYAO&tf=1w").json()["candles"]
    assert len(w) < 80  # 400 günlük mum -> ~58 hafta
    assert client.get("/api/chart?q=THYAO&tf=3m").status_code == 400


def test_sim_positions_show_cost(client):
    import paper
    s = paper.start(web.store, web.data, 50000, "uzun", "bist")
    paper._buy(s, {"market": "bist", "symbol": "THYAO.IS", "kind": "geri", "stop": 90.0, "day": 0}, 100.0, 0, [])
    paper.save(web.store, s)
    p = client.get("/api/sim").json()["sims"][0]["positions"][0]
    assert p["cost"] > 0
    assert p["trigger"] is None
    assert client.get("/api/sim").json()["sims"][0]["intraday_watch"] == []
    s["watch"] = [{"symbol": "THYAO.IS", "level": 105.0, "after": "2026-12-16"}]
    paper.save(web.store, s)
    assert client.get("/api/sim").json()["sims"][0]["intraday_watch"] == [
        {"symbol": "THYAO", "level": 105.0, "after": "2026-12-16"}
    ]


def test_analyze_has_short(client):
    r = client.get("/api/analyze?q=THYAO").json()
    assert "short" in r and isinstance(r["short"]["checks"], list)
