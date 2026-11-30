"""Simülasyon (kağıt üzerinde işlem): sanal bakiye ile botun sinyallerini otomatik alıp satar.

Gerçek para / borsa hesabı yoktur. Kurallar backtest ile aynıdır:
- Giriş: her gün mumlar kapanınca (BIST ~18:30, kripto 03:00) tarama; sinyal veren sembol güncel fiyattan alınır.
- Boyut: risk %1 (stop olursa bakiyenin %1'i), en fazla bakiyenin 1/5'i, en fazla 5 pozisyon.
- Çıkış: güncel fiyat stopa gelince satılır; stop her gün kapanıştan sonra iz süren kuralla yükselir;
  en fazla N işlem günü sonra kapanışta satılır.
- Komisyon: alış ve satışta %0.1."""
import json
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
FEE = 0.001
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


# ---------------------------------------------------------------- durum
def load(store):
    s = store.get(KEY)
    return json.loads(s) if s else None


def save(store, s):
    store.set(KEY, json.dumps(s, ensure_ascii=False))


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
def start(store, data, cash, mode, market, now=None):
    now = time.time() if now is None else now
    if mode not in MODES:
        raise ValueError("Mod 'uzun' veya 'kisa' olmalı.")
    if market not in MARKETS:
        raise ValueError("Piyasa 'hepsi', 'bist' veya 'kripto' olmalı.")
    if not 1000 <= cash <= 100_000_000:
        raise ValueError("Bakiye 1.000 ile 100.000.000 arasında olmalı.")
    s = {"active": True, "mode": mode, "market": market, "start_cash": cash, "cash": cash, "started": now,
         "started_str": datetime.now().strftime("%d.%m.%Y %H:%M"), "last_scan": {}, "last_heavy": 0,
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
def _sell(s, sym, price, reason, now, msgs):
    p = s["positions"].pop(sym)
    f = _factor(s, p["market"])
    proceeds = p["qty"] * price * f * (1 - FEE)
    s["cash"] += proceeds
    pnl = proceeds - p["cost"]
    t = {"symbol": display(sym), "market": p["market"], "kind": p["kind"], "entry": p["entry"], "exit": price,
         "qty": p["qty"], "pnl": pnl, "ret": pnl / p["cost"], "opened": p["opened_str"],
         "closed": datetime.fromtimestamp(now).strftime("%d.%m %H:%M"), "days": p["days"], "reason": reason}
    s["trades"].append(t)
    u = currency(s)
    msgs.append(f"🧪 SİM SAT · {t['symbol']} {fmt(price)} · {reason} · %{t['ret'] * 100:+.1f} "
                f"({pnl:+,.0f}{u}) · {p['days']} gün\nBakiye: {equity(s):,.0f}{u}")


def _buy(s, cand, price, now, msgs):
    market, sym, kind, stop = cand["market"], cand["symbol"], cand["kind"], cand["stop"]
    if price <= stop:
        return
    if market == "crypto" and currency(s) == "₺" and not s.get("fx"):
        log.warning("Sim: dolar kuru yok, %s alınmadı (TL hesapta yanlış miktar olmasın)", sym)
        return
    f = _factor(s, market)
    eq = equity(s)
    risk_pct = (price - stop) / price
    budget = min(eq / SLOTS, eq * RISK / risk_pct, s["cash"] / (1 + FEE))
    if budget < max(100.0, eq * 0.01):
        return
    qty = budget / (price * f)
    cost = qty * price * f * (1 + FEE)
    s["cash"] -= cost
    s["positions"][sym] = {"market": market, "kind": kind, "entry": price, "qty": qty, "cost": cost,
                           "stop": stop, "stop0": stop, "hi": price, "last": price, "days": 0,
                           "last_day": cand["day"], "opened": now,
                           "opened_str": datetime.fromtimestamp(now).strftime("%d.%m %H:%M")}
    u = currency(s)
    name = {"kirilim": "🚀 kırılım", "geri": "📉 geri çekilme", "kisa": "⚡ kısa vade"}[kind]
    msgs.append(f"🧪 SİM AL · {display(sym)} {fmt(price)} · {name}\n"
                f"Tutar {budget:,.0f}{u} · stop {fmt(stop)} (%{(stop / price - 1) * 100:+.1f})")


# ---------------------------------------------------------------- tarama
def _closed(c, market, now):
    """Sadece kapanmış mumları bırakır."""
    k = pz.last_closed_index(market, c, now)
    return {key: v[:k + 1] for key, v in c.items()}, (pz.day_of(c["t"][k]) if k >= 0 else "")


def scan_market(data, market, mode, now, store=None):
    """Kapanmış son mumda sinyal veren semboller: [{'market','symbol','kind','stop','risk','day'}]."""
    out = []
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
    for sym, c in items:
        c, day = _closed(c, market, now)
        if len(c["c"]) <= strategy.WARMUP:
            continue
        if mode == "kisa":
            b = strategy.evaluate_short(c)
            if b.ok:
                out.append({"market": market, "symbol": sym, "kind": "kisa", "stop": b.stop, "day": day,
                            "risk": (c["c"][-1] - b.stop) / c["c"][-1]})
        else:
            b = strategy.evaluate_breakout(c)
            if b.ok:
                out.append({"market": market, "symbol": sym, "kind": "kirilim", "stop": b.stop, "day": day,
                            "risk": (c["c"][-1] - b.stop) / c["c"][-1]})
                continue
            st = strategy.evaluate(c, bench, market_filter=(market == "bist"))
            if st.verdict == "uygun" and st.stop:
                out.append({"market": market, "symbol": sym, "kind": "geri", "stop": st.stop, "day": day,
                            "risk": (c["c"][-1] - st.stop) / c["c"][-1]})
    return sorted(out, key=lambda x: x["risk"])  # backtest gibi: stopu en yakın olan önce


def _closed_day(data, market, now):
    c = data.candles(market, BENCH[market], "1d", 10)
    if not c["c"]:
        raise LookupError(f"{BENCH[market]} verisi gelmedi (Yahoo/Binance erişimi?)")
    k = pz.last_closed_index(market, c, now)
    return pz.day_of(c["t"][k])


# ---------------------------------------------------------------- ana döngü
def _catch_up(s, data, market, day, now, cfg, msgs):
    for sym in [x for x, p in s["positions"].items() if p["market"] == market and p["last_day"] < day]:
        p = s["positions"][sym]
        try:
            c = data.candles(market, sym, "1d", 120)
        except Exception:
            continue
        atr = atr_series(c["h"], c["l"], c["c"])
        k = pz.last_closed_index(market, c, now)
        for j in range(k + 1):
            dj = pz.day_of(c["t"][j])
            if dj <= p["last_day"]:
                continue
            if c["l"][j] <= p["stop"]:
                _sell(s, sym, min(p["stop"], c["o"][j]), "stop (gün içi)", now, msgs)
                break
            p["hi"] = max(p["hi"], c["c"][j])
            if atr[j]:
                p["stop"] = max(p["stop"], p["hi"] - cfg["trail"] * atr[j])
            p["days"] += 1
            p["last_day"], p["last"] = dj, c["c"][j]
            if p["days"] >= cfg["hold"]:
                _sell(s, sym, c["c"][j], f"{cfg['hold']} gün doldu", now, msgs)
                break


def tick(store, data, now=None, scan_fn=None):
    """Botun her kontrol turunda çağrılır. Bildirim mesajları döner."""
    s = load(store)
    if not s or not s["active"]:
        return []
    now = time.time() if now is None else now
    msgs = []
    cfg = MODES[s["mode"]]
    _update_fx(s, data, now)

    heavy = now - s.get("last_heavy", 0) >= HEAVY_EVERY
    days = {}
    if heavy:
        s["last_heavy"] = now
        for market in MARKETS[s["market"]]:
            try:
                days[market] = _closed_day(data, market, now)
            except Exception as e:
                log.warning("Sim: %s günü alınamadı: %s", market, e)
        # 1) açık pozisyonlar: kapanmış yeni mumlarla stop/iz stop/süre.
        #    Bot kapalı kaldıysa aradaki günler burada sırayla işlenir; stop o gün tetiklendiyse
        #    gerçek borsadaki stop emri gibi stop fiyatından satılır (bugünkü fiyattan değil).
        for market, day in days.items():
            _catch_up(s, data, market, day, now, cfg, msgs)

    # 2) her tur: güncel fiyat stopa geldi mi?
    for sym in list(s["positions"]):
        p = s["positions"][sym]
        try:
            price = float(data.price(p["market"], sym))
        except Exception:
            continue
        p["last"] = price
        if price <= p["stop"]:
            _sell(s, sym, price, "stop" if p["stop"] <= p["stop0"] else "iz stop", now, msgs)

    # 3) yeni kapanmış gün: tara ve al (kapalıyken kaçan günlerin sinyalleri geriye dönük alınmaz)
    for market, day in days.items():
        if day <= s["last_scan"].get(market, ""):
            continue
        try:
            cands = (scan_fn or scan_market)(data, market, s["mode"], now, store)
        except Exception as e:
            log.warning("Sim taraması başarısız (%s): %s", market, e)
            continue
        s["last_scan"][market] = day
        for cand in cands:
            if len(s["positions"]) >= SLOTS:
                break
            if cand["symbol"] in s["positions"]:
                continue
            try:
                price = float(data.price(market, cand["symbol"]))
            except Exception:
                continue
            cand["day"] = day
            _buy(s, cand, price, now, msgs)
    s["last_tick"] = now
    save(store, s)
    return msgs


# ---------------------------------------------------------------- raporlar
def status_text(store, data, now=None):
    s = load(store)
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
    out = [f"🧪 Simülasyon · {'▶️ çalışıyor' if s['active'] else '⏸ durduruldu'}",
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
                       f"(%{(val * (1 - FEE) / p['cost'] - 1) * 100:+.1f}) · stop {fmt(p['stop'])} · {p['days']} gün")
    tr = s["trades"]
    if tr:
        wins = [t for t in tr if t["pnl"] > 0]
        out += ["", f"📊 Kapanan işlem: {len(tr)} · kazanan {len(wins)} (%{len(wins) / len(tr) * 100:.0f}) · "
                    f"toplam {sum(t['pnl'] for t in tr):+,.0f}{u}"]
    last = ", ".join(f"{m}: {d}" for m, d in s["last_scan"].items()) or "henüz yok (ilk tarama birkaç dakika içinde)"
    upd = datetime.fromtimestamp(s["last_tick"]).strftime("%d.%m %H:%M") if s.get("last_tick") else "henüz yok"
    out += ["", f"Son tarama (kapanmış gün): {last} · son güncelleme {upd}",
            "💾 Kayıtlıdır: bot kapalıyken geçen günler açılınca sırayla işlenir (stoplar dahil).",
            "ℹ️ Sanal işlemlerdir; gerçek emir gönderilmez. Kayma ve vergi dahil değildir. "
            "BIST fiyatları ~15 dk gecikmeli."]
    save(store, s)
    return "\n".join(out)


def history_text(store, n=15):
    s = load(store)
    if not s or not s["trades"]:
        return "Henüz kapanan sanal işlem yok."
    u = currency(s)
    out = [f"🧪 Son {min(n, len(s['trades']))} sanal işlem"]
    for t in s["trades"][-n:][::-1]:
        out.append(f"{'🟢' if t['pnl'] > 0 else '🔴'} {t['symbol']} · {t['opened']} → {t['closed']} · "
                   f"{fmt(t['entry'])} → {fmt(t['exit'])} · %{t['ret'] * 100:+.1f} ({t['pnl']:+,.0f}{u}) · {t['reason']}")
    return "\n".join(out)
