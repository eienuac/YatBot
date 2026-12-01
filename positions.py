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


# Pozisyon hangi stratejiyle alındıysa, backtestteki kuralıyla takip edilir.
KINDS = {
    "geri": {"label": "📉 geri çekilme (/alim)", "trail": strategy.TRAIL_ATR, "stop_atr": None, "hold": None},
    "kirilim": {"label": "🚀 kırılım (/kirilim)", "trail": strategy.TRAIL_ATR, "stop_atr": strategy.BO_STOP_ATR,
                "hold": None},
    "kisa": {"label": "⚡ kısa vade (/kisa)", "trail": strategy.SHORT_TRAIL_ATR,
             "stop_atr": strategy.SHORT_TRAIL_ATR, "hold": strategy.SHORT_MAX_HOLD},
}
KIND_WORDS = {"geri": "geri", "alim": "geri", "alım": "geri", "kirilim": "kirilim", "kırılım": "kirilim",
              "kisa": "kisa", "kısa": "kisa"}


def rule(p: Position):
    return KINDS.get(p.kind, KINDS["geri"])


def _touched_after_open(p: Position, day_ts, hourly):
    """Alış günü: günlük dip stopun altında ama dip alıştan önce mi oldu? Saatlik mumlara bakar.
    True = alıştan sonra stopa değdi · False = değmedi (dip alıştan önce) · None = bilinmiyor."""
    if hourly is None:
        return None
    try:
        h = hourly()
    except Exception:
        return None
    day = day_of(day_ts)
    after = [k for k, t in enumerate(h.get("t", [])) if day_of(t) == day and t + 3599 >= p.opened]
    if not after:
        return None
    return any(h["l"][k] <= p.stop for k in after)


def partial_target(p: Position):
    return p.entry + strategy.PARTIAL_R * (p.entry - p.initial_stop)


def _partial_msg(p, price_text):
    name, u = display(p.symbol), unit(p.market, p.symbol)
    t = partial_target(p)
    return (f"💰 {name} {strategy.PARTIAL_R:g}R kâr seviyesine geldi ({price_text} ≥ {fmt(t)}{u}, "
            f"%{(t / p.entry - 1) * 100:+.1f}).\nKurala göre pozisyonun YARISINI satma zamanı. "
            f"Kalan yarısı iz süren stopla devam ediyor (stop {fmt(p.stop)}{u}).")


def sync(p: Position, c, now, hourly=None) -> list[str]:
    """Henüz işlenmemiş kapanmış mumlarla stopu günceller. Bildirim mesajları döner.
    hourly: saatlik mumları veren fonksiyon (alış günü dibinin alıştan önce mi sonra mı olduğunu anlamak için)."""
    msgs, name, u = [], display(p.symbol), unit(p.market, p.symbol)
    r = rule(p)
    k = last_closed_index(p.market, c, now)
    atr = atr_series(c["h"], c["l"], c["c"])
    old_stop = p.stop
    for j in range(len(c["c"])):
        if j > k or day_of(c["t"][j]) <= p.last_day:
            continue
        if not p.alerted and c["l"][j] <= p.stop:  # bot kapalıyken stopa değmiş olabilir
            note, hit = "", True
            if p.opened and day_of(c["t"][j]) == day_of(p.opened):   # alış günü: dip alıştan önce olabilir
                after = _touched_after_open(p, c["t"][j], hourly)
                hit = after is not False
                if after is None:
                    note = "\n(Alış günü: günün dibi alıştan önce olmuş olabilir, saatlik veriden anlaşılamadı.)"
            if hit:
                p.alerted = True
                msgs.append(f"🔴 {name}: {day_of(c['t'][j])} günü fiyat stopa değdi "
                            f"(en düşük {fmt(c['l'][j])}{u} ≤ stop {fmt(p.stop)}{u}).\n"
                            f"Kurala göre çıkış. Kapatmak için /kapat {p.id}{note}")
        if p.partial and not p.partial_done and not p.alerted and c["h"][j] >= partial_target(p):
            p.partial_done = True  # bot kapalıyken kısmi kâr seviyesi görülmüş olabilir
            msgs.append(_partial_msg(p, f"{day_of(c['t'][j])} en yüksek {fmt(c['h'][j])}"))
        p.high_close = max(p.high_close, c["c"][j])
        if atr[j] is not None:
            p.stop = max(p.stop, p.high_close - r["trail"] * atr[j])
        p.last_day = day_of(c["t"][j])
        p.days += 1
        if not p.alerted and r["hold"] and p.days >= r["hold"]:
            p.alerted = True
            msgs.append(f"⏱ {name}: {r['hold']} işlem günü doldu ({r['label']} kuralı: en fazla {r['hold']} gün). "
                        f"Kurala göre çıkış: kapanış {fmt(c['c'][j])}{u} (girişe göre %{(c['c'][j] / p.entry - 1) * 100:+.1f}). "
                        f"Kapatmak için /kapat {p.id}")
        elif not p.alerted and r["hold"] is None and p.days == strategy.MAX_HOLD:
            msgs.append(f"ℹ️ {name}: {strategy.MAX_HOLD} işlem günüdür pozisyonda. Backtest ve simülasyon bu noktada "
                        "kapanıştan satar; iz süren stopla devam etmek senin kararın.")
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
                out += sync(p, data.candles(p.market, p.symbol, "1d", 120), now,
                            hourly=lambda: data.candles(p.market, p.symbol, "1h", 200))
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


def open_position(store: Store, data, market, symbol, entry, stop=None, now=None, partial=False,
                  kind="geri") -> Position:
    now = time.time() if now is None else now
    if kind not in KINDS:
        raise ValueError("Tür: geri, kirilim veya kisa")
    c = data.candles(market, symbol, "1d", 400)
    k = last_closed_index(market, c, now)
    if stop is None:
        cc = {key: v[:k + 1] for key, v in c.items()}   # sadece kapanmış mumlar
        atr = atr_series(cc["h"], cc["l"], cc["c"])[-1]
        st = strategy.evaluate(cc) if kind == "geri" else None
        if st is not None and st.stop and st.stop < entry:
            stop = st.stop                               # geri çekilme: desteğin 0.5 ATR altı
        elif atr:                                        # kırılım 2 ATR · kısa vade 1.5 ATR (backtestteki gibi)
            stop = entry - (KINDS[kind]["stop_atr"] or strategy.TRAIL_ATR) * atr
        else:
            raise ValueError("Stop hesaplanamadı, stop fiyatını kendin yaz: /pozisyon THYAO 330 318")
    p = Position(None, market, symbol, entry, stop, stop, entry, day_of(c["t"][k]), last_sync=now, partial=partial,
                 opened=now, kind=kind)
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
        r = rule(p)
        hold = f" · gün {p.days}/{r['hold']}" if r["hold"] else f" · {p.days} gün"
        out.append(f"\n#{p.id} {flag}{name} · {r['label']} · giriş {fmt(p.entry)}{u} → {fmt(price)}{u} ({pnl})\n"
                   f"   stop {fmt(p.stop)}{u} ({dist}) · stopta kalan sonuç %{lock:+.1f}\n"
                   f"   en yüksek kapanış {fmt(p.high_close)} · son güncelleme {p.last_day}{hold}{part}")
    out.append(f"\nKural: stop = en yüksek kapanış − {strategy.TRAIL_ATR:g} ATR (kısa vadede {strategy.SHORT_TRAIL_ATR:g} ATR "
               f"ve en fazla {strategy.SHORT_MAX_HOLD} gün), sadece yukarı gider. Satış kararı ve işlemi sana ait.")
    return "\n".join(out)
