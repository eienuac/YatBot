from datetime import datetime

import pytest

import positions
from positions import TZ
from storage import Store

DAY = 86400


def ts(y, m, d, h=0):
    return datetime(y, m, d, h, tzinfo=TZ).timestamp()


class Fake:
    """Günlük mumları ve anlık fiyatı elle kontrol edilen veri kaynağı."""
    def __init__(self, closes, start=ts(2026, 1, 1, 10), lows=None):
        self.price_now = closes[-1]
        self.c = {"t": [start + k * DAY for k in range(len(closes))], "c": list(closes),
                  "o": list(closes), "h": [x + 1 for x in closes],
                  "l": lows or [x - 1 for x in closes], "v": [1.0] * len(closes)}

    def candles(self, m, s, i, n):
        return {k: v[-n:] for k, v in self.c.items()}

    def price(self, m, s):
        return self.price_now

    def add(self, close, low=None):
        self.c["t"].append(self.c["t"][-1] + DAY)
        for k in ("c", "o"):
            self.c[k].append(close)
        self.c["h"].append(close + 1)
        self.c["l"].append(close - 1 if low is None else low)
        self.c["v"].append(1.0)
        self.price_now = close


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "p.db"))


def test_trailing_stop_rises_and_never_falls(store):
    f = Fake([100.0] * 30)                                  # ATR ~2 (yüksek-düşük farkı)
    now = f.c["t"][-1] + DAY                                # son mum dünkü, kapanmış
    p = positions.open_position(store, f, "bist", "TEST.IS", 100.0, 95.0, now)
    assert p.stop == 95.0
    for close in (104, 110, 118):
        f.add(close)
    now = f.c["t"][-1] + DAY
    msgs = positions.run_positions(store, f, now)
    p = store.positions()[0]
    assert p.high_close == 118 and p.stop > 105 and any("stop yükseldi" in m for m in msgs)
    high_stop = p.stop
    f.add(116)                                              # düşüş: stop yerinde kalmalı
    p.last_sync = 0
    store.save_position(p)
    positions.run_positions(store, f, f.c["t"][-1] + DAY)
    assert store.positions()[0].stop >= high_stop               # düşüşte stop inmez


def test_stop_hit_alert_once(store):
    f = Fake([100.0] * 30)
    now = f.c["t"][-1] + DAY
    positions.open_position(store, f, "bist", "TEST.IS", 100.0, 95.0, now)
    f.price_now = 94.0
    msgs = positions.run_positions(store, f, now + 60)
    assert len(msgs) == 1 and "stop seviyesine geldi" in msgs[0] and "/kapat 1" in msgs[0]
    assert positions.run_positions(store, f, now + 120) == []    # tekrar bildirmez
    assert "STOP GELDİ" in positions.status_text(store, f)


def test_missed_stop_while_offline(store):
    f = Fake([100.0] * 30)
    positions.open_position(store, f, "bist", "TEST.IS", 100.0, 95.0, f.c["t"][-1] + DAY)
    f.add(99.0, low=93.0)                                   # gün içi stopa değip geri döndü
    f.add(101.0)
    msgs = positions.run_positions(store, f, f.c["t"][-1] + DAY)
    assert any("stopa değdi" in m for m in msgs)


def test_open_candle_not_used():
    f = Fake([100.0] * 10)
    # kripto: son mum her zaman açık
    assert positions.last_closed_index("crypto", f.c, f.c["t"][-1] + 3600) == 9 - 1
    # BIST: bugünün mumu 18:30'dan önce açık, sonra kapalı
    last_day = datetime.fromtimestamp(f.c["t"][-1], TZ)
    morning = last_day.replace(hour=12).timestamp()
    evening = last_day.replace(hour=19).timestamp()
    assert positions.last_closed_index("bist", f.c, morning) == 8
    assert positions.last_closed_index("bist", f.c, evening) == 9


def test_commands(store):
    from commands import UserError, cmd_kapat, cmd_pozisyon, cmd_pozisyonlar

    class D(Fake):
        def resolve(self, t):
            return "bist", "TEST.IS"
    d = D([100.0] * 300)
    out = cmd_pozisyon(store, d, ["TEST", "100", "95"])
    assert "Pozisyon #1" in out and "95.00" in out
    assert "#1" in cmd_pozisyonlar(store, d, [])
    out = cmd_pozisyon(store, d, ["TEST", "100"])            # stop otomatik
    assert "Pozisyon #2" in out
    with pytest.raises(UserError):
        cmd_pozisyon(store, d, ["TEST", "100", "120"])        # stop girişten büyük
    assert "%+10.0" in cmd_kapat(store, d, ["1", "110"])
    with pytest.raises(UserError):
        cmd_kapat(store, d, ["1"])


def test_partial_profit_alert(store):
    f = Fake([100.0] * 30)
    now = f.c["t"][-1] + DAY
    p = positions.open_position(store, f, "bist", "TEST.IS", 100.0, 96.0, now, partial=True)
    assert positions.partial_target(p) == 106.0                   # 100 + 1.5 x 4
    f.price_now = 105.0
    assert positions.run_positions(store, f, now + 60) == []
    f.price_now = 106.5
    msgs = positions.run_positions(store, f, now + 120)
    assert len(msgs) == 1 and "YARISINI" in msgs[0]
    assert positions.run_positions(store, f, now + 180) == []     # bir kez
    assert "yarısı satıldı" in positions.status_text(store, f)


def test_old_database_migrates(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE positions(id INTEGER PRIMARY KEY AUTOINCREMENT, market TEXT NOT NULL, "
                "symbol TEXT NOT NULL, entry REAL NOT NULL, initial_stop REAL NOT NULL, stop REAL NOT NULL, "
                "high_close REAL NOT NULL, last_day TEXT NOT NULL, opened REAL NOT NULL, "
                "alerted INTEGER NOT NULL DEFAULT 0, last_sync REAL NOT NULL DEFAULT 0)")
    con.execute("INSERT INTO positions(market,symbol,entry,initial_stop,stop,high_close,last_day,opened) "
                "VALUES('bist','X.IS',10,9,9,10,'2026-01-01',0)")
    con.commit(); con.close()
    s = Store(path)                                               # eski pozisyon silinmeden yeni sütunlar eklenir
    p = s.positions()[0]
    assert p.symbol == "X.IS" and p.partial is False


def test_kisa_position_uses_short_rule_and_expires(store):
    """Kısa vade sinyaliyle alınan pozisyon backtestteki kuralla izlenir: 1.5 ATR stop, en fazla 10 gün."""
    import strategy
    f = Fake([100.0] * 30)                                  # ATR ~2
    now = f.c["t"][-1] + DAY
    p = positions.open_position(store, f, "bist", "TEST.IS", 100.0, None, now, kind="kisa")
    assert p.kind == "kisa" and 96.5 < p.stop < 97.5        # 100 − 1.5 × ~2
    g = positions.open_position(store, f, "bist", "TEST.IS", 100.0, 95.0, now)
    assert g.kind == "geri"
    for k in range(strategy.SHORT_MAX_HOLD):
        f.add(101.0 + k)
    msgs = positions.run_positions(store, f, f.c["t"][-1] + DAY)
    ps = {x.kind: x for x in store.positions()}
    assert ps["kisa"].days == strategy.SHORT_MAX_HOLD and ps["kisa"].alerted
    assert any("işlem günü doldu" in m for m in msgs)
    assert not ps["geri"].alerted and ps["geri"].days == strategy.SHORT_MAX_HOLD   # geri çekilmede süre sınırı yok
    assert ps["kisa"].stop > ps["geri"].stop                                        # 1.5 ATR iz stop daha yakın


def test_entry_day_dip_before_purchase_is_not_a_stop(store):
    """Alış günü: günün dibi alıştan ÖNCE stopun altındaydı; alıştan sonra değmedi → yanlış 'stop' bildirimi yok."""
    f = Fake([100.0] * 30)
    day = f.c["t"][-1] + DAY                                # yeni gün 10:00
    positions.open_position(store, f, "bist", "TEST.IS", 100.0, 95.0, day + 4 * 3600)   # 14:00'te alındı
    f.add(99.0, low=93.0)                                    # günün dibi 93
    hourly = {"t": [day, day + 3600, day + 4 * 3600, day + 6 * 3600], "o": [99, 94, 98, 99],
              "h": [100, 96, 99, 100], "l": [93.5, 93.0, 97.0, 98.0], "c": [94, 95, 98, 99], "v": [1] * 4}
    f.candles = lambda m, s, i, n: hourly if i == "1h" else {k: v[-n:] for k, v in f.c.items()}
    msgs = positions.run_positions(store, f, day + DAY)
    assert not any("stopa değdi" in m for m in msgs) and not store.positions()[0].alerted
    # aynı gün alıştan SONRA stopa değseydi bildirilirdi
    hourly["l"][3] = 94.0
    import sqlite3
    with sqlite3.connect(store.path) as con:                 # aynı günü yeniden işlet
        con.execute("UPDATE positions SET last_day=?, last_sync=0", (positions.day_of(f.c["t"][-2]),))
    msgs = positions.run_positions(store, f, day + DAY)
    assert any("stopa değdi" in m for m in msgs)


def test_old_database_gets_kind_and_days(tmp_path):
    import sqlite3
    path = str(tmp_path / "old2.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE positions(id INTEGER PRIMARY KEY AUTOINCREMENT, market TEXT NOT NULL, "
                "symbol TEXT NOT NULL, entry REAL NOT NULL, initial_stop REAL NOT NULL, stop REAL NOT NULL, "
                "high_close REAL NOT NULL, last_day TEXT NOT NULL, opened REAL NOT NULL, "
                "alerted INTEGER NOT NULL DEFAULT 0, last_sync REAL NOT NULL DEFAULT 0, "
                "partial INTEGER NOT NULL DEFAULT 0, partial_done INTEGER NOT NULL DEFAULT 0)")
    con.execute("INSERT INTO positions(market,symbol,entry,initial_stop,stop,high_close,last_day,opened) "
                "VALUES('bist','X.IS',10,9,9,10,'2026-01-01',5)")
    con.commit(); con.close()
    p = Store(path).positions()[0]
    assert p.kind == "geri" and p.days == 0 and p.opened == 5
