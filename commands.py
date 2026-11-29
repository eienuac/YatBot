"""Telegram komutlarının mantığı. Her fonksiyon (store, data, args) alır ve cevap metni döner."""
import re

from data import INTERVALS, CycleCache, display, fmt, unit
from engine import CHANGE_WINDOWS, RSI_PERIOD, describe
from indicators import last_cross, ma_state, macd, pct_change, rsi, sma
from storage import Alert, Store


class UserError(Exception):
    """Kullanıcıya gösterilecek hata."""


HELP = """📋 Komutlar

🔔 Alarmlar
/alarm BTC > 100000 — fiyat eşiği (yön yazmazsan otomatik seçilir)
/alarm THYAO < 300
/degisim BTC -5 1h — 1 saatte %5 düşerse (pencere: 1h, 4h, 24h)
/degisim THYAO 3 24h — 24 saatte %3 yükselirse
/rsi BTC < 30 4h — RSI(14) eşiği (mum: 5m, 15m, 1h, 4h, 1d)
/kesisim BTC 50 200 1d — hareketli ortalama kesişimi
/liste — alarmlar   /sil 3 — alarm sil   /sil hepsi

🔍 Analiz
/check THYAO — RSI, ortalamalar, kesişim, MACD tek mesajda

📊 Takip ve özet
/fiyat BTC — anlık fiyat
/takip BTC ETH THYAO — özet listesine ekle   /cikar BTC
/ozet — özeti şimdi gönder
/ozet 09:00 — her gün bu saatte gönder   /ozet kapat

Kripto: BTC, ETH, SOL… (USDT paritesi) · BIST: THYAO, ASELS…
⚠️ Yatırım tavsiyesi değildir, veriler gecikmeli/hatalı olabilir."""

OPS = {">": ">", ">=": ">", "ust": ">", "üst": ">", "<": "<", "<=": "<", "alt": "<"}


def parse_number(s: str) -> float:
    """'100000', '0,5', '0.5', '1.250,75' kabul eder."""
    t = s.strip().replace("%", "").replace("$", "").replace("₺", "")
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        raise UserError(f"'{s}' bir sayı değil.")


def _resolve(data, text):
    try:
        return data.resolve(text)
    except LookupError as e:
        raise UserError(str(e))


def _need(args, n, usage):
    if len(args) < n:
        raise UserError(f"Kullanım: {usage}")


def _add(store, a):
    a.id = store.add_alert(a)
    return f"✅ Alarm #{a.id} kuruldu: {describe(a)}"


def cmd_alarm(store: Store, data, args):
    usage = "/alarm BTC > 100000"
    _need(args, 2, usage)
    market, symbol = _resolve(data, args[0])
    if len(args) >= 3:
        op = OPS.get(args[1].lower())
        if not op:
            raise UserError(f"Yön '>' veya '<' olmalı. {usage}")
        value = parse_number(args[2])
    else:  # yön yazılmadıysa güncel fiyata göre seç
        value = parse_number(args[1])
        op = ">" if value > data.price(market, symbol) else "<"
    if value <= 0:
        raise UserError("Fiyat pozitif olmalı.")
    return _add(store, Alert(None, "price", market, symbol, {"op": op, "value": value}))


def cmd_degisim(store, data, args):
    usage = "/degisim BTC -5 1h"
    _need(args, 2, usage)
    market, symbol = _resolve(data, args[0])
    pct = parse_number(args[1])
    window = args[2].lower() if len(args) > 2 else "24h"
    if window not in CHANGE_WINDOWS:
        raise UserError(f"Pencere şunlardan biri olmalı: {', '.join(CHANGE_WINDOWS)}")
    if pct == 0:
        raise UserError("Yüzde 0 olamaz. Düşüş için eksi (-5), yükseliş için artı (5) yaz.")
    return _add(store, Alert(None, "change", market, symbol, {"pct": pct, "window": window}))


def cmd_rsi(store, data, args):
    usage = "/rsi BTC < 30 4h"
    _need(args, 3, usage)
    market, symbol = _resolve(data, args[0])
    op = OPS.get(args[1].lower())
    if not op:
        raise UserError(f"Yön '>' veya '<' olmalı. {usage}")
    value = parse_number(args[2])
    if not 0 < value < 100:
        raise UserError("RSI değeri 0 ile 100 arasında olmalı.")
    interval = args[3].lower() if len(args) > 3 else "1h"
    if interval not in INTERVALS:
        raise UserError(f"Mum aralığı şunlardan biri olmalı: {', '.join(INTERVALS)}")
    return _add(store, Alert(None, "rsi", market, symbol,
                             {"op": op, "value": value, "interval": interval}))


def cmd_kesisim(store, data, args):
    usage = "/kesisim BTC 50 200 1d"
    _need(args, 3, usage)
    market, symbol = _resolve(data, args[0])
    try:
        fast, slow = int(args[1]), int(args[2])
    except ValueError:
        raise UserError(f"Ortalama uzunlukları tam sayı olmalı. {usage}")
    if not 1 < fast < slow <= 500:
        raise UserError("Hızlı ortalama yavaştan küçük olmalı (ör. 50 200), en fazla 500.")
    interval = args[3].lower() if len(args) > 3 else "1d"
    if interval not in INTERVALS:
        raise UserError(f"Mum aralığı şunlardan biri olmalı: {', '.join(INTERVALS)}")
    return _add(store, Alert(None, "cross", market, symbol,
                             {"fast": fast, "slow": slow, "interval": interval}))


def cmd_liste(store, data, args):
    alerts = store.alerts()
    if not alerts:
        return "Henüz alarm yok. /yardim ile örneklere bak."
    lines = [f"#{a.id} · {describe(a)}" + ("" if a.armed else " (tetiklendi, koşul bozulunca yeniden kurulur)")
             for a in alerts]
    return "🔔 Alarmların:\n" + "\n".join(lines)


def cmd_sil(store, data, args):
    _need(args, 1, "/sil 3  veya  /sil hepsi")
    if args[0].lower() == "hepsi":
        return f"🗑 {store.delete_all_alerts()} alarm silindi."
    try:
        alert_id = int(args[0].lstrip("#"))
    except ValueError:
        raise UserError("Alarm numarası yaz, ör. /sil 3")
    if not store.delete_alert(alert_id):
        raise UserError(f"#{alert_id} numaralı alarm yok. /liste ile bak.")
    return f"🗑 Alarm #{alert_id} silindi."


def _line(data, market, symbol):
    p = data.price(market, symbol)
    ch = data.daily_change(market, symbol)
    ok = "" if ch is None else (" 🟢" if ch >= 0 else " 🔴") + f" %{ch:+.2f}"
    return f"{display(symbol)}: {fmt(p)}{unit(market, symbol)}{ok}"


def cmd_fiyat(store, data, args):
    _need(args, 1, "/fiyat BTC")
    return "\n".join(_line(data, *_resolve(data, a)) for a in args[:10])


def cmd_takip(store, data, args):
    _need(args, 1, "/takip BTC ETH THYAO")
    added = []
    for a in args:
        market, symbol = _resolve(data, a)
        store.watch(market, symbol)
        added.append(display(symbol))
    return f"👀 Takip listesine eklendi: {', '.join(added)}"


def cmd_cikar(store, data, args):
    _need(args, 1, "/cikar BTC")
    market, symbol = _resolve(data, args[0])
    if not store.unwatch(market, symbol):
        raise UserError(f"{display(symbol)} takip listesinde yok.")
    return f"{display(symbol)} takip listesinden çıkarıldı."


def summary_text(store, data):
    wl = store.watchlist()
    if not wl:
        return "Takip listen boş. /takip BTC THYAO ile ekle."
    lines = []
    for market, symbol in wl:
        try:
            lines.append(_line(data, market, symbol))
        except Exception:
            lines.append(f"{display(symbol)}: veri alınamadı")
    return "☀️ Günlük özet\n" + "\n".join(lines) + f"\n\n🔔 Aktif alarm: {len(store.alerts())}"


def parse_time(s: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", s.strip())
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise UserError("Saat SS:DD biçiminde olmalı, ör. /ozet 09:00")
    return int(m[1]), int(m[2])


# ---------------- /check ----------------
def _rsi_line(label, r):
    if r is None:
        return f"{label}: veri yetersiz"
    if r < 30:
        zone = "aşırı satım bölgesi 🟢"
    elif r > 70:
        zone = "aşırı alım bölgesi 🔴"
    else:
        zone = "nötr ⚪"
    return f"{label}: {r:.1f} · {zone}"


def _pct(v):
    if v is None:
        return "-"
    return "%0.0" if abs(v) < 0.05 else f"%{v:+.1f}"


def analyze(data, market, symbol) -> str:
    data = CycleCache(data)
    u, name = unit(market, symbol), display(symbol)
    price = data.price(market, symbol)
    d1 = data.closes(market, symbol, "1d", 400)
    h4 = data.closes(market, symbol, "4h", 200)
    h1 = data.closes(market, symbol, "1h", 200)
    per_year = 365 if market == "crypto" else 252  # BIST'te yılda ~252 işlem günü

    ch24 = data.daily_change(market, symbol)
    out = [f"🔍 {name} · {fmt(price)}{u}",
           f"Değişim: 24s {_pct(ch24)} · 7g {_pct(pct_change(d1, 7 if market == 'crypto' else 5))}"
           f" · 30g {_pct(pct_change(d1, 30 if market == 'crypto' else 21))}"]
    year = d1[-per_year:]
    if len(year) >= 20:
        hi, lo = max(year), min(year)
        out.append(f"52 hafta (kapanış): en yüksek {fmt(hi)} ({_pct((price / hi - 1) * 100)})"
                   f" · en düşük {fmt(lo)} ({_pct((price / lo - 1) * 100)})")

    out += ["", f"📊 RSI({RSI_PERIOD})",
            _rsi_line("1 saat", rsi(h1)), _rsi_line("4 saat", rsi(h4)), _rsi_line("Günlük", rsi(d1))]

    out += ["", "📈 Trend (günlük)"]
    up = total = 0
    for n in (20, 50, 200):
        ma = sma(d1, n)
        if ma is None:
            out.append(f"MA{n}: veri yetersiz")
            continue
        above = price > ma
        up, total = up + above, total + 1
        out.append(f"Fiyat MA{n} {'üstünde 🟢' if above else 'altında 🔴'} "
                   f"(MA{n}={fmt(ma)}, {_pct((price / ma - 1) * 100)})")

    state, ago = last_cross(d1[:-1], 50, 200)  # sadece kapanmış mumlar
    if state:
        up, total = up + (state == "up"), total + 1
        kind = "golden cross 🟢 (MA50 > MA200)" if state == "up" else "death cross 🔴 (MA50 < MA200)"
        when = "" if ago is None else (" · son mumda oluştu" if ago == 0 else f" · {ago} gün önce oluştu")
        out.append(f"MA50/MA200: {kind}{when}")
    else:
        out.append("MA50/MA200: veri yetersiz")

    m = macd(d1)
    if m:
        pos = m[2] > 0
        up, total = up + pos, total + 1
        out.append(f"MACD(12,26,9): histogram {'pozitif 🟢' if pos else 'negatif 🔴'}")

    out += ["", "🧭 Özet"]
    if total:
        if up / total >= 0.7:
            trend = "ağırlıklı yükseliş yönlü"
        elif up / total <= 0.3:
            trend = "ağırlıklı düşüş yönlü"
        else:
            trend = "karışık"
        out.append(f"Trend göstergelerinin {up}/{total}'i yükseliş yönlü → {trend}.")
    notes = [f"{lbl} RSI {'aşırı satım' if r < 30 else 'aşırı alım'} bölgesinde"
             for lbl, r in (("1 saatlik", rsi(h1)), ("4 saatlik", rsi(h4)), ("Günlük", rsi(d1)))
             if r is not None and (r < 30 or r > 70)]
    out.append((". ".join(notes) + ".") if notes else "RSI hiçbir zaman diliminde aşırı bölgede değil.")
    if market == "bist":
        out.append("ℹ️ BIST verisi ~15 dk gecikmeli.")
    out.append("⚠️ Teknik göstergelerin özetidir, yatırım tavsiyesi değildir.")
    return "\n".join(out)


def cmd_check(store, data, args):
    _need(args, 1, "/check THYAO")
    return "\n\n━━━━━━━━━━\n\n".join(analyze(data, *_resolve(data, a)) for a in args[:3])
