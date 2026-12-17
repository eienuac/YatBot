from datetime import datetime

import pytest

import paper
import portfolio
from positions import TZ
from test_paper import Fake


def test_portfolio_runs_the_same_open_and_stop_as_the_simulator(monkeypatch, tmp_path):
    from storage import Store

    store = Store(str(tmp_path / "portfolio.db"))
    d = Fake(start=datetime(2025, 1, 6, 10, tzinfo=TZ).timestamp())
    closes = [100.0 + i * 0.05 for i in range(460)]
    signal = len(closes) - 6
    closes[signal] = 130.0
    closes[signal + 1] = 130.0
    closes[signal + 2] = 110.0
    d.series("AAA.IS", closes)
    d.c["AAA.IS"]["v"][signal] = 2.0
    d.series("XU100.IS", [1000.0] * len(closes))
    monkeypatch.setattr(portfolio.scanner, "BIST_UNIVERSE", ["AAA"])
    monkeypatch.setattr(portfolio.scanner, "bist_batch", lambda symbols, **opts: {s: d.c[s] for s in symbols})

    today = d.c["AAA.IS"]["t"][-1] + 86400
    r = portfolio.run(store, d, "bist", "kisa", 15, 100000, now=today)
    assert not paper.ids(store)
    assert r["n_trades"] == 1 and r["n_open"] == 0
    assert r["trades"][0]["entry"] == 130.0 and r["trades"][0]["exit"] == 110.0
    assert len(r["curve"]) == 16 and r["max_drawdown_pct"] < 0 and r["fees"] > 0

    s = paper.start(store, d, 100000, "kisa", "bist", now=d.c["AAA.IS"]["t"][signal] - 86400)
    paper.tick(store, d, now=d.c["AAA.IS"]["t"][signal] + 9 * 3600)
    paper.tick(store, d, now=today)
    sim = paper.load(store, s["id"])
    assert sim["trades"][0]["pnl"] == pytest.approx(r["trades"][0]["pnl"])
    assert sim["trades"][0]["closed_ts"] == r["trades"][0]["closed_ts"]
    assert paper.equity(sim) == pytest.approx(r["equity"])


def test_portfolio_validates_market_and_days(tmp_path):
    from storage import Store
    store = Store(str(tmp_path / "portfolio.db"))
    with pytest.raises(ValueError, match="Piyasa"):
        portfolio.run(store, None, market="yok")
    with pytest.raises(ValueError, match="gün"):
        portfolio.run(store, None, days=1)
