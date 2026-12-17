"""Telegram komutlarının mantığı. Her fonksiyon (store, data, args) alır ve cevap metni döner."""
import re
import time

import analysis
import backtest
import news
import paper
import portfolio
import positions
import strategy
from data import INTERVALS, CycleCache, closed_day, closed_only, display, fmt, unit
from engine import CHANGE_WINDOWS, describe
from storage import Alert, Store


class UserError(Exception):
    """Kullanıcıya gösterilecek hata."""


HELP = """📋 KOMUTLAR

🔎 Fırsat bulma
/firsat — 77 BIST hissesi + 40 coin tara (geri çekilme + kırılım)
/firsat bist · /firsat kripto — sadece birini tara
/firsat otomatik 18:30 — her gün otomatik tara · /firsat kapat
/tara — sadece takip listeni tara

🔍 Tek hisse analizi (grafikli)
/alim THYAO — geri çekilme kurulumu: 5 şart + teyit + piyasa filtresi + grafik türü
/kirilim THYAO — günlük hacimli kırılım: kapanışta 55 günlük zirve + hacim
/kisa THYAO — kısa vade: 20 günlük zirve + hacim, birkaç gün - 2 hafta
/check THYAO — tüm göstergeler, destek/direnç, grafik türü
/backtest THYAO — tek sembolün strateji sonuçları
/backtest portfoy bist uzun 90 100000 — simülasyonun portföy backtesti
/backtest THYAO rsi<30 fiyat>ma200 — kendi koşullarını test et
/haber THYAO — son 7 günün haberlerini yapay zekâya yorumlat

🧪 Simülasyon (sanal bakiye, otomatik al-sat)
/sim baslat 50000 uzun hepsi — (bakiye · uzun/kisa · hepsi/bist/kripto · [ad]); en fazla 4 tane aynı anda
/sim (özet) · /sim durum AD · /sim gecmis AD · /sim durdur AD · /sim devam AD · /sim sifirla AD

📂 Pozisyon takibi (iz süren stop)
/pozisyon THYAO 330 — aldığını ekle, stop otomatik
/pozisyon THYAO 330 318 — stopu kendin belirle
/pozisyon THYAO 330 kismi — 1.5R'de "yarısını sat" bildirimi de gelsin
/pozisyonlar — durum · /kapat 1 [satış fiyatı] — takipten çıkar

🔔 Alarmlar
/alarm BTC > 100000 — fiyat eşiği
/degisim BTC -5 1h — 1 saatte %5 düşüş (1h, 4h, 24h)
/rsi THYAO < 30 4h — RSI eşiği
/kesisim BTC 50 200 1d — ortalama kesişimi
/kosul BTC rsi<30 fiyat>ma200 — birden fazla koşul · /gostergeler
/liste — alarmlar · /sil 3 · /sil hepsi

📊 Takip ve özet
/fiyat BTC THYAO — anlık fiyat
/takip BTC THYAO — listeye ekle · /cikar BTC
/ozet — özet şimdi · /ozet 09:00 — her gün · /ozet kapat

Kripto: BTC, ETH, SOL… · BIST: THYAO, ASELS…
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


# ---------------- /kosul ----------------
def cmd_kosul(store, data, args):
    _need(args, 2, "/kosul BTC rsi<30 fiyat>ma200")
    market, symbol = _resolve(data, args[0])
    try:
        conds = analysis.parse_conditions(args[1:])
    except analysis.ConditionError as e:
        raise UserError(f"{e}\n/gostergeler ile listeye bak.")
    a = Alert(None, "combo", market, symbol, {"conds": conds})
    # kurmadan önce koşulların şu anki durumunu göster
    results = analysis.eval_conditions(CycleCache(data), market, symbol, conds)
    missing = [analysis.cond_text(c) for c, lv, rv, met in results if met is None]
    if missing:
        raise UserError("Şu koşullar için yeterli veri yok: " + ", ".join(missing))
    msg = _add(store, a)
    return msg + "\n\nŞu anki durum:\n" + "\n".join(analysis.eval_lines(results))


def cmd_gostergeler(store, data, args):
    lines = [f"• {k} — {v}" for k, v in analysis.INDICATORS.items()]
    return ("🧰 /kosul göstergeleri\n" + "\n".join(lines) +
            "\n\nBiçim: gösterge<değer@zaman veya gösterge>gösterge@zaman"
            "\nZaman: 5m 15m 1h 4h 1d (yazmazsan 1d)"
            "\nÖrnekler:\n/kosul BTC rsi<30 fiyat>ma200"
            "\n/kosul ETH stoch<20@4h macd>0@4h"
            "\n/kosul THYAO bb<0 hacim>1.5 adx<20"
            "\n/kosul SOL ma50>ma200 rsi<40@1h"
            "\nKoşulların HEPSİ aynı anda sağlanınca bildirim gelir.")


# ---------------- /check ----------------
def check_report(data, text):
    """(rapor metni, grafik png, isim) döner."""
    market, symbol = _resolve(data, text)
    body, d1 = analysis.report(data, market, symbol)
    png = analysis.chart(d1, f"{display(symbol)} · günlük") if len(d1["c"]) >= 30 else None
    return body, png, display(symbol)


# ---------------- /alim, /tara ----------------
BENCH = {"bist": "XU100.IS", "crypto": "BTCUSDT"}


def bench_for(data, market, symbol, n=analysis.LOOKBACK):
    """Göreceli güç için karşılaştırma endeksi: BIST -> BIST 100, kripto -> BTC (sadece kapanmış günler)."""
    b = BENCH[market]
    if market == "crypto" and b == symbol:
        return None
    try:
        return closed_only(market, data.candles(market, b, "1d", n))
    except Exception:
        return None


def decided_note(market, d1):
    """Kararın hangi kapanmış güne göre verildiğini söyleyen satır."""
    day = closed_day(market, d1)
    last_open = len(closed_only(market, d1)["t"]) < len(d1["t"])
    return (f"\n🕒 Karar {day} kapanışına göre" + (" (bugünkü mum henüz kapanmadı; kapanınca güncellenir)." if last_open else ".")
            if day else "")


def news_section(store, market, symbol, context):
    """API anahtarı varsa haber analizini rapora ekler (3 saat önbellekli)."""
    if store is None or not news.enabled():
        return "", None
    try:
        n = news.get(store, market, symbol, context=context)
    except Exception as e:
        return f"\n\n📰 Haber analizi yapılamadı: {e}", None
    a = n["analysis"]
    txt = f"\n\n{news.short(n)} ({a['ilgili_haber_sayisi']} ilgili haber, {n['time']})\n{a['ozet']}"
    if news.blocks(n["decision"]):
        txt += "\n🚫 HABER_FILTRESI=engelle: bu hissede yeni alım sinyali bekletiliyor."
    return txt + f"\nDetay: /haber {display(symbol)}", n


def alim_report(data, text, store=None):
    market, symbol = _resolve(data, text)
    d1 = data.candles(market, symbol, "1d", analysis.LOOKBACK)
    st = strategy.evaluate(closed_only(market, d1), bench_for(data, market, symbol), market_filter=(market == "bist"))
    name, u = display(symbol), unit(market, symbol)
    body = strategy.format_setup(name, u, st, data.price(market, symbol), mom_warn=(market == "bist"))
    body += decided_note(market, d1)
    body += news_section(store, market, symbol, f"/alim kararı: {strategy.LABELS[st.verdict]}")[0]
    if market == "bist":
        body += "\nℹ️ BIST verisi ~15 dk gecikmeli."
    marks = {"Stop": st.stop} if st.verdict in ("uygun", "teyit", "piyasa") else None
    png = analysis.chart(d1, f"{name} · {strategy.LABELS[st.verdict].split(' ', 1)[1]}", marks=marks) if len(d1["c"]) >= 30 else None
    return body, png, name


def kirilim_report(data, text, store=None):
    market, symbol = _resolve(data, text)
    d1 = data.candles(market, symbol, "1d", analysis.LOOKBACK)
    b = strategy.evaluate_breakout(closed_only(market, d1), bench_for(data, market, symbol))
    name, u = display(symbol), unit(market, symbol)
    body = strategy.format_breakout(name, u, b, data.price(market, symbol), mom_warn=(market == "bist"))
    body += decided_note(market, d1)
    body += news_section(store, market, symbol, "kırılım sinyali " + ("VAR" if b.ok else "yok"))[0]
    if market == "bist":
        body += "\nℹ️ BIST verisi ~15 dk gecikmeli."
    marks = {"Stop": b.stop} if b.ok else None
    title = f"{name} · {'KIRILIM SİNYALİ' if b.ok else 'kırılım yok'}"
    png = analysis.chart(d1, title, marks=marks) if len(d1["c"]) >= 30 else None
    return body, png, name


def kisa_report(data, text, store=None):
    market, symbol = _resolve(data, text)
    d1 = data.candles(market, symbol, "1d", analysis.LOOKBACK)
    b = strategy.evaluate_short(closed_only(market, d1), bench_for(data, market, symbol))
    name, u = display(symbol), unit(market, symbol)
    body = strategy.format_short(name, u, b, data.price(market, symbol), mom_warn=(market == "bist"))
    body += decided_note(market, d1)
    body += news_section(store, market, symbol, "kısa vade sinyali " + ("VAR" if b.ok else "yok"))[0]
    if market == "bist":
        body += "\nℹ️ BIST verisi ~15 dk gecikmeli."
    marks = {"Stop": b.stop} if b.ok else None
    png = analysis.chart(d1, f"{name} · {'KISA VADE SİNYALİ' if b.ok else 'kısa vade: sinyal yok'}", marks=marks) \
        if len(d1["c"]) >= 30 else None
    return body, png, name


def cmd_tara(store, data, args):
    targets = [_resolve(data, a) for a in args[:15]] if args else store.watchlist()
    if not targets:
        raise UserError("Takip listen boş. /takip BTC THYAO ile ekle veya /tara BTC THYAO yaz.")
    order = ["uygun", "piyasa", "teyit", "izle", "yok", "veri"]
    rows = []
    benches = {}
    for market, symbol in targets:
        try:
            if market not in benches:
                benches[market] = bench_for(data, market, None)
            d1 = closed_only(market, data.candles(market, symbol, "1d", analysis.LOOKBACK))
            st = strategy.evaluate(d1, benches[market], market_filter=(market == "bist"))
            bo = strategy.evaluate_breakout(d1, benches[market])
        except Exception:
            rows.append((len(order), f"⚠️ {display(symbol)}: veri alınamadı"))
            continue
        missing = [x.name for x in st.checks if x.required and not x.ok]
        extra = f" · eksik: {', '.join(missing)}" if missing and st.verdict != "veri" else ""
        reg = strategy.REGIMES.get(st.regime, ("❔",))[0].split(" ")[0]
        kir = " · 🚀 kırılım" if bo.ok else ""
        rank = 0 if bo.ok else order.index(st.verdict)
        rows.append((rank, f"{strategy.LABELS[st.verdict].split(' ')[0]} {display(symbol)} {reg}{kir}{extra}"))
    rows.sort(key=lambda r: r[0])
    return ("🔎 Alım kurulumu taraması (günlük)\n" + "\n".join(r[1] for r in rows) +
            "\n\nGeri çekilme: ✅ uygun · 🟡 teyit/piyasa bekliyor · 🟠 1 şart eksik · ❌ uygun değil"
            "\nGrafik: 📈 yükselen · ↔️ yatay · 🔀 karışık · 📉 düşen · 🚀 kırılım sinyali var"
            "\nDetay: /alim SEMBOL · /kirilim SEMBOL. ⚠️ Yatırım tavsiyesi değildir.")


# ---------------- /backtest ----------------
def cmd_backtest(store, data, args):
    _need(args, 1, "/backtest THYAO · /backtest THYAO rsi<30 · /backtest portfoy bist uzun 90 100000")
    if args[0].lower() in ("portfoy", "portföy"):
        if len(args) > 5:
            raise UserError("Kullanım /backtest portfoy [bist|kripto|hepsi] [uzun|kisa] [gün] [bakiye]")
        market = args[1].lower() if len(args) > 1 else "bist"
        mode = args[2].lower() if len(args) > 2 else "uzun"
        try:
            days = int(args[3]) if len(args) > 3 else portfolio.DEFAULT_DAYS
            cash = parse_number(args[4]) if len(args) > 4 else 100000
            return portfolio.report(portfolio.run(store, data, market, mode, days, cash))
        except (ValueError, LookupError) as e:
            raise UserError(str(e)) from e
    market, symbol = _resolve(data, args[0])
    c = data.candles(market, symbol, "1d", 1300)  # BIST ~5 yıl (4 yıl test + ısınma), kripto en fazla 1000 gün
    name = display(symbol)
    if len(args) == 1:
        return backtest.strategy_report(name, c, bench_for(data, market, symbol, 1300), market_filter=(market == "bist"))
    try:
        conds = analysis.parse_conditions(args[1:])
    except analysis.ConditionError as e:
        raise UserError(str(e))
    if any(x["i"] != "1d" for x in conds):
        raise UserError("Backtest sadece günlük (1d) koşullarla çalışır, @4h gibi zaman yazma.")
    return backtest.conditions_report(name, c, conds)


# ---------------- /pozisyon ----------------
def cmd_pozisyon(store, data, args):
    _need(args, 2, "/pozisyon THYAO 330  ·  /pozisyon THYAO 330 318 (stop)  ·  /pozisyon THYAO 330 kismi  ·  "
                   "/pozisyon THYAO 330 kisa (veya kirilim)")
    partial = any(a.lower() in ("kismi", "kısmi") for a in args[2:])
    kinds = [positions.KIND_WORDS[a.lower()] for a in args[2:] if a.lower() in positions.KIND_WORDS]
    kind = kinds[0] if kinds else "geri"
    args = [a for a in args if a.lower() not in ("kismi", "kısmi") and a.lower() not in positions.KIND_WORDS]
    market, symbol = _resolve(data, args[0])
    entry = parse_number(args[1])
    stop = parse_number(args[2]) if len(args) > 2 else None
    if entry <= 0 or (stop is not None and not 0 < stop < entry):
        raise UserError("Stop, giriş fiyatından küçük ve pozitif olmalı.")
    try:
        p = positions.open_position(store, data, market, symbol, entry, stop, partial=partial, kind=kind)
    except ValueError as e:
        raise UserError(str(e))
    u = unit(market, symbol)
    r = positions.KINDS[kind]
    how = {"geri": "/alim kurallarına göre (desteğin 0.5 ATR altı)",
           "kirilim": f"kırılım kuralına göre (giriş − {strategy.BO_STOP_ATR:g} ATR)",
           "kisa": f"kısa vade kuralına göre (giriş − {strategy.SHORT_TRAIL_ATR:g} ATR)"}[kind]
    hold = (f" En fazla {r['hold']} işlem günü: süre dolunca 'çıkış' bildirimi gelir." if r["hold"] else "")
    return (f"✅ Pozisyon #{p.id}: {display(symbol)} giriş {fmt(entry)}{u} · {r['label']}\n"
            f"Başlangıç stopu: {fmt(p.stop)}{u} (%{(p.stop / entry - 1) * 100:+.1f})"
            f"{'' if stop else ' · ' + how}\n\n"
            f"Her gün kapanıştan sonra stop, en yüksek kapanışın {r['trail']:g} ATR altına "
            f"yükseltilecek (asla inmez). Fiyat stopa gelince haber vereceğim.{hold}\n"
            + ("" if kinds else "/kisa veya /kirilim sinyaliyle aldıysan sonuna 'kisa' / 'kirilim' yaz: "
                                 "o stratejinin test edilen stop ve süre kuralı uygulanır.\n")
            + (f"\n💰 Kısmi kâr: fiyat {fmt(positions.partial_target(p))}{u} "
               f"(%{(positions.partial_target(p) / entry - 1) * 100:+.1f}, {strategy.PARTIAL_R:g}R) olunca "
               "'yarısını sat' bildirimi gelecek.\n" if partial else "")
            + f"Durum: /pozisyonlar · takipten çıkarmak: /kapat {p.id}")


def cmd_pozisyonlar(store, data, args):
    return positions.status_text(store, data)


def cmd_kapat(store, data, args):
    _need(args, 1, "/kapat 1  veya  /kapat 1 345 (satış fiyatı)")
    try:
        pid = int(args[0].lstrip("#"))
    except ValueError:
        raise UserError("Pozisyon numarası yaz, ör. /kapat 1")
    p = store.delete_position(pid)
    if not p:
        raise UserError(f"#{pid} numaralı pozisyon yok. /pozisyonlar ile bak.")
    msg = f"📁 Pozisyon #{pid} ({display(p.symbol)}) takipten çıkarıldı."
    if len(args) > 1:
        exit_price = parse_number(args[1])
        msg += f"\nSonuç: {fmt(p.entry)} → {fmt(exit_price)} · %{(exit_price / p.entry - 1) * 100:+.1f}"
    return msg


# ---------------- /haber ----------------
def cmd_haber(store, data, args):
    _need(args, 1, "/haber THYAO")
    if not news.enabled():
        raise UserError("Haber analizi kapalı (HABER_FILTRESI=kapali veya HABER_ANALIZ=yapayzeka ama "
                        "ANTHROPIC_API_KEY yok). .env dosyasını kontrol et.")
    market, symbol = _resolve(data, args[0])
    refresh = len(args) > 1 and args[1].lower() in ("yenile", "guncelle", "güncelle")
    d1 = closed_only(market, data.candles(market, symbol, "1d", analysis.LOOKBACK))
    st = strategy.evaluate(d1, bench_for(data, market, symbol), market_filter=(market == "bist"))
    bo = strategy.evaluate_breakout(d1)
    ctx = f"/alim: {strategy.LABELS[st.verdict]} · kırılım: {'var' if bo.ok else 'yok'}"
    try:
        n = news.get(store, market, symbol, context=ctx, refresh=refresh)
    except Exception as e:
        raise UserError(f"Haber analizi yapılamadı: {e}")
    return news.format_news(display(symbol), n) + f"\n\nYeniden analiz için: /haber {display(symbol)} yenile"


# ---------------- /sim ----------------
SIM_USAGE = ("Kullanım (en fazla 4 simülasyon aynı anda):\n"
             "/sim baslat 50000 uzun hepsi — bakiye · mod (uzun / kisa) · piyasa (hepsi / bist / kripto) · [ad]\n"
             "/sim — hepsinin özeti\n/sim durum AD · /sim gecmis AD · /sim durdur AD · /sim devam AD · /sim sifirla AD\n"
             "AD yerine sıra numarası da yazılabilir (1, 2…). Tek simülasyon varsa AD gerekmez.")


def _sim_pick(store, args, verb):
    """Komuttaki ADı çözer; tek simülasyon varsa onu seçer."""
    all_ = paper.ids(store)
    if not all_:
        raise UserError("Simülasyon yok.\n" + SIM_USAGE)
    if args:
        sid = paper.resolve(store, args[0])
        if not sid:
            raise UserError(f"'{args[0]}' adında simülasyon yok. Var olanlar: {', '.join(all_)}")
        return sid
    if len(all_) == 1:
        return all_[0]
    raise UserError(f"Hangisi? Birden fazla simülasyon var: {', '.join(all_)}\nÖrnek: /sim {verb} {all_[0]}")


def cmd_sim(store, data, args):
    sub = args[0].lower() if args else ""
    rest = args[1:]
    if sub == "":
        return paper.summary_text(store, data) or paper.status_text(store, data)
    if sub == "baslat":
        cash = parse_number(rest[0]) if rest else 50000.0
        mode = rest[1].lower().replace("ı", "i") if len(rest) > 1 else "uzun"
        market = rest[2].lower() if len(rest) > 2 else "hepsi"
        name = rest[3] if len(rest) > 3 else None
        try:
            s = paper.start(store, data, cash, mode, market, name=name)
        except ValueError as e:
            raise UserError(f"{e}\n{SIM_USAGE}")
        u = paper.currency(s)
        others = [i for i in paper.ids(store) if i != s["id"]]
        return (f"🧪 Simülasyon [{s['id']}] başladı: {cash:,.0f}{u} sanal bakiye\n{paper.MODES[mode]['label']} · piyasa: {market}\n\n"
                "İlk tarama birkaç dakika içinde son kapanmış güne göre yapılır, sonra her gün mumlar kapanınca "
                "(BIST ~18:30, kripto 03:00) tekrarlanır. Her alım-satım buraya bildirilir.\n"
                "Stoplar her dakika kontrol edilir; bilgisayar kapalı kalırsa açılınca aradaki süre oynatılır.\n"
                f"Durum: /sim durum {s['id']}" + (f"\nDiğer simülasyonlar da çalışmaya devam ediyor: {', '.join(others)}" if others else ""))
    if sub == "durum":
        if not rest and len(paper.ids(store)) > 1:
            return paper.summary_text(store, data)
        return paper.status_text(store, data, sid=_sim_pick(store, rest, "durum") if paper.ids(store) else None)
    if sub in ("gecmis", "geçmiş"):
        return paper.history_text(store, sid=_sim_pick(store, rest, "gecmis"))
    if sub in ("durdur", "devam"):
        sid = _sim_pick(store, rest, sub)
        s = paper.load(store, sid)
        if sub == "devam" and not s["active"]:
            s["resume_at"] = time.time()   # duraklatılan günlerin sinyalleri alınmaz (stoplar yine işlenir)
        s["active"] = sub == "devam"
        paper.save(store, s)
        return (f"▶️ [{sid}] devam ediyor." if s["active"]
                else f"⏸ [{sid}] durduruldu (pozisyonlar korunur, /sim devam {sid}).")
    if sub in ("sifirla", "sıfırla", "sil"):
        if rest and rest[0].lower() == "hepsi":
            for i in paper.ids(store):
                paper.delete(store, i)
            return "🗑 Bütün simülasyonlar silindi. Yeniden: /sim baslat 50000 uzun hepsi"
        sid = _sim_pick(store, rest, "sifirla")
        paper.delete(store, sid)
        return f"🗑 [{sid}] silindi. Diğerleri etkilenmez. Yeniden: /sim baslat 50000 uzun hepsi"
    raise UserError(SIM_USAGE)
