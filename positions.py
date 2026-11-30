"""Pozisyon takibi: iz süren stopu her gün günceller, stop gelince haber verir."""
import json
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import news
import strategy
from data import display, fmt, unit
from indicators import atr_series
from storage import Position, Store

TZ = ZoneInfo("Europe/Istanbul")
SYNC_EVERY = 1800        # günlük mumlar en fazla 30 dakikada bir yeniden çekilir
BIST_CLOSE = (18, 30)    # BIST günlük mumu bu saatten sonra kapanmış sayılır (18:00 + 15 dk gecikme)


def day_of(ts):
    return datetime.fromtimestamp(ts, TZ).strftime("%Y-%m-%d")


def last_closed_index(market, c, now):
    """Kapanmış son günlük mumun indeksi."""
    last = len(c["c"]) - 1
    if market == "crypto":
        return last - 1  # Binance'in son mumu her zaman açık gün
    t = datetime.fromtimestamp(now, TZ)
    if day_of(c["t"][last]) < t.strftime("%Y-%m-%d"):
        return last
    return last if (t.hour, t.minute) >= BIST_CLOSE else last - 1


def partial_target(p: Position):
    return p.entry + strategy.PARTIAL_R * (p.entry - p.initial_stop)


def _partial_msg(p, price_text):
    name, u = display(p.symbol), unit(p.market, p.symbol)
    t = partial_target(p)
    return (f"💰 {name} {strategy.PARTIAL_R:g}R kâr seviyesine geldi ({price_text} ≥ {fmt(t)}{u}, "
            f"%{(t / p.entry - 1) * 100:+.1f}).\nKurala göre pozisyonun YARISINI satma zamanı. "
            f"Kalan yarısı iz süren stopla devam ediyor (stop {fmt(p.stop)}{u}).")


def sync(p: Position, c, now) -> list[str]:
    """Henüz işlenmemiş kapanmış mumlarla stopu günceller. Bildirim mesajları döner."""
    msgs, name, u = [], display(p.symbol), unit(p.market, p.symbol)
    k = last_closed_index(p.market, c, now)
    atr = atr_series(c["h"], c["l"], c["c"])
    old_stop = p.stop
    for j in range(len(c["c"])):
        if j > k or day_of(c["t"][j]) <= p.last_day:
            continue
        if not p.alerted and c["l"][j] <= p.stop:  # bot kapalıyken stopa değmiş olabilir
            p.alerted = True
            msgs.append(f"🔴 {name}: {day_of(c['t'][j])} günü fiyat stopa değdi "
                        f"(en düşük {fmt(c['l'][j])}{u} ≤ stop {fmt(p.stop)}{u}).\n"
                        f"Kurala göre çıkış. Kapatmak için /kapat {p.id}")
        if p.partial and not p.partial_done and not p.alerted and c["h"][j] >= partial_target(p):
            p.partial_done = True  # bot kapalıyken kısmi kâr seviyesi görülmüş olabilir
            msgs.append(_partial_msg(p, f"{day_of(c['t'][j])} en yüksek {fmt(c['h'][j])}"))
        p.high_close = max(p.high_close, c["c"][j])
        if atr[j] is not None:
            p.stop = max(p.stop, p.high_close - strategy.TRAIL_ATR * atr[j])
        p.last_day = day_of(c["t"][j])
    if p.stop > old_stop and not p.alerted:
        locked = (p.stop / p.entry - 1) * 100
        msgs.append(f"⬆️ {name} stop yükseldi: {fmt(old_stop)} → {fmt(p.stop)}{u} "
                    f"({'kâr güvende' if locked > 0 else 'risk'} %{locked:+.1f})")
    return msgs


NEWS_EVERY_H = 6  # açık pozisyonların haberleri kaç saatte bir kontrol edilir


def news_check(store: Store, p: Position, now) -> list[str]:
    """Açık pozisyonun haber riskini kontrol eder; risk yükselince bir kez bildirir."""
    hours = float(os.environ.get("HABER_POZISYON_SAAT", NEWS_EVERY_H) or 0)
    if not hours or not news.enabled():
        return []
    key = f"haber_poz:{p.id}"
    last = json.loads(store.get(key, '{"ts": 0, "dec": "notr"}'))
    if now - last["ts"] < hours * 3600:
        return []
    try:
        n = news.get(store, p.market, p.symbol, context=f"açık pozisyon, giriş {fmt(p.entry)}, stop {fmt(p.stop)}")
    except Exception:
        return []
    store.set(key, json.dumps({"ts": now, "dec": n["decision"]}))
    order = {"olumlu": 0, "notr": 0, "dikkat": 1, "engelle": 2}
    if order[n["decision"]] > order.get(last["dec"], 0):
        a = n["analysis"]
        return [f"📰 {display(p.symbol)} (pozisyon #{p.id}) için {news.short(n)}\n{a['ozet']}\n"
                f"🔮 {a['olasi_senaryo']}\nStop {fmt(p.stop)} · detay: /haber {display(p.symbol)}"]
    return []


def run_positions(store: Store, data, now=None) -> list[str]:
    now = time.time() if now is None else now
    out = []
    for p in store.positions():
        if p.alerted:
            continue
        name, u = display(p.symbol), unit(p.market, p.symbol)
        try:
            if now - p.last_sync >= SYNC_EVERY:
                out += sync(p, data.candles(p.market, p.symbol, "1d", 120), now)
                p.last_sync = now
            if not p.alerted:
                price = data.price(p.market, p.symbol)
                if p.partial and not p.partial_done and price >= partial_target(p):
                    p.partial_done = True
                    out.append(_partial_msg(p, f"fiyat {fmt(price)}"))
                if price <= p.stop:
                    p.alerted = True
                    out.append(f"🔴 {name} stop seviyesine geldi: fiyat {fmt(price)}{u} ≤ stop {fmt(p.stop)}{u}\n"
                               f"Giriş {fmt(p.entry)} → %{(price / p.entry - 1) * 100:+.1f}. "
                               f"Kurala göre çıkış. Kapatmak için /kapat {p.id}")
        except Exception:
            continue  # veri alınamadı, sonraki turda tekrar dener
        store.save_position(p)
        if not p.alerted:
            out += news_check(store, p, now)
    return out


def open_position(store: Store, data, market, symbol, entry, stop=None, now=None, partial=False) -> Position:
    now = time.time() if now is None else now
    c = data.candles(market, symbol, "1d", 400)
    k = last_closed_index(market, c, now)
    if stop is None:
        cc = {key: v[:k + 1] for key, v in c.items()}   # sadece kapanmış mumlar
        st = strategy.evaluate(cc)
        atr = atr_series(cc["h"], cc["l"], cc["c"])[-1]
        if st.stop and st.stop < entry:
            stop = st.stop
        elif atr:
            stop = entry - strategy.TRAIL_ATR * atr
        else:
            raise ValueError("Stop hesaplanamadı, stop fiyatını kendin yaz: /pozisyon THYAO 330 318")
    p = Position(None, market, symbol, entry, stop, stop, entry, day_of(c["t"][k]), last_sync=now, partial=partial)
    p.id = store.add_position(p)
    return p


def status_text(store: Store, data) -> str:
    ps = store.positions()
    if not ps:
        return "Açık pozisyon yok. Eklemek için: /pozisyon THYAO 330"
    out = ["📂 Pozisyonlar"]
    for p in ps:
        name, u = display(p.symbol), unit(p.market, p.symbol)
        try:
            price = data.price(p.market, p.symbol)
            pnl = f"%{(price / p.entry - 1) * 100:+.1f}"
            dist = f"stopa %{(p.stop / price - 1) * 100:+.1f}"
        except Exception:
            price, pnl, dist = None, "-", "-"
        lock = (p.stop / p.entry - 1) * 100
        flag = "🔴 STOP GELDİ · " if p.alerted else ""
        if p.partial:
            part = (f"\n   kısmi kâr: {'✅ yarısı satıldı sayılır' if p.partial_done else f'{fmt(partial_target(p))}{u} bekleniyor'}")
        else:
            part = ""
        out.append(f"\n#{p.id} {flag}{name} · giriş {fmt(p.entry)}{u} → {fmt(price)}{u} ({pnl})\n"
                   f"   stop {fmt(p.stop)}{u} ({dist}) · stopta kalan sonuç %{lock:+.1f}\n"
                   f"   en yüksek kapanış {fmt(p.high_close)} · son güncelleme {p.last_day}{part}")
    out.append(f"\nKural: stop = en yüksek kapanış − {strategy.TRAIL_ATR:g} ATR, sadece yukarı gider. "
               "Satış kararı ve işlemi sana ait.")
    return "\n".join(out)
