"""Piyasa taraması: /alim kurallarına uyan sembolleri bulur."""
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

import news
import strategy
from data import adjust_splits, closed_only, display, fmt, unit

log = logging.getLogger(__name__)
TZ = ZoneInfo("Europe/Istanbul")

# Hacimli BIST hisseleri (Kasım 2026'da Yahoo'da doğrulandı). İstediğin gibi ekle/çıkar.
BIST_UNIVERSE = """
AEFES AGHOL AKBNK AKSA AKSEN ALARK ALFAS ANSGR ARCLK ASELS ASTOR BIMAS BRSAN BRYAT BTCIM
CCOLA CIMSA CLEBI CWENE DOAS DOHOL ECILC EGEEN EKGYO ENERY ENJSA ENKAI EREGL EUPWR FROTO
GARAN GESAN GLYHO GUBRF HALKB HEKTS ISCTR ISMEN KCAER KCHOL KONTR KONYA KRDMD KTLEV MAVI
MGROS MIATK ODAS OTKAR OYAKC PASEU PETKM PGSUS REEDR SAHOL SASA SISE SKBNK SMRTG SOKM
TABGD TAVHL TCELL THYAO TKFEN TOASO TRALT TSKB TTKOM TTRAK TUPRS TURSG ULKER VAKBN VESTL
YKBNK ZOREN
""".split()

CRYPTO_TOP_N = 40
STABLES = {"USDC", "FDUSD", "TUSD", "USDP", "DAI", "BUSD", "EUR", "EURI", "USDE", "PYUSD",
           "AEUR", "XUSD", "USD1", "RLUSD", "BFUSD", "WBTC", "WBETH", "PAXG", "USDS", "U"}
# Kripto olmayanlar: altın/emtia tokenları ve dolara bağlı tokenlar
NON_CRYPTO = STABLES | {"XAUT", "RWUSD", "USDF", "FDUSD"}
# Binance'teki tokenize ABD hisse/fonları adı "B" ile biter (NVDAB, TSLAB, QQQB, SOXLB…). Adı B ile biten GERÇEK kriptolar:
B_CRYPTO = {"BNB", "ARB", "SHIB", "TRB", "CKB", "BB", "DGB", "PHB", "VIB", "AMB", "NUB", "MOB", "BEB", "YB", "WENB",
            "BBB", "PENGB", "BOTB", "ZRB", "DOB", "SUB", "MDB", "LOB", "GLMB"}


def is_crypto(base: str) -> bool:
    """Gerçek kripto mu? (tokenize hisse, altın ve dolar tokenları hariç)"""
    if base in NON_CRYPTO or base.endswith(("UP", "DOWN", "BULL", "BEAR")):
        return False
    return not (base.endswith("B") and base not in B_CRYPTO)
SCOPES = {"hepsi": ("bist", "crypto"), "bist": ("bist",), "kripto": ("crypto",)}
LOOKBACK = 400


# ---------------- evren ve veri ----------------
_UNIVERSE = {"ts": 0.0, "list": None}
UNIVERSE_TTL = 12 * 3600      # liste en fazla 12 saatte bir yeniden hesaplanır
UNIVERSE_DAYS = 30


def _avg_quote_volume(data, sym, days=UNIVERSE_DAYS):
    rows = data._binance("/api/v3/klines", {"symbol": sym, "interval": "1d", "limit": days + 1})
    vols = [float(r[7]) for r in rows[:-1]]          # son (açık) gün hariç, dolar cinsinden hacim
    return sum(vols) / len(vols) if vols else 0.0


def crypto_universe(data, n=CRYPTO_TOP_N):
    """Binance'te son 30 günün ORTALAMA işlem hacmine göre en büyük n USDT paritesi.
    (Sadece son 24 saate bakmak, sınırdaki coinlerin günden güne listeye girip çıkmasına yol açıyordu.)
    Önce son 24 saatin ilk 100'ü aday alınır, sonra 30 günlük ortalamaya göre sıralanır; 12 saat önbellekli."""
    now = time.time()
    if _UNIVERSE["list"] and now - _UNIVERSE["ts"] < UNIVERSE_TTL:
        return list(_UNIVERSE["list"][:n])
    rows = data._binance("/api/v3/ticker/24hr")
    cands = []
    for r in rows:
        sym = r["symbol"]
        if not sym.endswith("USDT"):
            continue
        if not is_crypto(sym[:-4]):
            continue
        cands.append((float(r["quoteVolume"]), sym))
    top = [sym for _, sym in sorted(cands, reverse=True)[:max(100, 2 * n)]]

    def one(sym):
        try:
            return _avg_quote_volume(data, sym), sym
        except Exception:
            return None
    with ThreadPoolExecutor(max_workers=8) as ex:
        ranked = [x for x in ex.map(one, top) if x]
    if len(ranked) < n:                                 # Binance kısmen cevap vermediyse son 24 saate düş
        return top[:n]
    out = [sym for _, sym in sorted(ranked, reverse=True)]
    _UNIVERSE.update(ts=now, list=out)
    return out[:n]


def bist_batch(symbols, lookback=LOOKBACK):
    """BIST günlük mumları: {sembol: mum verisi}. Önce Yahoo grafik servisine doğrudan (paralel),
    eksik kalanlar için yfinance toplu indirme."""
    from data import yahoo_chart
    tickers = [s if s.endswith(".IS") else s + ".IS" for s in symbols]
    period = "2y" if lookback <= LOOKBACK else "5y"
    out = {}

    def one(t):
        try:
            return t, yahoo_chart(t, "1d", period)
        except Exception:
            return t, None
    with ThreadPoolExecutor(max_workers=8) as ex:
        for t, c in ex.map(one, tickers):
            if c and c["c"]:
                c = {k: v[-lookback:] for k, v in c.items()}
                out[t] = c if t.startswith("XU") else adjust_splits(c)
    missing = [t for t in tickers if t not in out]
    if missing:
        try:
            import yfinance as yf
            df = yf.download(missing, period=period, interval="1d", group_by="ticker",
                             progress=False, threads=True, auto_adjust=True)
            for t in missing:
                try:
                    sub = (df[t] if len(missing) > 1 else df).dropna(subset=["Close"])
                except (KeyError, TypeError):
                    continue
                if sub.empty:
                    continue
                sub = sub.tail(lookback)
                c = {"t": [ts.timestamp() for ts in sub.index], "o": sub["Open"].tolist(),
                     "h": sub["High"].tolist(), "l": sub["Low"].tolist(),
                     "c": sub["Close"].tolist(), "v": sub["Volume"].tolist()}
                out[t] = c if t.startswith("XU") else adjust_splits(c)
        except Exception as e:
            log.warning("yfinance toplu indirme başarısız: %s", e)
    return out


def _crypto_one(data, sym):
    try:
        return sym, data.candles("crypto", sym, "1d", LOOKBACK)
    except Exception as e:
        log.warning("%s alınamadı: %s", sym, e)
        return sym, None


# ---------------- tarama ----------------
def scan(data, scope="hepsi", extra=()):
    """Sinyaller, eksik sembol sayısı, BIST filtresi ve veri kapsamı döner."""
    markets = SCOPES[scope]
    results, failed, market_state = [], 0, None
    closed_days, issues = {}, []
    now = time.time()

    def record_day(market, candles):
        day = datetime.fromtimestamp(candles["t"][-1], TZ).date().isoformat()
        closed_days[market] = max(day, closed_days.get(market, day))
        return day

    if "bist" in markets:
        syms = sorted(set(s + ".IS" for s in BIST_UNIVERSE) | {s for m, s in extra if m == "bist"})
        got = bist_batch(sorted(set(syms) | {"XU100.IS"}))
        bench = got.get("XU100.IS")
        bench = closed_only("bist", bench, now) if bench else None
        market_by_day = {}
        failed += sum(s not in got for s in syms)
        for s in syms:
            if s not in got:
                continue
            c = closed_only("bist", got[s], now)
            if not c["c"]:
                failed += 1
                continue
            day = record_day("bist", c)
            st = strategy.evaluate(c, bench, market_filter=True)
            st.short = strategy.evaluate_short(c, bench)
            if st.market is not None:
                market_by_day[day] = st.market
            results.append(("bist", s, st, strategy.evaluate_breakout(c, bench)))
        market_state = market_by_day.get(closed_days.get("bist"), strategy.MKT_DATA_MISSING)
        if not results:
            issues.append("BIST sembolleri için kapanmış mum verisi alınamadı.")
    if "crypto" in markets:
        syms = {s for m, s in extra if m == "crypto"}
        try:
            universe = crypto_universe(data)
        except Exception as exc:
            log.warning("Binance hacim listesi alınamadı: %s", exc)
            universe = []
        if not universe:
            issues.append("Binance hacim listesi alınamadı; kripto taraması takip listesiyle sınırlı.")
        syms.update(universe)
        with ThreadPoolExecutor(max_workers=8) as ex:
            got = dict(ex.map(lambda x: _crypto_one(data, x), sorted(syms)))
        btc = (got.get("BTCUSDT") or _crypto_one(data, "BTCUSDT")[1]) if syms else None
        btc = closed_only("crypto", btc, now) if btc else None
        if syms - {"BTCUSDT"} and not (btc and btc["c"]):
            issues.append("BTC karşılaştırma verisi alınamadı; kriptoda göreceli güç eksik.")
        for s, c in got.items():
            c = closed_only("crypto", c, now) if c else None
            if not c or not c["c"]:
                failed += 1
                continue
            record_day("crypto", c)
            b = btc if s != "BTCUSDT" else None
            st = strategy.evaluate(c, b)
            st.short = strategy.evaluate_short(c, b)
            results.append(("crypto", s, st, strategy.evaluate_breakout(c, b)))
    return results, failed, market_state, {"closed_days": closed_days, "issues": issues}


ORDER = {"uygun": 0, "piyasa": 1, "teyit": 2, "izle": 3, "yok": 4, "veri": 5}


def _rs(st):
    rs = next((x for x in st.checks if x.info), None)
    if rs is None:
        return []
    return ["💪 endeksten güçlü" if rs.ok else "🐢 endeksten zayıf"]


def _news_tag(newsmap, sym):
    n = newsmap.get(sym)
    if not n:
        return ""
    tag = " · " + news.short(n)
    if news.blocks(n["decision"]):
        tag += " (bekletiliyor)"
    return tag


def _mom_tag(market, m, signal=True):
    """'M6/8' etiketi; BIST'te sinyal varken skor düşükse uyarı."""
    if m is None:
        return []
    tag = [f"M{m.score}/8"]
    if signal and market == "bist" and m.score < strategy.MOM_MIN:
        tag.append("⚠️ momentum zayıf")
    return tag


def _mom(x):
    return x.mom.score if x.mom is not None else -1


def _line(market, sym, st, new):
    u = unit(market, sym)
    parts = [f"{display(sym)} {fmt(st.price)}{u}"]
    if st.stop:
        parts.append(f"stop %-{(st.price / st.stop - 1) * 100:.1f}")
    if st.target:
        parts.append(f"ilk direnç %+{(st.target / st.price - 1) * 100:.1f}")
    if st.rr:
        parts.append(f"R/R 1:{st.rr:.1f}")
    elif st.target is None and st.stop:
        parts.append("üstte direnç yok")
    parts += _rs(st)
    parts += _mom_tag(market, st.mom, st.verdict in ("uygun", "piyasa", "teyit"))
    if st.warn:
        parts.append("⚠️ sahte kırılım")
    return "• " + " · ".join(parts) + (" 🆕" if new else "")


def _bo_line(market, sym, b, new):
    u = unit(market, sym)
    parts = [f"{display(sym)} {fmt(b.price)}{u}", f"stop %{(b.stop / b.price - 1) * 100:+.1f}"]
    vol = next((x.detail for x in b.checks if "Hacim" in x.name), "")
    if vol:
        parts.append(vol.replace("Hacim ortalamanın", "hacim"))
    parts += _mom_tag(market, b.mom)
    if any("Sahte" in w for w in b.warn):
        parts.append("⚠️ sahte kırılım")
    elif b.warn:
        parts.append("⚠️ zayıf kapanış")
    return "• " + " · ".join(parts) + (" 🆕" if new else "")


def format_scan(results, failed, scope, previous=(), market_state=None, newsmap=None, coverage=None):
    """Telegram mesajı. previous: önceki taramada sinyal veren anahtarlar (🆕 işareti için)."""
    by = {k: [] for k in ORDER}
    for m, s, st, bo in results:
        by[st.verdict].append((m, s, st))
    for k in by:  # önce momentum skoru yüksek olan, eşitse en iyi R/R
        by[k].sort(key=lambda x: (-_mom(x[2]), -(x[2].rr or 99)))
    bos = sorted(((m, s, bo) for m, s, st, bo in results if bo.ok), key=lambda x: -_mom(x[2]))
    shorts = sorted(((m, s, st.short) for m, s, st, bo in results if st.short is not None and st.short.ok),
                    key=lambda x: -_mom(x[2]))
    n_bist = sum(r[0] == "bist" for r in results)
    n_cr = sum(r[0] == "crypto" for r in results)
    regs = {}
    for r in results:
        regs[r[2].regime] = regs.get(r[2].regime, 0) + 1
    out = [f"🔎 Fırsat taraması · {datetime.now(TZ).strftime('%d.%m %H:%M')}",
           f"Taranan: {n_bist} BIST + {n_cr} kripto" + (f" ({failed} veri alınamadı)" if failed else ""),
           "Grafik türleri: " + " · ".join(f"{strategy.REGIMES[k][0].split(' ')[0]} {regs.get(k, 0)}"
                                          for k in strategy.REGIMES)]
    if coverage:
        days = coverage["closed_days"]
        if days:
            out.append("Son kullanılan kapanış · " + " · ".join(
                f"{'BIST' if m == 'bist' else 'Kripto'} {day}" for m, day in days.items()))
        out.extend(f"⚠️ {issue}" for issue in coverage["issues"])
    if market_state is not None:
        ok, detail = market_state
        out.append(f"{'✅' if ok else '⚠️'} Piyasa filtresi (BIST): {detail}")
        if not ok:
            out.append("   BIST geri çekilme sinyalleri bekletiliyor.")

    out += ["", f"📉 GERİ ÇEKİLME · alıma uygun ({len(by['uygun'])})"]
    newsmap = newsmap or {}
    out += [_line(m, s, st, "G:" + s not in previous) + _news_tag(newsmap, s) for m, s, st in by["uygun"]] or ["Şu an yok."]
    out += ["", f"🚀 GÜNLÜK HACİMLİ KIRILIM · kapanışta 55 günlük zirve + hacim ({len(bos)})"]
    out += [_bo_line(m, s, b, "K:" + s not in previous) + _news_tag(newsmap, s) for m, s, b in bos] or ["Şu an yok."]
    out += ["", f"⚡ KISA VADE · 20 günlük zirve + hacim, birkaç gün - 2 hafta ({len(shorts)})"]
    out += [_bo_line(m, s, b, "S:" + s not in previous) + _news_tag(newsmap, s) for m, s, b in shorts[:12]] or ["Şu an yok."]
    if len(shorts) > 12:
        out.append(f"… ve {len(shorts) - 12} tane daha")
    if by["piyasa"]:
        out += ["", f"🟡 Kurallar tamam ama piyasa filtresi 'bekle' diyor ({len(by['piyasa'])})"]
        out += [_line(m, s, st, False) for m, s, st in by["piyasa"]]
    out += ["", f"🟡 Kurulum hazır, teyit bekliyor ({len(by['teyit'])})"]
    out += [_line(m, s, st, False) for m, s, st in by["teyit"]] or ["Şu an yok."]
    if by["izle"]:
        out += ["", f"🟠 1 şart eksik ({len(by['izle'])})"]
        for m, s, st in by["izle"][:10]:
            miss = next(x.name for x in st.checks if x.required and not x.ok)
            out.append(f"• {display(s)} · eksik: {miss}")
        if len(by["izle"]) > 10:
            out.append(f"… ve {len(by['izle']) - 10} tane daha")
    out += ["", f"❌ Uygun değil: {len(by['yok'])} · ❔ veri yetersiz: {len(by['veri'])}",
            "M6/8 = momentum skoru (8 koşuldan kaçı tutuyor); listeler yüksekten düşüğe sıralı.",
            "Kararlar son KAPANMIŞ güne göre (BIST 18:30'dan sonra bugün, kripto 03:00'te kapanan gün).",
            "Detay ve grafik: /alim SEMBOL · /kirilim SEMBOL · /kisa SEMBOL",
            "⚠️ Kural tabanlı tarama, yatırım tavsiyesi değildir. BIST ~15 dk gecikmeli."]
    text = "\n".join(out)
    return text if len(text) < 4000 else text[:3950] + "\n… (mesaj kısaltıldı)"


MAX_NEWS = 10  # tarama başına en fazla kaç sinyalin haberi analiz edilir (maliyet sınırı)


def news_for_signals(store, results):
    """Sadece sinyal veren sembollerin haberlerini analiz eder (API anahtarı varsa)."""
    if not news.enabled():
        return {}
    sig = [(m, s) for m, s, st, bo in results if st.verdict == "uygun" or bo.ok][:MAX_NEWS]
    out = {}

    def one(ms):
        try:
            return ms[1], news.get(store, ms[0], ms[1], context="tarama sinyali")
        except Exception as e:
            log.warning("%s haberleri analiz edilemedi: %s", ms[1], e)
            return ms[1], None
    with ThreadPoolExecutor(max_workers=4) as ex:
        for s, n in ex.map(one, sig):
            if n:
                out[s] = n
    return out


def run_scan(store, data, scope="hepsi"):
    """Taramayı yapar, sonucu biçimlendirir, 'uygun' listesini sonraki karşılaştırma için kaydeder."""
    t0 = time.time()
    results, failed, market_state, coverage = scan(data, scope, extra=store.watchlist())
    key = f"last_scan_{scope}"
    previous = set(json.loads(store.get(key, "[]")))
    newsmap = news_for_signals(store, results)
    text = format_scan(results, failed, scope, previous, market_state, newsmap, coverage)
    now = [f"G:{s}" for _, s, st, bo in results if st.verdict == "uygun"]
    now += [f"K:{s}" for _, s, st, bo in results if bo.ok]
    now += [f"S:{s}" for _, s, st, bo in results if st.short is not None and st.short.ok]
    store.set(key, json.dumps(sorted(now)))
    log.info("Tarama (%s) %.1f sn sürdü", scope, time.time() - t0)
    return text
