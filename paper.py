"""Simülasyon (kağıt üzerinde işlem): sanal bakiye ile botun sinyallerini otomatik alıp satar.

Gerçek para / borsa hesabı yoktur. Kurallar backtest ile aynıdır:
- Giriş: her gün mumlar kapanınca (BIST ~18:30, kripto 03:00) tarama. Sinyal ancak kapanıştan sonra görülür:
  BIST'te o saatte borsa kapalıdır → alım EMRİ verilir, ertesi işlem gününün AÇILIŞINDAN (10:00) doldurulur;
  açılış stopun altındaysa alınmaz. Kripto 7/24 açık: kapanıştan hemen sonra güncel fiyattan (= yeni günün açılışı).
- Boyut: risk %1 (stop olursa bakiyenin %1'i), en fazla bakiyenin 1/5'i, en fazla 5 pozisyon.
- Çıkış: güncel fiyat stopa gelince satılır; stop her gün kapanıştan sonra iz süren kuralla yükselir;
  en fazla N işlem günü sonra kapanışta satılır.
- Komisyon: alış ve satışta %0.1."""
import json
import os
import logging
import time
from datetime import datetime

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


def _factor(s, market):
    """Sembol fiyatını hesap para birimine çevirir (TL hesapta kripto → USD/TL kuru)."""
    return s.get("fx", 1.0) if market == "crypto" and currency(s) == "₺" else 1.0


def _update_fx(s, data, now):
    if currency(s) != "₺" or "crypto" not in MARKETS[s["market"]]:
        return
    if now - s.get("fx_ts", 0) < HEAVY_EVERY and s.get("fx"):
        return
    for market, sym in (("bist", "USDTRY=X"), ("crypto", "USDTTRY")):   # Yahoo olmazsa Binance USDT/TRY
        try:
            s["fx"] = float(data.price(market, sym))
            s["fx_ts"] = now
            return
        except Exception as e:
            log.warning("Dolar kuru alınamadı (%s): %s", sym, e)


def equity(s):
    return s["cash"] + sum(p["qty"] * p["last"] * _factor(s, p["market"]) for p in s["positions"].values())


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
def _sell(s, sym, price, reason, when, out, now=None):
    """when: satışın gerçekleştiği an. out: [(an, mesaj)]."""
    now = when if now is None else now
    late = now - when >= LATE
    p = s["positions"].pop(sym)
    f = _factor(s, p["market"])
    proceeds = p["qty"] * price * f * (1 - fee(p["market"]))
    s["cash"] += proceeds
    pnl = proceeds - p["cost"]
    t = {"symbol": display(sym), "market": p["market"], "kind": p["kind"], "trigger": p.get("trigger"),
         "entry": p["entry"], "exit": price, "qty": p["qty"], "pnl": pnl, "ret": pnl / p["cost"], "opened": p["opened_str"],
         "closed": _ts(when), "closed_ts": when, "days": p["days"], "reason": reason, "late": late,
         "late_open": p.get("late", False)}
    s["trades"].append(t)
    u = currency(s)
    out.append((when, f"{'⏪ ' + _ts(when) + ' · ' if late else ''}🧪 SİM SAT · {t['symbol']} {fmt(price)} · {reason} · "
                      f"%{t['ret'] * 100:+.1f} ({pnl:+,.0f}{u}) · {p['days']} gün\nBakiye: {equity(s):,.0f}{u}"))


def _buy(s, cand, price, when, out, now=None):
    """when: alışın gerçekleştiği an (BIST: ertesi gün açılışı · kripto: kapanıştan hemen sonra). out: [(an, mesaj)]."""
    now = when if now is None else now
    late = now - when >= LATE
    market, sym, kind, stop = cand["market"], cand["symbol"], cand["kind"], cand["stop"]
    if price <= stop:
        return
    if market == "crypto" and currency(s) == "₺" and not s.get("fx"):
        log.warning("Sim: dolar kuru yok, %s alınmadı (TL hesapta yanlış miktar olmasın)", sym)
        return
    f = _factor(s, market)
    eq = equity(s)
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
    trigger = cand.get("trigger", "daily") if kind == "kirilim" else None
    s["positions"][sym] = {"market": market, "kind": kind, "trigger": trigger,
                           "entry": price, "qty": qty, "cost": cost,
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
    k = len(c["t"]) - 1
    while k >= 0 and avail_ts(market, c, k) > at:
        k -= 1
    return k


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
    def __init__(self, data):
        self.data, self.c = data, {}

    def candles(self, market, sym, interval, n):
        k = (market, sym, interval)
        if k not in self.c:   # aynı sembol farklı uzunlukta istenirse kısa kalmasın: günlükte hep 200
            self.c[k] = self.data.candles(market, sym, interval, max(n, 200) if interval == "1d" else n)
        return self.c[k]


# ---------------------------------------------------------------- tarama
def scan_market(data, market, mode, now, store=None, memo=None, intraday_breakout=False):
    """'now' anında kapanmış son mumda sinyal veren semboller:
    [{'market','symbol','kind','stop','risk','day','price'}]. 'now' geçmiş bir an olabilir (oynatma)."""
    out = []
    key = ("_scan_items", market)
    if memo is not None and key in memo.c:
        items, bench = memo.c[key]
    else:
        if market == "bist":
            syms = sorted({s + ".IS" for s in scanner.BIST_UNIVERSE} |
                          ({s for m, s in store.watchlist() if m == "bist"} if store else set()))
            got = scanner.bist_batch(syms + ["XU100.IS"])
            bench = got.pop("XU100.IS", None)
            items = list(got.items())
        else:
            syms = scanner.crypto_universe(data)
            items = [(s, c) for s, c in (scanner._crypto_one(data, x) for x in syms) if c]
            bench = None
        if memo is not None:
            memo.c[key] = (items, bench)
    for sym, c in items:
        k = closed_index_at(market, c, now)
        if k <= strategy.WARMUP:
            continue
        c = {key_: v[:k + 1] for key_, v in c.items()}
        day, price = pz.day_of(c["t"][-1]), c["c"][-1]
        if mode == "kisa":
            b = strategy.evaluate_short(c)
            if b.ok:
                out.append({"market": market, "symbol": sym, "kind": "kisa", "stop": b.stop, "day": day,
                            "price": price, "risk": (price - b.stop) / price})
        else:
            b = strategy.evaluate_breakout(c)
            if b.ok and not (market == "bist" and intraday_breakout):   # BIST: kırılım gün içinde alınır (izleme)
                out.append({"market": market, "symbol": sym, "kind": "kirilim", "stop": b.stop, "day": day,
                            "price": price, "risk": (price - b.stop) / price})
                continue
            st = strategy.evaluate(c, bench, market_filter=(market == "bist"))
            if st.verdict == "uygun" and st.stop:
                out.append({"market": market, "symbol": sym, "kind": "geri", "stop": st.stop, "day": day,
                            "price": price, "risk": (price - st.stop) / price})
    return sorted(out, key=lambda x: x["risk"])  # backtest gibi: stopu en yakın olan önce


def _closed_day(data, market, now):
    c = data.candles(market, BENCH[market], "1d", 10)
    if not c["c"]:
        raise LookupError(f"{BENCH[market]} verisi gelmedi (Yahoo/Binance erişimi?)")
    k = closed_index_at(market, c, now)
    return pz.day_of(c["t"][k])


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


def _stop_hit(memo, market, sym, c, j, stop, opened):
    """j. günde (günlük dip stopu deldiyse çağrılır) satışın anı, fiyatı ve notu: (an, fiyat, not) ya da None.
    - Saatlik mumlarda alımdan sonra stopa değen ilk mum bulunursa: o saat, stop fiyatı (altında açıldıysa açılış).
    - BIST'te saatlik mumlarda yok ama kapanış stopun altındaysa: dip 18:00-18:10 kapanış seansındadır → kapanıştan.
    - Saatlik veride hiç görünmüyorsa (açılış seansı / veri farkı): yine satılır (gerçek stop emri çalışırdı), saat bilinmez.
    - Alım günüyse (gün alımdan önce başladı) ve alımdan sonra değmediyse: None (dip alımdan önce olabilir).
    Yahoo bazen günlük veriyi bedelsize göre düzeltip saatliği düzeltmiyor → saatlik, günün kapanışına göre ölçeklenir."""
    day_t = c["t"][j]
    lo_t = max(day_t, opened)
    hi_t = c["t"][j + 1] if j + 1 < len(c["t"]) else day_t + 86400
    partial = opened > day_t
    try:
        h = memo.candles(market, sym, "1h", 1000)
    except Exception as e:
        log.info("Sim: %s saatlik veri yok (%s)", sym, e)
        h = None
    ks = [k for k, t in enumerate(h["t"]) if day_t <= t + 3599 and t < hi_t] if h and h["t"] and h["t"][0] <= day_t else []
    if ks:
        scale = c["c"][j] / h["c"][ks[-1]] if h["c"][ks[-1]] else 1.0
        if abs(scale - 1) < 0.10:        # sadece bölünme/bedelsiz farkı (≥%10) düzeltilir, seans farkı değil
            scale = 1.0
        for k in ks:
            t = h["t"][k]
            if lo_t <= t + 3599 and h["l"][k] * scale <= stop:      # alımın olduğu saat dahil
                return max(t, lo_t), (min(stop, h["o"][k] * scale) if t >= lo_t else stop), ""
        if market == "bist" and c["c"][j] <= stop and close_ts(market, c, j) > opened:
            return close_ts(market, c, j), c["c"][j], " (kapanış seansında)"
        after = [k for k in ks if lo_t <= h["t"][k] + 3599]
        if after:   # saatlik dip, günlük dibe çok yakın (fiyat adımı/yuvarlama farkı): dip o saatte
            kmin = min(after, key=lambda k: h["l"][k])
            if h["l"][kmin] * scale <= c["l"][j] * 1.005:
                return max(h["t"][kmin], lo_t), stop, ""
        if partial:
            return None
        return day_t, min(stop, c["o"][j]), " (gün içi, saat bilinmiyor)"
    if partial:                          # saatlik veri yok ve gün alımdan önce başlamış: emin olamayız
        return None
    return day_t, min(stop, c["o"][j]), " (gün içi, saat bilinmiyor)"


HOURLY_TRAIL_MODES = {"kisa"}   # bu modlarda BIST pozisyonlarının iz süren stopu saatlik güncellenir
# Test (research/cikis_zamani.py, 2024-02→2026-06): BIST kısa vade saatlik +%0.60 vs gün kapanışı +%0.46 (iki yarıda da
# daha iyi). Kırılımda ve kriptoda gün kapanışı belirgin daha iyi → orada değişmedi.


def _hourly_trail(s, memo, sym, p, c, atr, j, upto, cfg, now, out):
    """j. gün (veya bugün) saatlik mumlarla: önce stop delindi mi, sonra saat kapanışına göre iz süren stop.
    İşlenen son saat p['hbar']'da tutulur (aynı saat iki kez işlenmez). Satıldıysa True; saatlik veri yoksa None."""
    try:
        h = memo.candles("bist", sym, "1h", 1000)
    except Exception:
        return None
    day = pz.day_of(c["t"][j])
    ks = [k for k, t in enumerate(h["t"]) if pz.day_of(t) == day]
    if not ks:
        return None
    sc = 1.0
    prev = [k for k, t in enumerate(h["t"]) if pz.day_of(t) < day]
    if prev and j > 0 and h["c"][prev[-1]]:
        r = c["c"][j - 1] / h["c"][prev[-1]]
        sc = r if abs(r - 1) >= 0.10 else 1.0          # sadece bölünme/bedelsiz farkı
    a = atr[j - 1] if j > 0 else None
    for k in ks:
        t = h["t"][k]
        end = t + 3600
        if t <= p.get("hbar", 0) or end + OPEN_DELAY > upto or end <= p.get("opened", 0):
            continue
        lo, cl, op = h["l"][k] * sc, h["c"][k] * sc, h["o"][k] * sc
        if lo <= p["stop"]:
            reason = "stop" if p["stop"] <= p["stop0"] else "iz stop"
            when = max(t, _open_ts(c, j), p.get("opened", 0))
            _sell(s, sym, min(p["stop"], op) if t >= p.get("opened", 0) else p["stop"], reason + " (saatlik)", when, out, now)
            return True
        p["hi"] = max(p["hi"], cl)
        if a:
            p["stop"] = max(p["stop"], p["hi"] - cfg["trail"] * a)
        p["hbar"], p["last"] = t, cl
    return False


def _intraday_stop(s, memo, sym, p, c, j, upto, now, out):
    """Henüz kapanmamış günde (bot kapalıyken) stop delindiyse: delindiği saatte, stop fiyatından sat
    (fiyat stopun altında açıldıysa açılıştan). Böylece bot açılınca o anki çok daha düşük fiyattan satılmaz."""
    m = p["market"]
    try:
        h = memo.candles(m, sym, "1h", 1000)
    except Exception:
        return
    day_t = c["t"][j]
    if m == "crypto":
        ks = [k for k, t in enumerate(h["t"]) if day_t <= t < day_t + 86400]
    else:
        day = pz.day_of(day_t)
        ks = [k for k, t in enumerate(h["t"]) if pz.day_of(t) == day]
    opened = p.get("opened", 0)
    for k in ks:
        t = h["t"][k]
        if t + 3600 <= opened or t <= p.get("hchk", 0) or t + 3600 + (OPEN_DELAY if m == "bist" else 0) > upto:
            continue
        if h["l"][k] <= p["stop"]:
            when = max(t, opened, _open_ts(c, j) if m == "bist" else 0)
            px = min(p["stop"], h["o"][k]) if t >= opened else p["stop"]
            reason = "stop" if p["stop"] <= p["stop0"] else "iz stop"
            _sell(s, sym, px, reason, when, out, now)
            return
        p["hchk"] = t


def _advance(s, memo, upto, cfg, now, out):
    """Açık pozisyonları 'upto' anına kadar kapanmış günlük mumlarla ilerletir:
    gün içinde stop deldiyse o saatte stop fiyatından (boşlukla açıldıysa açılıştan) satar,
    deldirmediyse kapanışta iz süren stopu yükseltir, süre dolduysa kapanışta satar.
    BIST kısa vadede iz süren stop saatlik güncellenir (bugünün tamamlanan saatleri dahil)."""
    for sym in list(s["positions"]):
        p = s["positions"][sym]
        m = p["market"]
        try:
            c = memo.candles(m, sym, "1d", 200)
        except Exception:
            continue
        atr = atr_series(c["h"], c["l"], c["c"])
        hourly = m == "bist" and s["mode"] in HOURLY_TRAIL_MODES
        k = closed_index_at(m, c, upto)
        sold = False
        for j in range(k + 1):
            dj = pz.day_of(c["t"][j])
            if dj <= p["last_day"]:
                continue
            if hourly:
                r = _hourly_trail(s, memo, sym, p, c, atr, j, upto, cfg, now, out)
                if r:
                    sold = True
                    break
                if r is not None:        # saatlik işlendi: günü kapat (süre sayacı, son fiyat)
                    p["days"] += 1
                    p["last_day"], p["last"] = dj, c["c"][j]
                    if p["days"] >= cfg["hold"]:
                        _sell(s, sym, c["c"][j], f"{cfg['hold']} gün doldu", close_ts(m, c, j), out, now)
                        sold = True
                        break
                    continue             # saatlik veri yoksa aşağıdaki günlük yönteme düşer
            hit = _stop_hit(memo, m, sym, c, j, p["stop"], p.get("opened", 0)) if c["l"][j] <= p["stop"] else None
            if hit:
                when, px, note = hit
                if m == "bist":
                    when = max(when, _open_ts(c, j))   # BIST seansı 10:00'da açılır (Yahoo'nun ilk saatlik mumu 09:30)
                reason = "stop" if p["stop"] <= p["stop0"] else "iz stop"
                _sell(s, sym, px, reason + note, when, out, now)
                sold = True
                break
            p["hi"] = max(p["hi"], c["c"][j])
            if atr[j]:
                p["stop"] = max(p["stop"], p["hi"] - cfg["trail"] * atr[j])
            p["days"] += 1
            p["last_day"], p["last"] = dj, c["c"][j]
            if p["days"] >= cfg["hold"]:
                _sell(s, sym, c["c"][j], f"{cfg['hold']} gün doldu", close_ts(m, c, j), out, now)
                sold = True
                break
        # bugün (henüz kapanmamış gün): tamamlanan saatlerle stopu yükselt / stop delindiyse o saatte sat
        if not sold and sym in s["positions"] and k + 1 < len(c["t"]):
            if hourly:
                _hourly_trail(s, memo, sym, p, c, atr, k + 1, upto, cfg, now, out)
            else:
                _intraday_stop(s, memo, sym, p, c, k + 1, upto, now, out)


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


def _fill_orders(s, memo, upto, now, out):
    """Bekleyen BIST emirlerini, sinyal gününden sonraki ilk işlem gününün açılış fiyatından doldurur
    (açılış 'upto' anından önce ve verisi gelmişse)."""
    keep = []
    for o in s.get("orders", []):
        try:
            c = memo.candles(o["market"], o["symbol"], "1d", 200)
        except Exception:
            keep.append(o)
            continue
        j = next((k for k, t in enumerate(c["t"]) if pz.day_of(t) > o["day"]), None)
        when = _open_ts(c, j) if j is not None else None
        if when is None or when + OPEN_DELAY > upto:
            if upto - o["placed"] > ORDER_MAX_DAYS * 86400:
                out.append((upto, f"🧪 SİM · {display(o['symbol'])} emri {ORDER_MAX_DAYS} günde dolmadı, iptal edildi"))
            else:
                keep.append(o)
            continue
        if when < s.get("resume_at", 0):          # simülasyon duraklatılmışken açılış oldu: emir düşer
            continue
        if len(s["positions"]) >= SLOTS or o["symbol"] in s["positions"]:
            continue
        price = c["o"][j]
        if not price or price <= o["stop"]:
            out.append((when, f"{'⏪ ' + _ts(when) + ' · ' if now - when >= LATE else ''}🧪 SİM · "
                              f"{display(o['symbol'])} alınmadı: açılış {fmt(price)} stopun ({fmt(o['stop'])}) altında"))
            continue
        _buy(s, o, float(price), when, out, now)
    s["orders"] = keep


# ---------------------------------------------------------------- gün içi kırılım (BIST)
WATCH_NEAR = 0.90       # zirveye en fazla %10 uzaktaki hisseler izlenir
SESSION = ((10, 15), (18, 0))   # BIST seansı (veri ~15 dk gecikmeli)


def build_watch(memo, at):
    """BIST kapanışında: yükselen trenddeki ve 55 günlük zirvesine yakın hisseler. Ertesi işlem günü fiyat zirveyi
    geçtiği an alınır (testte kapanışı/ertesi açılışı beklemekten iyi: 2024-26, 77 hisse, işlem başı +%1.5 vs +%1.0)."""
    items, _ = memo.c.get(("_scan_items", "bist"), ([], None))
    out = []
    for sym, c in items:
        k = closed_index_at("bist", c, at)
        if k <= strategy.WARMUP:
            continue
        cc = {key: v[:k + 1] for key, v in c.items()}
        P = strategy.Prepared(cc)
        if strategy.regime_at(P, k) != "yukselen" or not P.atr[k]:
            continue
        level = max(cc["h"][k - strategy.BO_LOOKBACK + 1:k + 1])
        if cc["c"][k] < WATCH_NEAR * level:
            continue
        out.append({"market": "bist", "symbol": sym, "kind": "kirilim", "after": pz.day_of(cc["t"][k]),
                    "level": level, "atr": P.atr[k], "close": cc["c"][k]})
    return sorted(out, key=lambda w: w["close"] / w["level"], reverse=True)   # zirveye en yakın önce


def _in_session(ts):
    t = datetime.fromtimestamp(ts, pz.TZ)
    return t.weekday() < 5 and SESSION[0] <= (t.hour, t.minute) <= SESSION[1]


def _watch_buy(s, w, price, when, out, now, how):
    cand = {"market": "bist", "symbol": w["symbol"], "kind": "kirilim", "trigger": "intraday",
            "day": w["after"], "how": how,
            "stop": price - strategy.BO_STOP_ATR * w["atr"]}
    _buy(s, cand, float(price), when, out, now)


def _fill_watch(s, memo, data, upto, now, out, hourly=True):
    """İzlenen hisselerde gün içi zirve kırılımı: saatlik mumlarda zirvenin üstünde kapanan ilk saat (bot kapalıydıysa)
    veya bot açıkken anlık fiyat zirvenin üstüne çıktığı an alınır. Gün kapanınca kırılmayanlar listeden düşer."""
    keep = []
    for w in s.get("watch", []):
        sym = w["symbol"]
        if sym in s["positions"]:
            continue
        done = False
        if hourly:
            try:
                c = memo.candles("bist", sym, "1d", 200)
                j = next((k for k, t in enumerate(c["t"]) if pz.day_of(t) > w["after"]), None)
            except Exception:
                c, j = None, None
            if j is not None:
                day = pz.day_of(c["t"][j])
                day_close = close_ts("bist", c, j)
                try:
                    h = memo.candles("bist", sym, "1h", 1000)
                    ks = [k for k, t in enumerate(h["t"]) if pz.day_of(t) == day]
                    prev = [k for k, t in enumerate(h["t"]) if pz.day_of(t) == w["after"]]
                    sc = w["close"] / h["c"][prev[-1]] if prev and h["c"][prev[-1]] else 1.0
                    if abs(sc - 1) < 0.10:       # sadece bölünme/bedelsiz farkı düzeltilir
                        sc = 1.0
                except Exception:
                    ks, sc = [], 1.0
                for k in ks:
                    end = min(h["t"][k] + 3600, day_close)
                    if end + OPEN_DELAY > upto:
                        break
                    if h["c"][k] * sc > w["level"]:
                        if len(s["positions"]) < SLOTS and end >= s.get("resume_at", 0):
                            _watch_buy(s, w, h["c"][k] * sc, end, out, now,
                                       f"izlenen zirve {fmt(w['level'])} geçildi")
                        done = True
                        break
                if not done and upto >= day_close + OPEN_DELAY:
                    done = True                  # gün bitti, kırılım olmadı
        if not done and upto == now and _in_session(now) and pz.day_of(now) > w["after"] and len(s["positions"]) < SLOTS:
            try:
                price = float(data.price("bist", sym))
            except Exception:
                price = None
            if price and price > w["level"]:
                _watch_buy(s, w, price, now, out, now, f"izlenen zirve {fmt(w['level'])} geçildi")
                done = True
        if not done:
            keep.append(w)
    s["watch"] = keep


def _close_on(memo, data, market, sym, day):
    try:
        c = memo.candles(market, sym, "1d", REPLAY_MAX_DAYS + 10)
        for j in range(len(c["t"]) - 1, -1, -1):
            if pz.day_of(c["t"][j]) == day:
                return c["c"][j]
    except Exception:
        pass
    return float(data.price(market, sym))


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


def _tick_one(store, data, s, now, scan_fn, memo):
    """Tek simülasyonu ilerletir.
    Bot kapalı kaldıysa aradaki süre, bot açıkmış gibi zaman sırasıyla oynatılır:
    stoplar gerçekleştiği saatte, BIST alımları sinyalden sonraki günün açılışında (kripto: kapanıştan hemen sonra);
    mesajlar tek bir ⏪ özetinde gelir."""
    out = []   # (an, mesaj)
    cfg = MODES[s["mode"]]
    _update_fx(s, data, now)
    prev_tick = s.get("last_tick")
    _rescan_after_universe_fix(s, now)

    if now - s.get("last_heavy", 0) >= HEAVY_EVERY:
        s["last_heavy"] = now
        for at, market, day in _pending(s, memo, now):
            _fill_watch(s, memo, data, at, now, out)      # o güne kadarki gün içi kırılımlar
            _fill_orders(s, memo, at, now, out)           # önceki günün emirleri bu günün açılışında
            _advance(s, memo, at, cfg, now, out)          # o ana kadarki stoplar / süre dolumları
            if at < s.get("resume_at", 0):                # duraklatılmışken kapanan gün: yeni alım yok
                s["last_scan"][market] = day
                continue
            try:
                intra = market == "bist" and s["mode"] == "uzun"
                cands = (scan_market(data, market, s["mode"], at + 60, store, memo, intraday_breakout=intra)
                         if scan_fn is None else scan_fn(data, market, s["mode"], at + 60, store))
                if intra and scan_fn is None:
                    s["watch"] = [w for w in build_watch(memo, at + 60) if w["symbol"] not in s["positions"]]
            except Exception as e:
                log.warning("Sim taraması başarısız (%s %s): %s", market, day, e)
                break                                      # bu günü sonra tekrar dene, sırayı bozma
            s["last_scan"][market] = day
            rs = s.get("rescan")
            for cand in cands:
                orders = s.get("orders", [])
                if len(s["positions"]) + len(orders) >= SLOTS:
                    break
                if cand["symbol"] in s["positions"] or any(o["symbol"] == cand["symbol"] for o in orders):
                    continue
                if rs and at < rs["until"] and cand["symbol"] in rs["skip"]:
                    continue          # yeniden taramada: bu sembol simülasyonda zaten işlem görmüş
                cand["day"] = day
                if market == "bist":     # 18:30'da borsa kapalı: ertesi gün açılışında alınır
                    _place_order(s, cand, at, out)
                    continue
                try:                     # kripto 7/24: kapanıştan hemen sonra = yeni günün açılışı
                    if now - at < LATE:      # bot açık: hemen şimdi, güncel fiyattan
                        price = float(data.price(market, cand["symbol"]))
                    else:                    # bot kapalıydı (kripto): o günün kapanışı = ertesi günün açılışı (7/24 piyasa)
                        price = cand.get("price") or _close_on(memo, data, market, cand["symbol"], day)
                except Exception:
                    continue
                _buy(s, cand, float(price), at, out, now)
        _fill_watch(s, memo, data, now, now, out)
        _fill_orders(s, memo, now, now, out)              # bugünün açılışı geldiyse bekleyen emirler
        _advance(s, memo, now, cfg, now, out)             # son taramadan bu yana kapanmış mumlar

    else:
        _fill_watch(s, memo, data, now, now, out, hourly=False)   # bot açık: anlık fiyat zirveyi geçti mi?

    # her tur: güncel fiyat stopa geldi mi? (bot açıkken anlık takip)
    for sym in list(s["positions"]):
        p = s["positions"][sym]
        try:
            price = float(data.price(p["market"], sym))
        except Exception:
            continue
        p["last"] = price
        if price <= p["stop"]:
            _sell(s, sym, price, "stop" if p["stop"] <= p["stop0"] else "iz stop", now, out, now)
    s["last_tick"] = now
    save(store, s, must_exist=True)

    live = [m for t, m in out if now - t < LATE]
    late = sorted((t, m) for t, m in out if now - t >= LATE)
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
