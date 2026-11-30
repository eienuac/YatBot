"""/check raporu, grafik ve kombine alarm koşulları."""
import io
import re
from datetime import datetime

import strategy
from data import CycleCache, display, fmt, unit
from indicators import (adx, bb_width_series, bollinger, bollinger_series, ema_series, last_cross,
                        macd, macd_series, pct_change, rsi, rsi_series, sma, sma_series, stochastic,
                        volume_ratio)

INTERVALS = ("5m", "15m", "1h", "4h", "1d")
LOOKBACK = 400  # her analizde çekilen mum sayısı


# =====================================================================
# Kombine alarm koşulları:  rsi<30@4h  fiyat>ma200  macd>0  hacim>2
# =====================================================================
INDICATORS = {
    "fiyat": "Fiyat (son kapanış)",
    "rsi": "RSI(14), 0-100",
    "stoch": "Stochastic %K(14,3,3), 0-100",
    "macd": "MACD histogramı (>0 yükseliş momentumu)",
    "adx": "ADX(14) trend gücü, 0-100",
    "hacim": "Son kapanmış mum hacmi / 20 mum ortalaması",
    "bb": "Bollinger %B (0=alt bant, 1=üst bant)",
    "maN": "N periyotluk basit ortalama, ör. ma50, ma200",
    "emaN": "N periyotluk üstel ortalama, ör. ema21",
}
ALIASES = {"price": "fiyat", "f": "fiyat", "volume": "hacim", "vol": "hacim", "stochastic": "stoch"}
_NAME = r"(?:fiyat|price|f|rsi|stoch|stochastic|macd|adx|hacim|volume|vol|bb|e?ma\d{1,3})"
_COND = re.compile(rf"^({_NAME})(<=|>=|<|>)({_NAME}|-?\d+(?:[.,]\d+)?)(?:@(5m|15m|1h|4h|1d))?$")
MAX_CONDS = 5


class ConditionError(ValueError):
    pass


def _norm(name):
    return ALIASES.get(name, name)


def parse_conditions(tokens, default_interval="1d"):
    """['rsi', '<', '30@4h', 've', 'fiyat>ma200'] -> koşul listesi.
    Operatör etrafındaki boşluklar ve 've/and' kelimeleri tolere edilir."""
    s = " ".join(tokens).lower()
    s = re.sub(r"\s*(<=|>=|<|>)\s*", r"\1", s)
    s = re.sub(r"\s*@\s*", "@", s)
    parts = [p for p in s.split() if p not in ("ve", "and", "&", "&&", ",")]
    if not parts:
        raise ConditionError("En az bir koşul yaz, ör. rsi<30 fiyat>ma200")
    if len(parts) > MAX_CONDS:
        raise ConditionError(f"En fazla {MAX_CONDS} koşul olabilir.")
    conds = []
    for p in parts:
        m = _COND.match(p)
        if not m:
            raise ConditionError(f"'{p}' anlaşılamadı. Biçim: gösterge<değer@zaman, ör. rsi<30@4h")
        left, op, right, interval = m.groups()
        left = _norm(left)
        if re.fullmatch(r"-?\d+(?:[.,]\d+)?", right):
            right = float(right.replace(",", "."))
        else:
            right = _norm(right)
        for side in (left, right):
            if isinstance(side, str) and re.fullmatch(r"e?ma\d+", side):
                n = int(re.sub(r"\D", "", side))
                if not 2 <= n <= 300:
                    raise ConditionError("Ortalama uzunluğu 2 ile 300 arasında olmalı.")
        if left == right:
            raise ConditionError(f"'{p}': iki taraf aynı olamaz.")
        conds.append({"l": left, "op": op, "r": right, "i": interval or default_interval})
    return conds


def cond_text(c):
    r = c["r"] if isinstance(c["r"], str) else f"{c['r']:g}"
    return f"{c['l']}{c['op']}{r}@{c['i']}"


def value(name, c):
    """Mum verisinden bir göstergenin son değeri (hesaplanamazsa None)."""
    cl = c["c"]
    if not cl:
        return None
    if name == "fiyat":
        return cl[-1]
    if name == "rsi":
        return rsi(cl)
    if name == "stoch":
        st = stochastic(c["h"], c["l"], cl)
        return st[0] if st else None
    if name == "macd":
        m = macd(cl)
        return m[2] if m else None
    if name == "adx":
        a = adx(c["h"], c["l"], cl)
        return a[0] if a else None
    if name == "hacim":
        return volume_ratio(c["v"])
    if name == "bb":
        b = bollinger(cl)
        return b["pct_b"] if b else None
    if name.startswith("ema"):
        e = ema_series(cl, int(name[3:]))[-1]
        return e
    if name.startswith("ma"):
        return sma(cl, int(name[2:]))
    raise ConditionError(f"Bilinmeyen gösterge: {name}")


def _compare(lv, op, rv):
    return {"<": lv < rv, "<=": lv <= rv, ">": lv > rv, ">=": lv >= rv}[op]


def conditions_met(candles, conds):
    """Tek bir mum serisi üzerinde tüm koşullar sağlanıyor mu (backtest için, hepsi aynı zaman diliminde)."""
    for c in conds:
        lv = value(c["l"], candles)
        rv = c["r"] if isinstance(c["r"], float) else value(c["r"], candles)
        if lv is None or rv is None or not _compare(lv, c["op"], rv):
            return False
    return True


def eval_conditions(data, market, symbol, conds):
    """[(koşul, sol değer, sağ değer, sağlandı mı)] döner. Veri yetersizse sağlandı=None."""
    out = []
    for c in conds:
        cnd = data.candles(market, symbol, c["i"], LOOKBACK)
        lv = value(c["l"], cnd)
        rv = c["r"] if isinstance(c["r"], float) else value(c["r"], cnd)
        if lv is None or rv is None:
            out.append((c, lv, rv, None))
            continue
        out.append((c, lv, rv, _compare(lv, c["op"], rv)))
    return out


def fmt_val(name, v):
    if v is None:
        return "-"
    if name in ("rsi", "stoch", "adx"):
        return f"{v:.1f}"
    if name == "hacim":
        return f"{v:.2f}x"
    if name == "bb":
        return f"{v:.2f}"
    if name == "macd":
        return f"{v:+.4g}"
    return fmt(v)


def eval_lines(results):
    lines = []
    for c, lv, rv, met in results:
        icon = "✅" if met else ("❔" if met is None else "❌")
        right = fmt_val(c["r"], rv) if isinstance(c["r"], str) else f"{c['r']:g}"
        rname = f" ({c['r']}={right})" if isinstance(c["r"], str) else ""
        lines.append(f"{icon} {cond_text(c)} → {c['l']}={fmt_val(c['l'], lv)}{rname}")
    return lines


# =====================================================================
# /check raporu
# =====================================================================
def _pct(v):
    if v is None:
        return "-"
    return "%0.0" if abs(v) < 0.05 else f"%{v:+.1f}"


def _osc_zone(v, lo, hi):
    if v is None:
        return "veri yetersiz"
    if v < lo:
        return f"{v:.1f} · aşırı satım 🟢"
    if v > hi:
        return f"{v:.1f} · aşırı alım 🔴"
    return f"{v:.1f} · nötr ⚪"


def report(data, market, symbol):
    """(rapor metni, günlük mum verisi) döner."""
    data = data if isinstance(data, CycleCache) else CycleCache(data)
    u, name = unit(market, symbol), display(symbol)
    price = data.price(market, symbol)
    d1 = data.candles(market, symbol, "1d", LOOKBACK)
    h4 = data.candles(market, symbol, "4h", 200)
    h1 = data.candles(market, symbol, "1h", 200)
    c = d1["c"]
    crypto = market == "crypto"
    per_year = 365 if crypto else 252

    reg = strategy.regime_at(strategy.Prepared(d1), len(c) - 1) if len(c) > 60 else None
    out = [f"🔍 {name} · {fmt(price)}{u}", strategy.regime_line(reg),
           f"Değişim: 24s {_pct(data.daily_change(market, symbol))} · "
           f"7g {_pct(pct_change(c, 7 if crypto else 5))} · 30g {_pct(pct_change(c, 30 if crypto else 21))}"]
    year = c[-per_year:]
    if len(year) >= 20:
        hi, lo = max(year), min(year)
        out.append(f"52 hafta (kapanış): en yüksek {fmt(hi)} ({_pct((price / hi - 1) * 100)}) · "
                   f"en düşük {fmt(lo)} ({_pct((price / lo - 1) * 100)})")

    # ----- trend -----
    trend_up = trend_total = 0

    def vote(is_up):
        nonlocal trend_up, trend_total
        trend_up, trend_total = trend_up + bool(is_up), trend_total + 1

    out += ["", "📈 Trend (günlük)"]
    for n in (20, 50, 200):
        ma = sma(c, n)
        if ma is None:
            out.append(f"MA{n}: veri yetersiz")
            continue
        vote(price > ma)
        out.append(f"Fiyat MA{n} {'üstünde 🟢' if price > ma else 'altında 🔴'} "
                   f"(MA{n}={fmt(ma)}, {_pct((price / ma - 1) * 100)})")
    state, ago = last_cross(c[:-1], 50, 200)  # sadece kapanmış mumlar
    if state:
        vote(state == "up")
        kind = "golden cross 🟢 (MA50 > MA200)" if state == "up" else "death cross 🔴 (MA50 < MA200)"
        when = "" if ago is None else (" · son mumda oluştu" if ago == 0 else f" · {ago} mum önce oluştu")
        out.append(f"MA50/MA200: {kind}{when}")
    m = macd(c)
    if m:
        vote(m[2] > 0)
        out.append(f"MACD(12,26,9): histogram {'pozitif 🟢' if m[2] > 0 else 'negatif 🔴'}"
                   f"{' · MACD sinyalin üstünde' if m[0] > m[1] else ' · MACD sinyalin altında'}")
    a = adx(d1["h"], d1["l"], c)
    if a:
        vote(a[1] > a[2])
        strength = "güçlü trend" if a[0] >= 25 else ("trend gelişiyor" if a[0] >= 20 else "zayıf trend / yatay piyasa")
        direction = "+DI > -DI 🟢 (alıcılar baskın)" if a[1] > a[2] else "-DI > +DI 🔴 (satıcılar baskın)"
        out.append(f"ADX(14): {a[0]:.1f} · {strength} · {direction}")

    # ----- osilatörler -----
    out += ["", "📊 Aşırı alım / satım"]
    r = {lbl: rsi(cd["c"]) for lbl, cd in (("1s", h1), ("4s", h4), ("G", d1))}
    out.append(f"RSI(14) 1 saat: {_osc_zone(r['1s'], 30, 70)}")
    out.append(f"RSI(14) 4 saat: {_osc_zone(r['4s'], 30, 70)}")
    out.append(f"RSI(14) günlük: {_osc_zone(r['G'], 30, 70)}")
    st = stochastic(d1["h"], d1["l"], c)
    st4 = stochastic(h4["h"], h4["l"], h4["c"])
    if st:
        out.append(f"Stochastic günlük: %K {_osc_zone(st[0], 20, 80)}"
                   f"{' · %K > %D' if st[0] > st[1] else ' · %K < %D'}")
    if st4:
        out.append(f"Stochastic 4 saat: %K {_osc_zone(st4[0], 20, 80)}")
    b = bollinger(c)
    squeeze = False
    if b:
        if b["pct_b"] < 0:
            pos = "alt bandın ALTINDA 🟢 (aşırı satım olarak yorumlanır)"
        elif b["pct_b"] > 1:
            pos = "üst bandın ÜSTÜNDE 🔴 (aşırı alım olarak yorumlanır)"
        else:
            pos = f"bant içinde (%B={b['pct_b']:.2f})"
        out.append(f"Bollinger(20,2) günlük: {pos} · alt {fmt(b['lo'])} / üst {fmt(b['up'])}")
        widths = bb_width_series(c)[-120:]
        if len(widths) >= 60 and b["width"] <= min(widths) * 1.1:
            squeeze = True
            out.append("⚡ Bollinger bantları son 6 ayın en dar seviyesinde (sıkışma)")

    # ----- mum kalıpları -----
    import patterns
    found = patterns.detect(d1)
    if found:
        out += ["", "🕯️ Son mumda: " + ", ".join(found),
                "   (3 yıllık BIST/kripto testinde mum kalıplarının tek başına belirgin avantajı çıkmadı; bilgi amaçlı)"]

    # ----- destek / direnç -----
    sup, res = strategy.levels(d1)
    if sup or res:
        out += ["", "🧱 Destek / direnç (son 1 yılın tepe/dipleri)"]
        out += [f"Direnç: {fmt(x['price'])}{u} (%{(x['price'] / price - 1) * 100:+.1f}, {x['touches']} temas)"
                for x in reversed(res)]
        out += [f"Destek: {fmt(x['price'])}{u} (%{(x['price'] / price - 1) * 100:+.1f}, {x['touches']} temas)"
                for x in sup]

    # ----- hacim -----
    vr = volume_ratio(d1["v"])
    if vr is not None:
        tag = "yüksek 🔥" if vr >= 1.5 else ("düşük" if vr < 0.7 else "normal")
        out += ["", f"📦 Hacim: dünkü hacim 20 günlük ortalamanın {vr:.2f} katı · {tag}"]

    # ----- özet -----
    out += ["", "🧭 Özet"]
    if trend_total:
        ratio = trend_up / trend_total
        trend = "ağırlıklı yükseliş yönlü" if ratio >= 0.7 else ("ağırlıklı düşüş yönlü" if ratio <= 0.3 else "karışık")
        out.append(f"Trend göstergeleri: {trend_up}/{trend_total} yükseliş yönlü → {trend}.")
    oversold = [x for x, v in (("RSI 1s", r["1s"]), ("RSI 4s", r["4s"]), ("RSI günlük", r["G"])) if v is not None and v < 30]
    overbought = [x for x, v in (("RSI 1s", r["1s"]), ("RSI 4s", r["4s"]), ("RSI günlük", r["G"])) if v is not None and v > 70]
    if st and st[0] < 20:
        oversold.append("Stoch günlük")
    if st and st[0] > 80:
        overbought.append("Stoch günlük")
    if b and b["pct_b"] < 0:
        oversold.append("Bollinger")
    if b and b["pct_b"] > 1:
        overbought.append("Bollinger")
    if oversold:
        out.append(f"Aşırı satım sinyali veren: {', '.join(oversold)}.")
    if overbought:
        out.append(f"Aşırı alım sinyali veren: {', '.join(overbought)}.")
    if not oversold and not overbought:
        out.append("Osilatörlerin hiçbiri aşırı bölgede değil.")
    if a:
        if a[0] >= 25:
            out.append("ADX güçlü trend gösteriyor: bu durumda RSI/Stoch uzun süre aşırı bölgede kalabilir, "
                       "trend göstergeleri daha belirleyici.")
        elif a[0] < 20:
            out.append("ADX zayıf: piyasa yatay. Bu durumda RSI/Stoch/Bollinger dönüş sinyalleri daha anlamlı, "
                       "ortalama kesişimleri sık yanıltır.")
    if squeeze:
        out.append("Sıkışma genelde sert bir hareketten önce görülür, yönünü söylemez.")
    if vr is not None and vr >= 1.5:
        out.append("Hacim yüksek: son hareketin arkasında katılım var.")
    if not crypto:
        out.append("ℹ️ BIST verisi ~15 dk gecikmeli.")
    out.append("⚠️ Teknik göstergelerin özetidir, yatırım tavsiyesi değildir.")
    return "\n".join(out), d1


# =====================================================================
# Grafik
# =====================================================================
def chart(d1, title, bars=180, marks=None) -> bytes:
    """Günlük grafik PNG'si: fiyat + MA + Bollinger + destek/direnç, hacim, RSI, MACD.
    marks: {'Stop': fiyat, 'Hedef': fiyat} gibi ek yatay çizgiler."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    c = d1["c"]
    n = min(bars, len(c))
    sl = slice(len(c) - n, len(c))
    t = [datetime.fromtimestamp(x) for x in d1["t"]][sl]
    mas = {k: sma_series(c, k)[sl] for k in (20, 50, 200)}
    _, bu, bl = (s[sl] for s in bollinger_series(c))
    rs = rsi_series(c)[sl]
    _, _, hist = (s[sl] for s in macd_series(c))
    vol, opens, closes = d1["v"][sl], d1["o"][sl], c[sl]

    def clean(xs):
        return [float("nan") if x is None else x for x in xs]

    fig, ax = plt.subplots(4, 1, figsize=(10, 8.5), sharex=True,
                           gridspec_kw={"height_ratios": [3.2, 0.9, 1, 1]})
    p = ax[0]
    p.fill_between(t, clean(bl), clean(bu), color="#9aa5b1", alpha=0.18, label="Bollinger")
    p.plot(t, closes, color="#1f2933", lw=1.4, label="Fiyat")
    for k, col in ((20, "#e8a33d"), (50, "#2f80ed"), (200, "#c0392b")):
        p.plot(t, clean(mas[k]), color=col, lw=1.0, label=f"MA{k}")
    lo_vis, hi_vis = min(d1["l"][sl]), max(d1["h"][sl])
    pad = (hi_vis - lo_vis) * 0.08
    sup, res = strategy.levels(d1)
    for lv, col in [(x, "#27ae60") for x in sup] + [(x, "#c0392b") for x in res]:
        y = lv["price"]
        if lo_vis - pad <= y <= hi_vis + pad:
            p.axhline(y, color=col, ls="--", lw=0.9, alpha=0.75)
            p.text(t[-1], y, f" {fmt(y)} ({lv['touches']})", color=col, fontsize=7.5, va="center")
    for label, y in (marks or {}).items():
        if y:
            col = "#c0392b" if label == "Stop" else "#2f80ed"
            p.axhline(y, color=col, ls=":", lw=1.4)
            p.text(t[0], y, f"{label} {fmt(y)} ", color=col, fontsize=8, va="bottom", fontweight="bold")
    p.set_xlim(t[0], t[-1] + (t[-1] - t[0]) * 0.09)  # sağda seviye etiketlerine yer
    p.set_title(title, fontsize=12, loc="left")
    p.legend(loc="upper left", fontsize=8, ncol=5, frameon=False)
    p.grid(alpha=0.25)

    colors = ["#27ae60" if cl >= op else "#c0392b" for op, cl in zip(opens, closes)]
    ax[1].bar(t, vol, color=colors, width=0.8)
    ax[1].set_ylabel("Hacim", fontsize=8)
    ax[1].grid(alpha=0.25)
    ax[1].ticklabel_format(axis="y", style="sci", scilimits=(0, 0))

    ax[2].plot(t, clean(rs), color="#8e44ad", lw=1.1)
    for lvl, col in ((70, "#c0392b"), (30, "#27ae60")):
        ax[2].axhline(lvl, color=col, ls="--", lw=0.8)
    ax[2].set_ylim(0, 100)
    ax[2].set_ylabel("RSI", fontsize=8)
    ax[2].grid(alpha=0.25)

    h = clean(hist)
    ax[3].bar(t, h, color=["#27ae60" if x == x and x >= 0 else "#c0392b" for x in h], width=0.8)
    ax[3].axhline(0, color="#52606d", lw=0.6)
    ax[3].set_ylabel("MACD hist.", fontsize=8)
    ax[3].grid(alpha=0.25)
    ax[3].xaxis.set_major_formatter(mdates.DateFormatter("%d.%m.%y"))
    for a in ax:
        a.tick_params(labelsize=8)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110)
    plt.close(fig)
    return buf.getvalue()
