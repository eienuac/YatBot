"""SQLite ile alarm, takip listesi ve ayar saklama."""
import json
import sqlite3
import time
from dataclasses import dataclass

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL, market TEXT NOT NULL, symbol TEXT NOT NULL,
  params TEXT NOT NULL, armed INTEGER NOT NULL DEFAULT 1,
  last_fired REAL, state TEXT, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS watchlist(
  market TEXT NOT NULL, symbol TEXT NOT NULL, PRIMARY KEY(market, symbol));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS positions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  market TEXT NOT NULL, symbol TEXT NOT NULL, entry REAL NOT NULL,
  initial_stop REAL NOT NULL, stop REAL NOT NULL, high_close REAL NOT NULL,
  last_day TEXT NOT NULL, opened REAL NOT NULL,
  alerted INTEGER NOT NULL DEFAULT 0, last_sync REAL NOT NULL DEFAULT 0);
"""


@dataclass
class Alert:
    id: int | None
    kind: str      # price | change | rsi | cross
    market: str    # crypto | bist
    symbol: str    # BTCUSDT | THYAO.IS
    params: dict
    armed: bool = True
    last_fired: float | None = None
    state: str | None = None


@dataclass
class Position:
    id: int | None
    market: str
    symbol: str
    entry: float
    initial_stop: float
    stop: float
    high_close: float     # girişten beri en yüksek kapanış
    last_day: str         # stop hesabına katılan son kapanmış günlük mum (YYYY-MM-DD)
    alerted: bool = False  # stop bildirimi gönderildi mi
    last_sync: float = 0.0
    partial: bool = False       # kısmi kâr bildirimi istendi mi
    partial_done: bool = False  # kısmi kâr bildirimi gönderildi mi
    opened: float = 0.0         # pozisyonun eklendiği an
    kind: str = "geri"          # hangi stratejinin kuralıyla takip edilir: geri | kirilim | kisa
    days: int = 0               # alıştan beri işlenen kapanmış gün sayısı (kısa vadede süre sınırı için)


class Store:
    def __init__(self, path="fiyatbot.db"):
        self.path = path
        with self._c() as c:
            c.executescript(SCHEMA)
            cols = {r[1] for r in c.execute("PRAGMA table_info(positions)")}
            for col in ("partial", "partial_done", "days"):  # eski veritabanlarını güncelle
                if col not in cols:
                    c.execute(f"ALTER TABLE positions ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
            if "kind" not in cols:
                c.execute("ALTER TABLE positions ADD COLUMN kind TEXT NOT NULL DEFAULT 'geri'")

    def _c(self):
        # Her işlemde yeni bağlantı: bot ve arka plan işi farklı thread'lerde güvenle çalışır
        return sqlite3.connect(self.path)

    # --- alarmlar ---
    def add_alert(self, a: Alert) -> int:
        with self._c() as c:
            cur = c.execute(
                "INSERT INTO alerts(kind,market,symbol,params,created) VALUES(?,?,?,?,?)",
                (a.kind, a.market, a.symbol, json.dumps(a.params), time.time()))
            return cur.lastrowid

    def alerts(self) -> list[Alert]:
        with self._c() as c:
            rows = c.execute("SELECT id,kind,market,symbol,params,armed,last_fired,state "
                             "FROM alerts ORDER BY id").fetchall()
        return [Alert(r[0], r[1], r[2], r[3], json.loads(r[4]), bool(r[5]), r[6], r[7])
                for r in rows]

    def save_state(self, a: Alert):
        with self._c() as c:
            c.execute("UPDATE alerts SET armed=?, last_fired=?, state=? WHERE id=?",
                      (int(a.armed), a.last_fired, a.state, a.id))

    def delete_alert(self, alert_id: int) -> bool:
        with self._c() as c:
            return c.execute("DELETE FROM alerts WHERE id=?", (alert_id,)).rowcount > 0

    def delete_all_alerts(self) -> int:
        with self._c() as c:
            return c.execute("DELETE FROM alerts").rowcount

    # --- pozisyonlar ---
    def add_position(self, p: "Position") -> int:
        with self._c() as c:
            return c.execute(
                "INSERT INTO positions(market,symbol,entry,initial_stop,stop,high_close,last_day,opened,partial,kind)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (p.market, p.symbol, p.entry, p.initial_stop, p.stop, p.high_close, p.last_day,
                 p.opened or time.time(), int(p.partial), p.kind)).lastrowid

    def positions(self) -> list["Position"]:
        with self._c() as c:
            rows = c.execute("SELECT id,market,symbol,entry,initial_stop,stop,high_close,last_day,"
                             "alerted,last_sync,partial,partial_done,opened,kind,days FROM positions ORDER BY id").fetchall()
        return [Position(*r[:8], bool(r[8]), r[9], bool(r[10]), bool(r[11]), r[12] or 0.0, r[13] or "geri", r[14] or 0)
                for r in rows]

    def save_position(self, p: "Position"):
        with self._c() as c:
            c.execute("UPDATE positions SET stop=?, high_close=?, last_day=?, alerted=?, last_sync=?, partial_done=?,"
                      " days=? WHERE id=?", (p.stop, p.high_close, p.last_day, int(p.alerted), p.last_sync,
                                             int(p.partial_done), p.days, p.id))

    def delete_position(self, pid: int) -> "Position | None":
        p = next((x for x in self.positions() if x.id == pid), None)
        if p:
            with self._c() as c:
                c.execute("DELETE FROM positions WHERE id=?", (pid,))
        return p

    # --- takip listesi ---
    def watch(self, market, symbol):
        with self._c() as c:
            c.execute("INSERT OR IGNORE INTO watchlist VALUES(?,?)", (market, symbol))

    def unwatch(self, market, symbol) -> bool:
        with self._c() as c:
            return c.execute("DELETE FROM watchlist WHERE market=? AND symbol=?",
                             (market, symbol)).rowcount > 0

    def watchlist(self) -> list[tuple[str, str]]:
        with self._c() as c:
            return c.execute("SELECT market, symbol FROM watchlist ORDER BY market, symbol").fetchall()

    # --- ayarlar ---
    def get(self, key, default=None):
        with self._c() as c:
            r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r[0] if r else default

    def set(self, key, value):
        with self._c() as c:
            if value is None:
                c.execute("DELETE FROM settings WHERE key=?", (key,))
            else:
                c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, value))
