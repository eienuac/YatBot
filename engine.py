"""Alarm değerlendirme motoru."""
import logging

import analysis
from data import CycleCache, display, fmt, unit
from indicators import ma_state, pct_change, rsi
from storage import Alert, Store

log = logging.getLogger(__name__)

COOLDOWN = 3600  # aynı alarm en fazla saatte bir bildirir
# yüzde değişim penceresi -> (mum aralığı, mum sayısı)
CHANGE_WINDOWS = {"1h": ("5m", 12), "4h": ("15m", 16), "24h": ("1h", 24)}
RSI_PERIOD = 14


def describe(a: Alert) -> str:
    p, name = a.params, display(a.symbol)
    if a.kind == "price":
        yon = "üstüne çıkınca" if p["op"] == ">" else "altına düşünce"
        return f"{name} {fmt(p['value'])}{unit(a.market, a.symbol)} {yon}"
    if a.kind == "change":
        yon = "yükselince" if p["pct"] > 0 else "düşünce"
        return f"{name} {p['window']} içinde %{abs(p['pct']):g} {yon}"
    if a.kind == "rsi":
        yon = "üstüne çıkınca" if p["op"] == ">" else "altına düşünce"
        return f"{name} RSI({RSI_PERIOD}, {p['interval']}) {p['value']:g} {yon}"
    if a.kind == "cross":
        return f"{name} MA{p['fast']}/MA{p['slow']} kesişiminde ({p['interval']})"
    if a.kind == "combo":
        return f"{name}: " + " VE ".join(analysis.cond_text(c) for c in p["conds"]) + " olunca"
    return a.kind


def _edge(a: Alert, met: bool, now: float) -> bool:
    """Koşul yeni sağlandıysa True. Koşul bozulunca alarm yeniden kurulur."""
    if not met:
        a.armed = True
        return False
    if a.armed and (a.last_fired is None or now - a.last_fired >= COOLDOWN):
        a.armed, a.last_fired = False, now
        return True
    return False


def evaluate(a: Alert, data, now: float) -> str | None:
    p, name, u = a.params, display(a.symbol), unit(a.market, a.symbol)

    if a.kind == "price":
        v = data.price(a.market, a.symbol)
        met = v >= p["value"] if p["op"] == ">" else v <= p["value"]
        if _edge(a, met, now):
            return f"🔔 {describe(a)}\nGüncel fiyat: {fmt(v)}{u}"

    elif a.kind == "change":
        interval, n = CHANGE_WINDOWS[p["window"]]
        ch = pct_change(data.closes(a.market, a.symbol, interval, n + 1), n)
        if ch is None:
            return None
        met = ch >= p["pct"] if p["pct"] > 0 else ch <= p["pct"]
        if _edge(a, met, now):
            v = data.price(a.market, a.symbol)
            return f"{'📈' if ch > 0 else '📉'} {name} son {p['window']}: %{ch:+.2f}\nGüncel fiyat: {fmt(v)}{u}"

    elif a.kind == "rsi":
        r = rsi(data.closes(a.market, a.symbol, p["interval"], 200), RSI_PERIOD)
        if r is None:
            return None
        met = r >= p["value"] if p["op"] == ">" else r <= p["value"]
        if _edge(a, met, now):
            return f"📊 {describe(a)}\nRSI şu an: {r:.1f}"

    elif a.kind == "cross":
        closes = data.closes(a.market, a.symbol, p["interval"], p["slow"] + 2)[:-1]  # sadece kapanmış mumlar
        state = ma_state(closes, p["fast"], p["slow"])
        if state is None:
            return None
        prev, a.state = a.state, state
        if prev is not None and prev != state:
            tur = "🟢 Yukarı kesişim (golden cross)" if state == "up" else "🔴 Aşağı kesişim (death cross)"
            return f"{tur}: {name} MA{p['fast']} / MA{p['slow']} ({p['interval']})\nSon kapanış: {fmt(closes[-1])}{u}"

    elif a.kind == "combo":
        results = analysis.eval_conditions(data, a.market, a.symbol, p["conds"])
        if any(met is None for *_, met in results):
            return None  # veri yetersizse karar verme
        if _edge(a, all(met for *_, met in results), now):
            return f"🎯 {name}: tüm koşullar sağlandı\n" + "\n".join(analysis.eval_lines(results))
    return None


def run_checks(store: Store, src, now: float) -> list[str]:
    data, out = CycleCache(src), []
    for a in store.alerts():
        try:
            msg = evaluate(a, data, now)
        except Exception as e:  # bir sembolün hatası diğerlerini durdurmasın
            log.warning("Alarm %s kontrol edilemedi: %s", a.id, e)
            continue
        store.save_state(a)
        if msg:
            out.append(f"{msg}\n(alarm #{a.id})")
    return out
