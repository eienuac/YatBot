"""Simülasyon (kağıt üzerinde işlem): sanal bakiye ile botun sinyallerini otomatik alıp satar.

Portföy backtesti bu simülasyonun işlem motorunu kullanır.
- Giriş: her gün mumlar kapanınca (BIST ~18:30, kripto 03:00) tarama. Sinyal ancak kapanıştan sonra görülür:
  BIST'te o saatte borsa kapalıdır → alım EMRİ verilir, ertesi işlem gününün AÇILIŞINDAN (10:00) doldurulur;
  açılış stopun altındaysa alınmaz. Kripto 7/24 açık: kapanıştan hemen sonra güncel fiyattan (= yeni günün açılışı).
- Boyut: risk %1 (stop olursa bakiyenin %1'i), en fazla bakiyenin 1/5'i, en fazla 5 pozisyon.
- Çıkış: güncel fiyat stopa gelince satılır; stop her gün kapanıştan sonra iz süren kuralla yükselir;
  en fazla N işlem günü sonra kapanışta satılır.
- Maliyet: alış ve satış için piyasa bazında yapılandırılır."""
import json
from bisect import bisect_right
from heapq import heappop, heappush
from itertools import count
import os
import logging
import time
from datetime import datetime
from math import isfinite

import positions as pz
import scanner
import strategy
from data import display, fmt
from indicators import atr_series

log = logging.getLogger(__name__)

KEY = "sim"
FEE = 0.001   # eski sabit (geri uyumluluk); gerçek oran piyasaya göre: fee()
FEES = {"bist": float(os.environ.get("SIM_KOMISYON_BIST", "0.0005")),     # Midas BIST komisyonsuz; alış-satış farkı/kayma payı
        "crypto": float(os.environ.get("SIM_KOMISYON_KRIPTO", "0.001"))}  # Binance spot %0.1


def fee(market):
    """İşlem başına (alış veya satış) maliyet oranı."""
    return FEES.get(market, FEE)
SLOTS = 5
RISK = 0.01
HEAVY_EVERY = 600           # günlük kontroller/tarama en fazla 10 dakikada bir
MODES = {
    "uzun": {"label": "Uzun/orta vade (kırılım + /alim geri çekilme)", "trail": strategy.TRAIL_ATR,
             "hold": strategy.MAX_HOLD},
    "kisa": {"label": "Kısa vade (20 günlük zirve + hacim)", "trail": strategy.SHORT_TRAIL_ATR,
             "hold": strategy.SHORT_MAX_HOLD},
}
MARKETS = {"hepsi": ("bist", "crypto"), "bist": ("bist",), "kripto": ("crypto",)}
BENCH = {"bist": "XU100.IS", "crypto": "BTCUSDT"}


# ---------------------------------------------------------------- durum (birden fazla simülasyon)
IDX = "sims"          # simülasyon kimlikleri (JSON liste)
PREFIX = "sim:"       # her simülasyon kendi ayar anahtarında: sim:<kimlik>
MAX_SIMS = 4
HEARTBEAT = "sim_heartbeat"


def _migrate(store):
    """Eski tek simülasyon (anahtar 'sim') → yeni çoklu yapı."""
    old = store.get(KEY)
    if not old:
        return
    s = json.loads(old)
    sid = s.get("id") or s.get("mode", "uzun")
    s["id"] = sid
    store.set(PREFIX + sid, json.dumps(s, ensure_ascii=False))
    ids_ = json.loads(store.get(IDX) or "[]")
    if sid not in ids_:
        store.set(IDX, json.dumps(ids_ + [sid]))
    store.set(KEY, None)


def ids(store):
    _migrate(store)
    return [i for i in json.loads(store.get(IDX) or "[]") if store.get(PREFIX + i)]


def load_all(store):
    out = []
    for i in ids(store):
        v = store.get(PREFIX + i)
        if v:
            out.append(json.loads(v))
    return out


def load(store, sid=None):
    """sid verilirse o simülasyon; verilmezse tek simülasyon varsa o, yoksa/birden fazlaysa None."""
    if sid is None:
        all_ = load_all(store)
        return all_[0] if len(all_) == 1 else None
    _migrate(store)
    v = store.get(PREFIX + sid)
    return json.loads(v) if v else None


def save(store, s, must_exist=False):
    """must_exist: tur sırasında kullanıcı simülasyonu sildiyse geri yazma."""
    key = PREFIX + s["id"]
    if must_exist and store.get(key) is None:
        return
    store.set(key, json.dumps(s, ensure_ascii=False))
    ids_ = json.loads(store.get(IDX) or "[]")
    if s["id"] not in ids_:
        store.set(IDX, json.dumps(ids_ + [s["id"]]))


def delete(store, sid):
    store.set(PREFIX + sid, None)
    store.set(IDX, json.dumps([i for i in json.loads(store.get(IDX) or "[]") if i != sid]))


def resolve(store, text):
    """'kisa', 'kısa', '2' (sıra no) veya kimliğin başı → kimlik; bulunamazsa None."""
    t = (text or "").strip().lower().replace("ı", "i").replace("ş", "s").replace("ü", "u")
    all_ = ids(store)
    if t.isdigit() and 1 <= int(t) <= len(all_):
        return all_[int(t) - 1]
    if t in all_:
        return t
    m = [i for i in all_ if i.startswith(t)]
    return m[0] if len(m) == 1 else None


def label(s):
    return f"{s['id']} · {MODES[s['mode']]['label'].split(' (')[0]} · {s['market']}"


def currency(s):
    return "$" if s["market"] == "kripto" else "₺"


FX_SOURCES = (("bist", "USDTRY=X"), ("crypto", "USDTTRY"))
FX_MAX_AGE = 7 * 86400


def _needs_fx(s):
    return s["market"] == "hepsi"


def _factor(s, market, fx=None):
    """Sembol fiyatını hesap para birimine çevirir."""
    if market != "crypto" or not _needs_fx(s):
        return 1.0
    return s.get("fx", 0.0) if fx is None else fx


def _update_fx(s, data, now):
    if not _needs_fx(s) or (now - s.get("fx_ts", 0) < HEAVY_EVERY and s.get("fx")):
        return
    for market, sym in FX_SOURCES:
        try:
            fx = float(data.price(market, sym))
            if fx > 0 and isfinite(fx):
                s["fx"], s["fx_ts"] = fx, now
                return
        except Exception as e:
            log.warning("Dolar kuru alınamadı (%s): %s", sym, e)


def equity(s, fx=None):
    positions = sum(p["qty"] * p["last"] * _factor(s, p["market"], fx) for p in s["positions"].values())
    unsettled = sum(sale["net_quote"] for sale in s.get("pending_fx", []))
    return s["cash"] + positions + unsettled * _factor(s, "crypto", fx)


# ---------------------------------------------------------------- başlat / durdur
def start(store, data, cash, mode, market, now=None, name=None):
    now = time.time() if now is None else now
    if len(ids(store)) >= MAX_SIMS:
        raise ValueError(f"En fazla {MAX_SIMS} simülasyon açılabilir. Birini silmek için: /sim sifirla AD")
    if mode not in MODES:
        raise ValueError("Mod 'uzun' veya 'kisa' olmalı.")
    if market not in MARKETS:
        raise ValueError("Piyasa 'hepsi', 'bist' veya 'kripto' olmalı.")
    if not 1000 <= cash <= 100_000_000:
        raise ValueError("Bakiye 1.000 ile 100.000.000 arasında olmalı.")
    existing = set(ids(store))
    base = (name or (mode if market == "hepsi" else f"{mode}-{market}")).strip().lower()
    if not base.replace("-", "").isalnum() or len(base) > 20:
        raise ValueError("Simülasyon adı sadece harf, rakam ve '-' olabilir (en fazla 20 karakter).")
    sid, k = base, 2
    while sid in existing:
        sid, k = f"{base}-{k}", k + 1
    s = {"id": sid, "active": True, "mode": mode, "market": market, "start_cash": cash, "cash": cash, "started": now,
         "started_str": datetime.fromtimestamp(now, pz.TZ).strftime("%d.%m.%Y %H:%M"), "last_scan": {}, "last_heavy": 0,
         "positions": {}, "trades": [], "bench_start": {}}
    for m in MARKETS[market]:
        try:
            s["bench_start"][m] = float(data.price(m, BENCH[m]))
        except Exception:
            pass
    _update_fx(s, data, now)
    save(store, s)
    return s


# ---------------------------------------------------------------- alım / satım
def _sell(s, sym, price, reason, when, out, now=None, fx=None):
    """Tarihsel kur eksikse USDT tahsilatını kur gelene kadar ayrı tutar."""
    now = when if now is None else now
    p = s["positions"].pop(sym)
    gross = p["qty"] * price
    commission = gross * fee(p["market"])
    sale = {"symbol": display(sym), "market": p["market"], "kind": p["kind"], "trigger": p.get("trigger"),
            "entry": p["entry"], "exit": price, "qty": p["qty"], "opened": p["opened_str"],
            "closed": _ts(when), "closed_ts": when, "days": p["days"], "reason": reason,
            "late": now - when >= LATE, "late_open": p.get("late", False), "entry_fx": p.get("entry_fx"),
            "cost": p["cost"], "net_quote": gross - commission, "commission": commission}
    factor = _factor(s, p["market"], fx)
    if not factor:
        s.setdefault("pending_fx", []).append(sale)
        out.append((when, f"🧪 SİM SAT · {sale['symbol']} {fmt(price)} · {reason}\n"
                          "Tarihsel kur eksik; satış tutarı USDT olarak kur bekliyor."))
        return
    _settle_sale(s, sale, factor, out, fx)


def _settle_sale(s, sale, factor, out, fx):
    t = dict(sale)
    proceeds = t.pop("net_quote") * factor
    cost = t.pop("cost")
    s["cash"] += proceeds
    s["fees_paid"] = s.get("fees_paid", 0.0) + t.pop("commission") * factor
    pnl = proceeds - cost
    t.update(pnl=pnl, ret=pnl / cost, exit_fx=factor if _needs_fx(s) and t["market"] == "crypto" else None)
    s["trades"].append(t)
    when = t["closed_ts"]
    prefix = f"⏪ {_ts(when)} · " if t["late"] else ""
    u = currency(s)
    out.append((when, f"{prefix}🧪 SİM SAT · {t['symbol']} {fmt(t['exit'])} · {t['reason']}\n"
                      f"%{t['ret'] * 100:+.1f} ({pnl:+,.0f}{u}) · {t['days']} gün\nBakiye: {equity(s, fx):,.0f}{u}"))


def _buy(s, cand, price, when, out, now=None, fx=None):
    """when: alışın gerçekleştiği an (BIST: ertesi gün açılışı · kripto: kapanıştan hemen sonra). out: [(an, mesaj)]."""
    now = when if now is None else now
    late = now - when >= LATE
    market, sym, kind, stop = cand["market"], cand["symbol"], cand["kind"], cand["stop"]
    if price <= stop:
        return
    f = _factor(s, market, fx)
    if not f:
        s["fx_skipped_buys"] = s.get("fx_skipped_buys", 0) + 1
        out.append((when, f"🧪 SİM · {display(sym)} alınmadı: işlem anının kuru bulunamadı."))
        return
    eq = equity(s, fx)
    risk_pct = (price - stop) / price
    budget = min(eq / SLOTS, eq * RISK / risk_pct, s["cash"] / (1 + fee(market)))
    if budget < max(100.0, eq * 0.01):
        return
    qty = budget / (price * f)
    if market == "bist":
        qty = float(int(qty))          # BIST'te kesirli hisse yok: tam lot
        if qty < 1:
            return
        budget = qty * price
    cost = qty * price * f * (1 + fee(market))
    s["cash"] -= cost
    s["fees_paid"] = s.get("fees_paid", 0.0) + qty * price * f * fee(market)
    trigger = cand.get("trigger", "daily") if kind == "kirilim" else None
    s["positions"][sym] = {"market": market, "kind": kind, "trigger": trigger,
                           "entry": price, "qty": qty, "cost": cost,
                           "entry_fx": f if market == "crypto" and _needs_fx(s) else None,
                           "stop": stop, "stop0": stop, "hi": price, "last": price, "days": 0,
                           "last_day": cand["day"], "opened": when, "opened_str": _ts(when), "late": late}
    u = currency(s)
    name = {"geri": "📉 geri çekilme", "kisa": "⚡ kısa vade"}.get(kind)
    if kind == "kirilim":
        name = "🚀 gün içi zirve kırılımı" if trigger == "intraday" else "🚀 günlük hacimli kırılım"
    lot = f"{qty:,.0f} lot · " if market == "bist" else ""
    how = f" · {cand['how']}" if cand.get("how") else ""
    out.append((when, f"{'⏪ ' + _ts(when) + ' · ' if late else ''}🧪 SİM AL · {display(sym)} {fmt(price)} · {name}{how}\n"
                      f"{lot}Tutar {budget:,.0f}{u} · stop {fmt(stop)} (%{(stop / price - 1) * 100:+.1f})"))


# ---------------------------------------------------------------- zaman yardımcıları
REPLAY_MAX_DAYS = 60   # bot bundan uzun kapalı kaldıysa en fazla son 60 gün oynatılır
LATE = 1800            # olaydan bu kadar sonra işlendiyse "bot kapalıyken" sayılır


def closed_index_at(market, c, at):
    """'at' anında kapanmış ve verisi kesinleşmiş son günlük mumun indeksi (geçmiş an için de çalışır), yoksa -1."""
    return bisect_right(range(len(c["t"])), at, key=lambda j: avail_ts(market, c, j)) - 1


def close_ts(market, c, j):
    """j. günlük mumun kapanış anı. BIST: o gün 18:00. Kripto: mum açılışı + 24 saat (03:00 TR)."""
    if market == "crypto":
        return c["t"][j] + 86400
    d = datetime.fromtimestamp(c["t"][j], pz.TZ)
    return d.replace(hour=18, minute=0, second=0, microsecond=0).timestamp()


def avail_ts(market, c, j):
    """Mumun kesinleştiği an: BIST verisi ~15 dk gecikmeli olduğu için 18:30; kripto kapanışta."""
    if market == "crypto":
        return close_ts(market, c, j)
    d = datetime.fromtimestamp(c["t"][j], pz.TZ)
    return d.replace(hour=pz.BIST_CLOSE[0], minute=pz.BIST_CLOSE[1], second=0, microsecond=0).timestamp()


def _ts(x):
    return datetime.fromtimestamp(x, pz.TZ).strftime("%d.%m %H:%M")


class _Memo:
    """Bir tur boyunca aynı veriyi tekrar indirmemek için."""
    def __init__(self, data, hourly_limit=None):
        self.data, self.c = data, {}
        self.hourly_limit = hourly_limit
        self.scan_frames = {}
        self.fx_history = None
        self.hours_by_day = {}
        self.daily_atr = {}

    def hours(self, market, sym, day):
        if (market, sym) not in self.hours_by_day:
            try:
                n = self.hourly_limit or (1600 if market == "crypto" else 1000)
                c = self.candles(market, sym, "1h", n)
            except Exception:
                c = {"t": []}
            by_day = {}
            for i in sorted(range(len(c["t"])), key=c["t"].__getitem__):
                by_day.setdefault(pz.day_of(c["t"][i]), []).append(i)
            self.hours_by_day[market, sym] = c, by_day
        c, by_day = self.hours_by_day[market, sym]
        return c, by_day.get(day, [])

    def atr(self, market, sym, c):
        if (market, sym) not in self.daily_atr:
            self.daily_atr[market, sym] = atr_series(c["h"], c["l"], c["c"])
        return self.daily_atr[market, sym]

    def fx_at(self, when):
        """İşlem anında bilinen son günlük kur açılışı; tatilde son mevcut kur."""
        if self.fx_history is None:
            ticks = {}
            for market, sym in FX_SOURCES:
                try:
                    c = self.candles(market, sym, "1d", 1000)
                except Exception:
                    continue
                for ts, op in zip(c["t"], c["o"]):
                    if op and op > 0 and isfinite(op):
                        ticks[ts] = op
            self.fx_history = sorted(ticks), ticks
        times, ticks = self.fx_history
        i = bisect_right(times, when) - 1
        return ticks[times[i]] if i >= 0 and when - times[i] <= FX_MAX_AGE else 0.0

    def candles(self, market, sym, interval, n):
        k = (market, sym, interval)
        if k not in self.c:   # aynı sembol farklı uzunlukta istenirse kısa kalmasın: günlükte hep 200
            self.c[k] = self.data.candles(market, sym, interval, max(n, 200) if interval == "1d" else n)
        return self.c[k]


# ---------------------------------------------------------------- tarama
def _scan_inputs(data, market, store, memo):
    key = ("_scan_items", market)
    if key in memo.c:
        return memo.c[key]
    if market == "bist":
        syms = {s + ".IS" for s in scanner.BIST_UNIVERSE}
        if store:
            syms.update(s for m, s in store.watchlist() if m == "bist")
        got = scanner.bist_batch(sorted(syms | {BENCH[market]}))
        bench = got.pop(BENCH[market], None)
        items = sorted(got.items())
    else:
        syms = scanner.crypto_universe(data)
        items = [(s, c) for s, c in (scanner._crypto_one(data, x) for x in syms) if c]
        bench = None
    memo.c[key] = items, bench
    return items, bench


def _scan_frames(data, market, at, store, memo):
    cached = memo.scan_frames.get(market)
    if cached and cached[0] == at:
        return cached[1]
    items, bench = _scan_inputs(data, market, store, memo)
    if bench:
        n = closed_index_at(market, bench, at) + 1
        bench = {key: v[max(0, n - scanner.LOOKBACK):n] for key, v in bench.items()}
    frames = []
    for sym, c in items:
        k = closed_index_at(market, c, at)
        if k <= strategy.WARMUP:
            continue
        n = k + 1
        bars = {key: v[max(0, n - scanner.LOOKBACK):n] for key, v in c.items()}
        opened = c["o"][n] if market == "crypto" and n < len(c["t"]) and c["t"][n] <= at else None
        frames.append((sym, strategy.Prepared(bars, bench, market_filter=(market == "bist")), opened))
    memo.scan_frames[market] = at, frames
    return frames


def scan_market(data, market, mode, now, store=None, memo=None, intraday_breakout=False):
    """Kapanış sinyallerini, stopu fiyata en yakın adaydan başlayarak döner."""
    memo = memo if memo is not None else _Memo(data)
    out = []
    for sym, P, opened in _scan_frames(data, market, now, store, memo):
        i = len(P.c["c"]) - 1
        day, price = pz.day_of(P.c["t"][i]), P.c["c"][i]
        if mode == "kisa":
            short = strategy.short_at(P, i)
            kind, stop = "kisa", short.stop if short.ok else None
        else:
            daily = strategy.breakout_at(P, i) if not intraday_breakout else None
            if daily and daily.ok:
                kind, stop = "kirilim", daily.stop
            else:
                setup = strategy.setup_at(P, i)
                kind, stop = "geri", setup.stop if setup.verdict == "uygun" else None
        if stop is not None:
            out.append({"market": market, "symbol": sym, "kind": kind, "stop": stop, "day": day,
                        "price": price, "next_open": opened, "risk": (price - stop) / price})
    return sorted(out, key=lambda x: x["risk"])


# ---------------------------------------------------------------- ana döngü
def _pending(s, memo, now):
    """Henüz işlenmemiş kapanmış günler, zaman sırasıyla: [(tarama anı, market, gün)].
    Bot açıkken genelde piyasa başına 1 gün; kapalı kaldıysa aradaki bütün günler."""
    ev = []
    for m in MARKETS[s["market"]]:
        try:
            c = memo.candles(m, BENCH[m], "1d", REPLAY_MAX_DAYS + 10)
        except Exception as e:
            log.warning("Sim: %s günleri alınamadı: %s", m, e)
            continue
        if not c["c"]:
            log.warning("Sim: %s verisi gelmedi (Yahoo/Binance erişimi?)", BENCH[m])
            continue
        k = closed_index_at(m, c, now)
        if k < 0:
            continue
        last = s["last_scan"].get(m)
        js = [k] if last is None else [j for j in range(max(0, k - REPLAY_MAX_DAYS), k + 1)
                                       if pz.day_of(c["t"][j]) > last]
        for j in js:
            # yeni simülasyon başlamadan önceki kapanışı geriye dönük alma: ilk tarama başlatma anında sayılır
            ev.append((max(avail_ts(m, c, j), s.get("started", 0)), m, pz.day_of(c["t"][j])))
    return sorted(ev)


def _hour_scale(memo, market, sym, c, j):
    if j == 0 or market != "bist":
        return 1.0
    h, prev = memo.hours(market, sym, pz.day_of(c["t"][j - 1]))
    scale = c["c"][j - 1] / h["c"][prev[-1]] if prev and h["c"][prev[-1]] else 1.0
    return scale if abs(scale - 1) >= 0.10 else 1.0


def _stop_hit(memo, market, sym, c, j, stop, opened):
    """Saatlik stopu bulur. Zamanı bilinmeyen günlük dip kapanışta işlenir."""
    day_t = c["t"][j]
    start = _open_ts(c, j) if market == "bist" else day_t
    if opened <= start and c["o"][j] <= stop:
        return start, c["o"][j], ""
    lo_t = max(start, opened)
    day_close = close_ts(market, c, j)
    h, ks = _hours_for_bar(memo, market, sym, c, j)
    if ks:
        scale = _hour_scale(memo, market, sym, c, j)
        after = [k for k in ks if lo_t < h["t"][k] + 3600]
        for k in after:
            t = h["t"][k]
            if h["l"][k] * scale <= stop:
                return max(t, lo_t), min(stop, h["o"][k] * scale) if t >= lo_t else stop, ""
        if market == "bist" and c["c"][j] <= stop and day_close > opened:
            return day_close, c["c"][j], " (kapanış seansında)"
        if after:
            kmin = min(after, key=lambda k: h["l"][k])
            if h["l"][kmin] * scale <= c["l"][j] * 1.005:
                return max(h["t"][kmin], lo_t), stop, ""
    if opened > start:
        return None  # Günlük dip alıştan önce gerçekleşmiş olabilir.
    return day_close, stop, " (gün içi, saat bilinmiyor)"


HOURLY_TRAIL_MODES = {"kisa"}  # BIST kısa vade iz stopu saatlik güncellenir.


def _hours_for_bar(memo, market, sym, c, j):
    t = c["t"][j]
    h, ks = memo.hours(market, sym, pz.day_of(t))
    if market == "crypto":
        _, last = memo.hours(market, sym, pz.day_of(t + 86399))
        ks = sorted(set(ks + last), key=h["t"].__getitem__)
        ks = [k for k in ks if t <= h["t"][k] < t + 86400]
    return h, ks


def _hourly_position(memo, sym, p, c, atr, j, upto, cfg, add, mark, trailing):
    """Tamamlanan saatleri işler. True satış, None saatlik veri eksikliği."""
    m = p["market"]
    h, ks = _hours_for_bar(memo, m, sym, c, j)
    if not ks:
        return None
    cursor = "hbar" if trailing else "hchk"
    a = atr[j - 1] if j > 0 else None
    scale = _hour_scale(memo, m, sym, c, j)
    opened = p.get("opened", 0)
    for k in ks:
        t = h["t"][k]
        end = min(t + 3600, close_ts(m, c, j))
        available = end + (OPEN_DELAY if m == "bist" else 0)
        if t <= p.get(cursor, 0) or available > upto or end <= opened:
            continue
        lo, cl, op = h["l"][k] * scale, h["c"][k] * scale, h["o"][k] * scale
        if lo <= p["stop"]:
            reason = "stop" if p["stop"] <= p["stop0"] else "iz stop"
            when = max(t, opened, _open_ts(c, j) if m == "bist" else 0)
            price = min(p["stop"], op) if t >= opened else p["stop"]
            add(when, "sell", (sym, price, reason + (" (saatlik)" if trailing else "")))
            return True
        if trailing:
            p["hi"] = max(p["hi"], cl)
            if a:
                p["stop"] = max(p["stop"], p["hi"] - cfg["trail"] * a)
        p[cursor], p["last"] = t, cl
        mark(available)
    return False


def _position_events(sym, position, memo, upto, cfg, hourly, add):
    """Bir pozisyonun stop ve değer değişimlerini ortak işlem kuyruğuna ekler."""
    p = position.copy()
    m = p["market"]
    try:
        c = memo.candles(m, sym, "1d", 200)
    except Exception:
        return
    atr = memo.atr(m, sym, c)

    def mark(when):
        add(when, "mark", (sym, p.copy()))

    k = closed_index_at(m, c, upto)
    for j in range(k + 1):
        day = pz.day_of(c["t"][j])
        if day <= p["last_day"]:
            continue
        hr = _hourly_position(memo, sym, p, c, atr, j, upto, cfg, add, mark, hourly) if hourly else None
        if hr:
            return
        if hr is None:
            hit = _stop_hit(memo, m, sym, c, j, p["stop"], p.get("opened", 0)) if c["l"][j] <= p["stop"] else None
            if hit:
                when, px, note = hit
                reason = "stop" if p["stop"] <= p["stop0"] else "iz stop"
                add(when, "sell", (sym, px, reason + note))
                return
            p["hi"] = max(p["hi"], c["c"][j])
            if atr[j]:
                p["stop"] = max(p["stop"], p["hi"] - cfg["trail"] * atr[j])
        p["days"] += 1
        p["last_day"], p["last"] = day, c["c"][j]
        if p["days"] >= cfg["hold"]:
            when = close_ts(m, c, j)
            # Sayaç çıkışla birlikte uygulanır; bitiş anına günlük markayı taşımayız.
            add(when, "sell", (sym, c["c"][j], f"{cfg['hold']} gün doldu", p["days"]))
            return
        mark(avail_ts(m, c, j))
    if k + 1 < len(c["t"]):
        start = _open_ts(c, k + 1) if m == "bist" else c["t"][k + 1]
        if start <= upto:
            _hourly_position(memo, sym, p, c, atr, k + 1, upto, cfg, add, mark, hourly)


OPEN_DELAY = 900       # BIST açılış fiyatı ~15 dk gecikmeli gelir
ORDER_MAX_DAYS = 7     # bu kadar günde dolmayan emir (işlem durdurma vb.) iptal edilir


def _open_ts(c, j):
    """BIST'te j. günün açılış anı (10:00)."""
    return datetime.fromtimestamp(c["t"][j], pz.TZ).replace(hour=10, minute=0, second=0, microsecond=0).timestamp()


def _place_order(s, cand, at, out):
    """BIST sinyali: borsa kapalı, ertesi işlem günü açılışında alınmak üzere emir."""
    s.setdefault("orders", []).append({**cand, "placed": at})
    name = {"kirilim": "🚀 kırılım", "geri": "📉 geri çekilme", "kisa": "⚡ kısa vade"}[cand["kind"]]
    sig = f" · sinyal kapanışı {fmt(cand['price'])}" if cand.get("price") else ""
    out.append((at, f"🧪 SİM EMİR · {display(cand['symbol'])} · {name}{sig}\n"
                    f"Borsa kapalı: bir sonraki işlem günü açılışında alınacak (stop {fmt(cand['stop'])}; "
                    "açılış stopun altındaysa alınmaz)"))


def _order_events(s, memo, upto, add, out):
    """Açılışı belli emirleri işlem kuyruğuna ekler."""
    keep = []
    for order in s.get("orders", []):
        try:
            c = memo.candles(order["market"], order["symbol"], "1d", 200)
        except Exception:
            c = {"t": []}
        j = next((k for k, t in enumerate(c["t"]) if pz.day_of(t) > order["day"]), None)
        when = _open_ts(c, j) if j is not None else None
        if when is not None and when + OPEN_DELAY <= upto and when <= order["placed"] + ORDER_MAX_DAYS * 86400:
            price = c["o"][j]
            if when >= s.get("resume_at", 0):
                if price and price > order["stop"]:
                    add(when, "buy", (order, price))
                else:
                    out.append((when, f"🧪 SİM · {display(order['symbol'])} alınmadı: "
                                      f"açılış {fmt(price)} stopun ({fmt(order['stop'])}) altında"))
        elif upto - order["placed"] > ORDER_MAX_DAYS * 86400:
            out.append((order["placed"] + ORDER_MAX_DAYS * 86400,
                        f"🧪 SİM · {display(order['symbol'])} emri {ORDER_MAX_DAYS} günde dolmadı, iptal edildi"))
        else:
            keep.append(order)
    s["orders"] = keep


# ---------------------------------------------------------------- gün içi kırılım (BIST)
WATCH_NEAR = 0.90       # zirveye en fazla %10 uzaktaki hisseler izlenir
SESSION = ((10, 15), (18, 0))   # BIST seansı (veri ~15 dk gecikmeli)


def build_watch(memo, at, day, store):
    """Son BIST kapanışında yükselen trendde ve 55 günlük zirveye yakın hisseler."""
    out = []
    for sym, P, _ in _scan_frames(memo.data, "bist", at, store, memo):
        c = P.c
        i = len(c["c"]) - 1
        if pz.day_of(c["t"][i]) != day or strategy.regime_at(P, i) != "yukselen" or not P.atr[i]:
            continue
        level = max(c["h"][-strategy.BO_LOOKBACK:])
        if c["c"][i] < WATCH_NEAR * level:
            continue
        out.append({"market": "bist", "symbol": sym, "kind": "kirilim", "after": day,
                    "level": level, "atr": P.atr[i], "close": c["c"][i]})
    return sorted(out, key=lambda w: w["close"] / w["level"], reverse=True)


def _in_session(ts):
    t = datetime.fromtimestamp(ts, pz.TZ)
    return t.weekday() < 5 and SESSION[0] <= (t.hour, t.minute) <= SESSION[1]


def _watch_entry(w, price):
    return {"market": "bist", "symbol": w["symbol"], "kind": "kirilim", "trigger": "intraday",
            "day": w["after"], "how": f"izlenen zirve {fmt(w['level'])} geçildi",
            "stop": price - strategy.BO_STOP_ATR * w["atr"]}, price


def _watch_events(s, memo, upto, add):
    """İlk saatlik kapanışla tetiklenen kırılımları kuyruğa ekler."""
    keep = []
    for w in s.get("watch", []):
        sym = w["symbol"]
        try:
            c = memo.candles("bist", sym, "1d", 200)
        except Exception:
            c = {"t": []}
        j = next((k for k, t in enumerate(c["t"]) if pz.day_of(t) > w["after"]), None)
        if j is None or _open_ts(c, j) > upto:
            keep.append(w)
            continue
        day_close = close_ts("bist", c, j)
        h, ks = _hours_for_bar(memo, "bist", sym, c, j)
        scale = _hour_scale(memo, "bist", sym, c, j)
        crossed = None
        for k in ks:
            end = min(h["t"][k] + 3600, day_close)
            if end + OPEN_DELAY > upto:
                break
            price = h["c"][k] * scale
            if end >= s.get("resume_at", 0) and price > w["level"]:
                crossed = end, price
                break
        if crossed:
            add(crossed[0], "buy", _watch_entry(w, crossed[1]))
        elif upto < day_close + OPEN_DELAY:
            keep.append(w)
    s["watch"] = keep


def _fx_for(s, memo, when, now, historical):
    if _needs_fx(s) and (historical or now - when >= LATE or pz.day_of(when) != pz.day_of(now)):
        return memo.fx_at(when)
    return None  # Canlı işlemde hesabın son kotasyonu.


def _replay(s, memo, upto, now, out, historical):
    """Emirleri, kırılımları ve stopları aynı zaman sırasıyla portföye uygular."""
    queue, sequence = [], count()
    priority = {"mark": 0, "sell": 1, "buy": 2}
    cfg = MODES[s["mode"]]

    def add(when, kind, value):
        heappush(queue, (when, priority[kind], next(sequence), kind, value))

    def project(sym):
        p = s["positions"][sym]
        hourly = p["market"] == "bist" and s["mode"] in HOURLY_TRAIL_MODES
        _position_events(sym, p, memo, upto, cfg, hourly, add)

    for sym in s["positions"]:
        project(sym)
    _order_events(s, memo, upto, add, out)
    _watch_events(s, memo, upto, add)
    while queue:
        when, _, _, kind, value = heappop(queue)
        if kind == "mark":
            sym, next_position = value
            p = s["positions"].get(sym)
            if p is not None and p["opened"] == next_position["opened"]:
                s["positions"][sym] = next_position
        elif kind == "sell":
            sym, price, reason, *days = value
            if days:
                s["positions"][sym]["days"] = days[0]
            _sell(s, sym, price, reason, when, out, now, _fx_for(s, memo, when, now, historical))
        else:
            cand, price = value
            sym = cand["symbol"]
            if len(s["positions"]) < SLOTS and sym not in s["positions"]:
                _buy(s, cand, price, when, out, now, _fx_for(s, memo, when, now, historical))
                if sym in s["positions"]:
                    project(sym)


def _live_quotes(s, data, now, out):
    """Anlık stoplar, aynı turdaki yeni anlık kırılımlardan önce uygulanır."""
    for sym, p in list(s["positions"].items()):
        try:
            price = float(data.price(p["market"], sym))
        except Exception:
            continue
        p["last"] = price
        if price <= p["stop"]:
            reason = "stop" if p["stop"] <= p["stop0"] else "iz stop"
            _sell(s, sym, price, reason, now, out)

    if not _in_session(now):
        return
    keep = []
    for w in s.get("watch", []):
        sym = w["symbol"]
        if sym in s["positions"]:
            continue
        if pz.day_of(now) > w["after"] and len(s["positions"]) < SLOTS:
            try:
                price = float(data.price("bist", sym))
            except Exception:
                price = None
            if price and price > w["level"]:
                cand, price = _watch_entry(w, price)
                _buy(s, cand, price, now, out)
                continue
        keep.append(w)
    s["watch"] = keep


def tick(store, data, now=None, scan_fn=None, sid=None):
    """Botun her kontrol turunda çağrılır: çalışan bütün simülasyonları ilerletir, bildirim mesajlarını döner.
    Veriler simülasyonlar arasında paylaşılır (aynı tarama iki kez indirilmez)."""
    now = time.time() if now is None else now
    sims = [x for x in ([load(store, sid)] if sid else load_all(store)) if x and x["active"]]
    many = len(ids(store)) > 1
    memo = _Memo(data)
    msgs = []
    for s in sims:
        try:
            m = _tick_one(store, data, s, now, scan_fn, memo)
        except Exception:
            log.exception("Simülasyon turu hatası (%s)", s.get("id"))
            continue
        msgs += [f"[{s['id']}] {x}" if many else x for x in m]
    store.set(HEARTBEAT, str(now))
    return msgs


UNIVERSE_VERSION = 2   # 2: kripto evreni 30 günlük ortalama hacim + tokenize hisseler hariç (Aralık 2026)


def _rescan_after_universe_fix(s, now):
    """Kripto evreni düzeltildi: eski (hatalı) listeyle taranmış kripto günleri bir kez, yeni listeyle yeniden taranır.
    Hatalı liste yüzünden kaçan sinyaller ilk sinyal günü fiyatından alınır ve bugüne kadar oynatılır.
    Simülasyonda açık olan ya da daha önce işlem görmüş semboller tekrar alınmaz."""
    if s.get("universe_v", 1) >= UNIVERSE_VERSION:
        return
    s["universe_v"] = UNIVERSE_VERSION
    if "crypto" not in MARKETS[s["market"]] or not s["last_scan"].get("crypto"):
        return
    first = datetime.fromtimestamp(s["started"], pz.TZ)
    # başlangıçta taranan ilk kripto günü = başlangıçtan önce kapanan gün (03:00 TR'de kapanır)
    from datetime import timedelta
    first_day = (first - timedelta(hours=3) - timedelta(days=1)).strftime("%Y-%m-%d")
    s["last_scan"]["crypto"] = (datetime.strptime(first_day, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    skip = set(s["positions"]) | {t["symbol"] + "USDT" for t in s["trades"] if t.get("market") == "crypto"}
    skip |= {sym for sym in s["positions"]}
    s["rescan"] = {"until": now, "skip": sorted(skip)}
    s["last_heavy"] = 0
    log.info("Sim %s: kripto evreni düzeltildi, %s sonrası yeniden taranıyor", s.get("id"), s["last_scan"]["crypto"])


def _process_window(s, memo, scans, now, out, store=None, scan_fn=None, historical=False):
    """Canlı telafi ve portföy backtesti aynı emir/sinyal/stop döngüsünü çalıştırır."""
    data = memo.data
    for at, market, day in scans:
        _replay(s, memo, at, now, out, historical)
        if at < s.get("resume_at", 0):
            s["last_scan"][market] = day
            continue
        try:
            intra = market == "bist" and s["mode"] == "uzun"
            if scan_fn is None:
                cands = scan_market(data, market, s["mode"], at, store, memo, intraday_breakout=intra)
                if intra:
                    s["watch"] = [w for w in build_watch(memo, at, day, store) if w["symbol"] not in s["positions"]]
            else:
                cands = scan_fn(data, market, s["mode"], at + 60, store)
        except Exception as e:
            if historical:
                raise
            log.warning("Sim taraması başarısız (%s %s): %s", market, day, e)
            break  # Sonraki kapanışlar, eksik kapanış yeniden denenene kadar bekler.
        s["last_scan"][market] = day
        rs = s.get("rescan")
        for original in cands:
            if scan_fn is None and original["day"] != day:
                continue
            orders = s.get("orders", [])
            if len(s["positions"]) + len(orders) >= SLOTS:
                break
            cand = {**original, "day": day}
            sym = cand["symbol"]
            if sym in s["positions"] or any(o["symbol"] == sym for o in orders):
                continue
            if rs and at < rs["until"] and sym in rs["skip"]:
                continue
            if market == "bist":
                _place_order(s, cand, at, out)
                continue
            past = historical or now - at >= LATE
            try:
                price = (cand.get("next_open") or cand.get("price")) if past else float(data.price(market, sym))
            except Exception:
                continue
            if price:
                _buy(s, cand, float(price), at, out, now, _fx_for(s, memo, at, now, historical))
    _replay(s, memo, now, now, out, historical)


def _tick_one(store, data, s, now, scan_fn, memo):
    out = []
    _update_fx(s, data, now)
    prev_tick = s.get("last_tick")
    _rescan_after_universe_fix(s, now)
    if now - s.get("last_heavy", 0) >= HEAVY_EVERY:
        s["last_heavy"] = now
        pending_fx = s.pop("pending_fx", [])
        for sale in pending_fx:
            fx = memo.fx_at(sale["closed_ts"])
            if fx:
                _settle_sale(s, sale, fx, out, fx)
            else:
                s.setdefault("pending_fx", []).append(sale)
        if pending_fx:
            s["trades"].sort(key=lambda t: t["closed_ts"])
        _process_window(s, memo, _pending(s, memo, now), now, out, store, scan_fn)
    _live_quotes(s, data, now, out)
    s["last_tick"] = now
    save(store, s, must_exist=True)

    out.sort(key=lambda event: event[0])
    live = [m for t, m in out if now - t < LATE]
    late = [(t, m) for t, m in out if now - t >= LATE]
    msgs = []
    if late:
        n_buy = sum("SİM AL" in m for _, m in late)
        n_sell = sum("SİM SAT" in m for _, m in late)
        since = _ts(prev_tick) if prev_tick else _ts(late[0][0])
        if (s.get("rescan") or {}).get("until") == now:
            head = (f"⏪ Kripto listesi düzeltildi (tokenize hisseler çıkarıldı, 30 günlük hacme göre seçim): simülasyonun "
                    f"başından bu yana kripto günleri yeniden tarandı: {n_buy} alım, {n_sell} satış.\n"
                    "Kaçan sinyaller ilk sinyal günü fiyatından alındı ve bugüne kadar grafiğe göre işlendi:\n\n")
        else:
            head = (f"⏪ Bot kapalıyken geçen süre işlendi ({since} → {_ts(now)}): {n_buy} alım, {n_sell} satış.\n"
                    "Bot açıkmış gibi oynatıldı; her işlem gerçekleştiği tarih ve saatle:\n\n")
        body = "\n\n".join(m for _, m in late)
        tail = f"\n\n💰 Güncel bakiye: {equity(s):,.0f}{currency(s)} · açık pozisyon {len(s['positions'])}/{SLOTS}"
        msgs.append(head + (body if len(body) < 3500 else body[:3450] + "\n… (devamı: /sim gecmis)") + tail)
    return msgs + live


# ---------------------------------------------------------------- çıkış planı (bilgi)
def exit_plan(s, sym, p, data):
    """Açık pozisyonun çıkış kuralı, rakamlarla. Sabit kâr hedefi YOK: iz süren stop fiyatla birlikte yükselir.
    lock: kapanış bu fiyatın üstüne çıkarsa stop girişin üstüne geçer (işlem artık zararla kapanamaz).
    locked: stop zaten girişin üstündeyse kilitlenen kâr yüzdesi. days_left: süre dolumuna kalan işlem günü."""
    cfg = MODES[s["mode"]]
    out = {"trail": cfg["trail"], "max_days": cfg["hold"], "days_left": max(0, cfg["hold"] - p["days"]),
           "lock": None, "locked": None}
    if p["stop"] >= p["entry"]:
        out["locked"] = (p["stop"] / p["entry"] - 1) * 100
        return out
    try:
        from data import closed_only
        c = closed_only(p["market"], data.candles(p["market"], sym, "1d", 60))
        atr = atr_series(c["h"], c["l"], c["c"])[-1]
        if atr:
            out["lock"] = p["entry"] + cfg["trail"] * atr
            out["lock_pct"] = (out["lock"] / p["entry"] - 1) * 100
            out["lock_hit"] = p["last"] >= out["lock"]   # fiyat şu an üstünde: gün kapanışında stop girişe çekilir
    except Exception:
        pass
    return out


def exit_line(s, sym, p, data):
    e = exit_plan(s, sym, p, data)
    if e["locked"] is not None:
        lock = f"🔒 kâr kilitli: stop girişin %{e['locked']:+.1f} üstünde"
    elif e["lock"] and e.get("lock_hit"):
        lock = f"✅ fiyat kâr kilidinin ({fmt(e['lock'])}) üstünde: bu üstte kapanırsa stop yükselir, kâr kilitlenir"
    elif e["lock"]:
        lock = f"🎯 kapanış {fmt(e['lock'])} (%{e['lock_pct']:+.1f}) üstüne çıkarsa stop girişe çekilir, kâr kilitlenir"
    else:
        lock = ""
    return f"   çıkış: fiyat {fmt(p['stop'])} altına inerse · en geç {e['days_left']} işlem günü sonra · {lock}"


# ---------------------------------------------------------------- raporlar
def status_text(store, data, now=None, sid=None):
    s = load(store, sid)
    if not s:
        return ("Simülasyon yok. Başlatmak için:\n/sim baslat 50000 uzun hepsi\n"
                "(bakiye · mod: uzun veya kisa · piyasa: hepsi, bist veya kripto)")
    now = time.time() if now is None else now
    u = currency(s)
    for sym, p in s["positions"].items():
        try:
            p["last"] = float(data.price(p["market"], sym))
        except Exception:
            pass
    eq = equity(s)
    days = (now - s["started"]) / 86400
    out = [f"🧪 Simülasyon [{s['id']}] · {'▶️ çalışıyor' if s['active'] else '⏸ durduruldu'}",
           f"{MODES[s['mode']]['label']} · piyasa: {s['market']} · başlangıç {s['started_str']} ({days:.1f} gün)", "",
           f"💰 Bakiye: {eq:,.0f}{u} (başlangıç {s['start_cash']:,.0f}{u}) · "
           f"%{(eq / s['start_cash'] - 1) * 100:+.2f} ({eq - s['start_cash']:+,.0f}{u})",
           f"Nakit: {s['cash']:,.0f}{u} · açık pozisyon: {len(s['positions'])}/{SLOTS}"]
    for m, b0 in s.get("bench_start", {}).items():
        try:
            b = float(data.price(m, BENCH[m]))
            out.append(f"Kıyas: {'BIST 100' if m == 'bist' else 'BTC'} aynı sürede %{(b / b0 - 1) * 100:+.2f}")
        except Exception:
            pass
    if s["positions"]:
        out += ["", "📂 Açık pozisyonlar"]
        for sym, p in s["positions"].items():
            val = p["qty"] * p["last"] * _factor(s, p["market"])
            out.append(f"• {display(sym)} · giriş {fmt(p['entry'])} → {fmt(p['last'])} "
                       f"(%{(val * (1 - fee(p['market'])) / p['cost'] - 1) * 100:+.1f}) · stop {fmt(p['stop'])} · {p['days']} gün")
            out.append(exit_line(s, sym, p, data))
    if s.get("orders"):
        out += ["", "⏳ Bekleyen alım emirleri (sonraki işlem günü açılışında): "
                + ", ".join(f"{display(o['symbol'])} (stop {fmt(o['stop'])})" for o in s["orders"])]
    if s.get("pending_fx"):
        total_usdt = sum(sale["net_quote"] for sale in s["pending_fx"])
        out += ["", f"⚠️ Tarihsel kur bekleyen satış: {len(s['pending_fx'])} · {total_usdt:,.2f} USDT"]
    tr = s["trades"]
    if tr:
        wins = [t for t in tr if t["pnl"] > 0]
        out += ["", f"📊 Kapanan işlem: {len(tr)} · kazanan {len(wins)} (%{len(wins) / len(tr) * 100:.0f}) · "
                    f"toplam {sum(t['pnl'] for t in tr):+,.0f}{u}"]
    last = ", ".join(f"{m}: {d}" for m, d in s["last_scan"].items()) or "henüz yok (ilk tarama birkaç dakika içinde)"
    upd = datetime.fromtimestamp(s["last_tick"]).strftime("%d.%m %H:%M") if s.get("last_tick") else "henüz yok"
    out += ["", f"Son tarama (kapanmış gün): {last} · son güncelleme {upd}",
            "💾 Kayıtlıdır: bot kapalıyken geçen süre açılınca bot açıkmış gibi oynatılır "
            "(stoplar gerçekleştiği saatte; BIST sinyalleri ertesi gün açılışında, kripto kapanıştan hemen sonra alınır). "
            "⏪ = sonradan işlendi.",
            "ℹ️ Sanal işlemlerdir; gerçek emir gönderilmez. Kayma ve vergi dahil değildir. "
            "BIST fiyatları ~15 dk gecikmeli."]
    save(store, s, must_exist=True)
    return "\n".join(out)


def summary_text(store, data):
    """Bütün simülasyonların kısa özeti."""
    all_ = load_all(store)
    if not all_:
        return None
    out = [f"🧪 Simülasyonlar ({len(all_)}/{MAX_SIMS})"]
    for k, s in enumerate(all_, 1):
        u = currency(s)
        for sym, p in s["positions"].items():
            try:
                p["last"] = float(data.price(p["market"], sym))
            except Exception:
                pass
        eq = equity(s)
        tr = s["trades"]
        out.append(f"{k}. {'▶️' if s['active'] else '⏸'} {label(s)}\n   {eq:,.0f}{u} (%{(eq / s['start_cash'] - 1) * 100:+.2f}) · "
                   f"açık {len(s['positions'])}/{SLOTS} · kapanan {len(tr)} ({sum(t['pnl'] > 0 for t in tr)} kazanan)")
    out += ["", "Detay: /sim durum AD · geçmiş: /sim gecmis AD · yeni: /sim baslat 50000 kisa hepsi"]
    return "\n".join(out)


def history_text(store, n=15, sid=None):
    s = load(store, sid)
    if not s or not s["trades"]:
        return "Henüz kapanan sanal işlem yok."
    u = currency(s)
    out = [f"🧪 [{s['id']}] son {min(n, len(s['trades']))} sanal işlem"]
    for t in s["trades"][-n:][::-1]:
        out.append(f"{'🟢' if t['pnl'] > 0 else '🔴'} {t['symbol']} · {t['opened']} → {t['closed']}"
                   f"{' ⏪' if t.get('late') or t.get('late_open') else ''} · "
                   f"{fmt(t['entry'])} → {fmt(t['exit'])} · %{t['ret'] * 100:+.1f} ({t['pnl']:+,.0f}{u}) · {t['reason']}")
    return "\n".join(out)
