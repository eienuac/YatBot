"""YatBot web arayüzü. Çalıştır: python web.py  → tarayıcıda http://localhost:8000

Telegram botuyla aynı kodu ve aynı veritabanını (fiyatbot.db) kullanır.
Bildirimler (alarm, stop, kısmi kâr) Telegram botundan gelir; site sadece arayüzdür.

.env ayarları:
  WEB_HOST=127.0.0.1   (sadece bu bilgisayar)  ·  0.0.0.0 (aynı ağdaki telefon / sunucu)
  WEB_PORT=8000
  WEB_PASSWORD=...     (doluysa site şifre sorar; 0.0.0.0 ile kullanırken mutlaka doldur)
"""
import hashlib
import hmac
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

import analysis
import backtest
import commands as c
import engine
import news
import paper
import positions
import portfolio
import scanner
import strategy
from data import MarketData, _to_4h, closed_day, closed_only, display, to_weekly, unit
from indicators import bollinger_series, macd_series, rsi_series, sma_series
from storage import Store

load_dotenv()
TZ = ZoneInfo("Europe/Istanbul")
HERE = Path(__file__).parent
PASSWORD = os.environ.get("WEB_PASSWORD", "").strip()
SECRET = hashlib.sha256(("yatbot:" + PASSWORD + os.environ.get("TELEGRAM_TOKEN", "")).encode()).hexdigest()

app = FastAPI(title="YatBot", docs_url=None, redoc_url=None)
store = Store(str(HERE / "fiyatbot.db"))
data = MarketData()
_scan_lock = threading.Lock()
SCAN_CACHE: dict = {}
SCAN_STALE_SECONDS = 30 * 60


# ---------------------------------------------------------------- şifre
def _token():
    return hmac.new(SECRET.encode(), b"oturum", hashlib.sha256).hexdigest()


@app.middleware("http")
async def auth(request: Request, call_next):
    if not PASSWORD or request.url.path in ("/login", "/static/style.css"):
        return await call_next(request)
    if hmac.compare_digest(request.cookies.get("yb", ""), _token()):
        return await call_next(request)
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": "Giriş gerekli"}, status_code=401)
    return RedirectResponse("/login")


LOGIN_HTML = """<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>YatBot · Giriş</title>
<link rel="stylesheet" href="/static/style.css"></head><body class="login">
<form method="post" action="/login" class="card login-card"><h1>YatBot</h1>
<input type="password" name="password" placeholder="Şifre" autofocus required>{err}
<button type="submit">Giriş</button></form></body></html>"""


@app.get("/login", response_class=HTMLResponse)
def login_page():
    return LOGIN_HTML.format(err="")


@app.post("/login")
async def login(request: Request):
    form = await request.body()
    from urllib.parse import parse_qs
    pw = parse_qs(form.decode()).get("password", [""])[0]
    if PASSWORD and hmac.compare_digest(pw, PASSWORD):
        r = RedirectResponse("/", status_code=303)
        r.set_cookie("yb", _token(), httponly=True, samesite="lax", max_age=30 * 86400)
        return r
    time.sleep(1)  # deneme-yanılmayı yavaşlat
    return HTMLResponse(LOGIN_HTML.format(err='<p class="err">Şifre yanlış</p>'), status_code=401)


# ---------------------------------------------------------------- yardımcılar
def _resolve(q):
    try:
        return data.resolve(q)
    except LookupError as e:
        raise HTTPException(404, str(e))


def _cmd(fn, args):
    try:
        return {"message": fn(store, data, args)}
    except c.UserError as e:
        raise HTTPException(400, str(e))


def _day(ts):
    return datetime.fromtimestamp(ts, TZ).strftime("%Y-%m-%d")


def _pct(a, b):
    return None if a is None or not b else (a / b - 1) * 100


def _series(times, vals):
    return [{"time": t, "value": round(v, 6)} for t, v in zip(times, vals) if v is not None]


# grafik zaman dilimleri: (veri aralığı, mum sayısı)
CHART_TF = {"15m": ("15m", 1000), "1h": ("1h", 1500), "4h": ("4h", 1000), "1d": ("1d", 1000), "1w": ("1w", 0)}


def _local_ts(ts):
    """Grafik kütüphanesi saatleri UTC gösterir; İstanbul saatiyle görünsün diye kaydırılmış zaman damgası."""
    try:
        off = datetime.fromtimestamp(ts, TZ).utcoffset().total_seconds()
    except (OSError, OverflowError, ValueError):  # Windows 1970 öncesini çeviremez (test verisi)
        off = 3 * 3600
    return int(ts + off)


def _chart_candles(market, symbol, tf):
    if tf == "1w":
        if market == "crypto":
            try:
                c = data.candles(market, symbol, "1w", 500)
                if c["c"]:
                    return c
            except Exception:
                pass
        return to_weekly(data.candles(market, symbol, "1d", 1300))
    if tf == "4h" and market == "bist":
        # BIST seansı 10:00-18:00: 4 saatlik mumlar 10:00 ve 14:00'te başlasın (TradingView gibi)
        return _to_4h(data.candles(market, symbol, "1h", 1500), offset=7 * 3600)
    interval, n = CHART_TF[tf]
    return data.candles(market, symbol, interval, n)


def _chart_json(c):
    """Mumlar + göstergeler (her zaman dilimi için aynı biçim)."""
    t = [_local_ts(x) for x in c["t"]]
    cl = c["c"]
    _, bu, bl = bollinger_series(cl)
    return {
        "candles": [{"time": a, "open": o, "high": h, "low": l, "close": x}
                    for a, o, h, l, x in zip(t, c["o"], c["h"], c["l"], cl)],
        "volume": [{"time": a, "value": v, "up": x >= o} for a, v, x, o in zip(t, c["v"], cl, c["o"])],
        "ma20": _series(t, sma_series(cl, 20)), "ma50": _series(t, sma_series(cl, 50)),
        "ma200": _series(t, sma_series(cl, 200)),
        "bb_up": _series(t, bu), "bb_lo": _series(t, bl),
        "rsi": _series(t, rsi_series(cl)), "macd": _series(t, macd_series(cl)[2]),
    }


def _checks(items):
    return [{"name": x.name, "ok": x.ok, "detail": x.detail, "required": x.required, "info": x.info}
            for x in items]


def _regime(reg):
    label, note = strategy.REGIMES.get(reg, ("❔ Hesaplanamadı", "Veri yetersiz"))
    return {"key": reg, "label": label, "note": note}


# ---------------------------------------------------------------- sayfa
@app.get("/", response_class=HTMLResponse)
def index():
    """Sayfa her açılışta güncel sürümü alır: css/js adresine dosya değişim zamanı eklenir,
    böylece güncellemeden sonra tarayıcı eski dosyayı önbellekten kullanmaz."""
    html = (HERE / "static" / "index.html").read_text(encoding="utf-8")
    for f in ("app.js", "style.css"):
        v = int((HERE / "static" / f).stat().st_mtime)
        html = html.replace(f'/static/{f}"', f'/static/{f}?v={v}"')
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


# ---------------------------------------------------------------- fırsat taraması
def _scan_row(m, s, st, bo):
    rs = next((x for x in st.checks if x.info), None)
    missing = [x.name for x in st.checks if x.required and not x.ok]
    if st.market is not None and st.market[0] is None:
        missing.append("BIST 100 filtresi hesaplanamadı")
    return {
        "symbol": display(s), "market": m, "unit": unit(m, s), "price": st.price,
        "verdict": st.verdict, "verdict_label": strategy.LABELS[st.verdict], "regime": _regime(st.regime),
        "stop_pct": _pct(st.stop, st.price), "target_pct": _pct(st.target, st.price), "rr": st.rr,
        "rs": None if rs is None else rs.ok,
        "missing": missing,
        "breakout": bo.ok, "bo_stop_pct": _pct(bo.stop, bo.price) if bo.ok else None,
        "short": bool(st.short and st.short.ok),
        "short_stop_pct": _pct(st.short.stop, st.short.price) if st.short and st.short.ok else None,
        "mom": st.mom.score if st.mom is not None else None,
    }


@app.get("/api/scan")
def api_scan(scope: str = "hepsi", refresh: bool = False):
    if scope not in scanner.SCOPES:
        raise HTTPException(400, "Kapsam: hepsi, bist veya kripto")
    with _scan_lock:  # aynı anda tek tarama
        cached = SCAN_CACHE.get(scope)
        if cached is not None and not refresh:
            return {**cached, "cached": True}
        started = time.monotonic()
        results, failed, market_state, coverage = scanner.scan(data, scope, extra=store.watchlist())
        now = time.time()
        out = {"time": datetime.fromtimestamp(now, TZ).strftime("%d.%m.%Y %H:%M"),
               "scanned_at": now, "stale_after": now + SCAN_STALE_SECONDS,
               "seconds": round(time.monotonic() - started, 1), "cached": False,
               "failed": failed, "rows": [_scan_row(*r) for r in results], **coverage,
               "market": None if market_state is None else {"ok": market_state[0], "detail": market_state[1]}}
        SCAN_CACHE[scope] = out
        return out


# ---------------------------------------------------------------- hisse analizi
@app.get("/api/analyze")
def api_analyze(q: str):
    market, symbol = _resolve(q)
    d1 = data.candles(market, symbol, "1d", analysis.LOOKBACK)
    if len(d1["c"]) < 30:
        raise HTTPException(400, "Bu sembol için yeterli geçmiş yok.")
    bench = c.bench_for(data, market, symbol)
    dc = closed_only(market, d1)          # karar son kapanmış güne göre; grafik canlı
    n = len(dc["c"])
    if n > strategy.WARMUP:
        P = strategy.Prepared(dc, bench, market_filter=(market == "bist"))
        st, bo, sh = strategy.setup_at(P, n - 1), strategy.breakout_at(P, n - 1), strategy.short_at(P, n - 1)
    else:
        st, bo = strategy.Setup("veri", d1["c"][-1]), strategy.Breakout(False, d1["c"][-1], None, [], None)
        sh = bo
    sup, res = strategy.levels(d1, n=4)
    try:
        price = data.price(market, symbol)
    except Exception:
        price = d1["c"][-1]
    report, _ = analysis.report(data, market, symbol)
    return {
        "symbol": display(symbol), "full": symbol, "market": market, "unit": unit(market, symbol),
        "price": price, "regime": _regime(st.regime or bo.regime),
        "setup": {"verdict": st.verdict, "label": strategy.LABELS[st.verdict], "checks": _checks(st.checks), "warn": st.warn,
                  "stop": st.stop, "target": st.target, "rr": st.rr,
                  "market": None if st.market is None else {"ok": st.market[0], "detail": st.market[1]}},
        "breakout": {"ok": bo.ok, "stop": bo.stop, "checks": _checks(bo.checks), "warn": bo.warn},
        "short": {"ok": sh.ok, "stop": sh.stop, "checks": _checks(sh.checks), "warn": sh.warn},
        "levels": {"support": sup, "resistance": res},
        "momentum": _mom_json(st.mom or bo.mom, market),
        "decided": closed_day(market, d1), "open_candle": len(dc["t"]) < len(d1["t"]),
        "report": report,
        **_chart_json(d1), "tf": "1d",
        "trail_atr": strategy.TRAIL_ATR,
        "news": _news_json(news.cached(store, symbol)),
        "news_enabled": news.enabled(),
    }


@app.get("/api/chart")
def api_chart(q: str, tf: str = "1d"):
    """Analiz grafiği için başka zaman dilimi: 15m, 1h, 4h, 1d, 1w."""
    if tf not in CHART_TF:
        raise HTTPException(400, "Zaman dilimi: " + ", ".join(CHART_TF))
    market, symbol = _resolve(q)
    try:
        c = _chart_candles(market, symbol, tf)
    except Exception as e:
        raise HTTPException(502, f"Veri alınamadı: {e}")
    if len(c["c"]) < 2:
        raise HTTPException(400, "Bu zaman diliminde yeterli veri yok.")
    return {"symbol": display(symbol), "tf": tf, **_chart_json(c)}


def _mom_json(m, market):
    if m is None:
        return None
    return {"score": m.score, "min": strategy.MOM_MIN, "checks": _checks(m.checks), "table": strategy.MOM_TABLE,
            "warn": market == "bist"}


def _news_json(n):
    if not n:
        return None
    return {"time": n["time"], "decision": n["decision"], "label": news.LABEL[n["decision"]],
            "blocks": news.blocks(n["decision"]), "analysis": n["analysis"],
            "items": n["items"][:15]}


@app.get("/api/news")
def api_news(q: str, refresh: bool = False):
    if not news.enabled():
        raise HTTPException(400, "Haber analizi kapalı (.env: HABER_FILTRESI / HABER_ANALIZ ayarlarını kontrol et).")
    market, symbol = _resolve(q)
    try:
        n = news.get(store, market, symbol, refresh=refresh)
    except Exception as e:
        raise HTTPException(502, f"Haber analizi yapılamadı: {e}")
    return _news_json(n)


# ---------------------------------------------------------------- pozisyonlar
@app.get("/api/positions")
def api_positions():
    out = []
    for p in store.positions():
        try:
            price = data.price(p.market, p.symbol)
        except Exception:
            price = None
        out.append({"id": p.id, "symbol": display(p.symbol), "market": p.market, "unit": unit(p.market, p.symbol),
                    "entry": p.entry, "price": price, "pnl_pct": _pct(price, p.entry),
                    "stop": p.stop, "initial_stop": p.initial_stop, "stop_dist_pct": _pct(p.stop, price),
                    "locked_pct": _pct(p.stop, p.entry), "high_close": p.high_close, "last_day": p.last_day,
                    "alerted": p.alerted, "partial": p.partial, "partial_done": p.partial_done,
                    "partial_target": positions.partial_target(p) if p.partial else None,
                    "kind": p.kind, "kind_label": positions.rule(p)["label"], "days": p.days,
                    "hold": positions.rule(p)["hold"]})
    return {"positions": out, "trail_atr": strategy.TRAIL_ATR, "short_trail_atr": strategy.SHORT_TRAIL_ATR,
            "short_hold": strategy.SHORT_MAX_HOLD}


@app.post("/api/positions")
async def api_position_add(request: Request):
    b = await request.json()
    args = [str(b.get("symbol", "")).strip(), str(b.get("entry", "")).strip()]
    if b.get("stop") not in (None, ""):
        args.append(str(b["stop"]))
    if b.get("partial"):
        args.append("kismi")
    if b.get("kind") in positions.KINDS and b["kind"] != "geri":
        args.append(b["kind"])
    return _cmd(c.cmd_pozisyon, args)


@app.delete("/api/positions/{pid}")
def api_position_close(pid: int, exit: str | None = None):
    return _cmd(c.cmd_kapat, [str(pid)] + ([exit] if exit else []))


# ---------------------------------------------------------------- alarmlar ve takip listesi
ALERT_KINDS = {"alarm": c.cmd_alarm, "degisim": c.cmd_degisim, "rsi": c.cmd_rsi,
               "kesisim": c.cmd_kesisim, "kosul": c.cmd_kosul}


@app.get("/api/alerts")
def api_alerts():
    return {"alerts": [{"id": a.id, "kind": a.kind, "text": engine.describe(a), "armed": a.armed}
                       for a in store.alerts()],
            "watchlist": [{"symbol": display(s), "full": s, "market": m} for m, s in store.watchlist()],
            "summary_time": store.get("summary_time"), "auto_scan": store.get("auto_scan"),
            "indicators": analysis.INDICATORS}


@app.post("/api/alerts")
async def api_alert_add(request: Request):
    b = await request.json()
    fn = ALERT_KINDS.get(b.get("kind"))
    if not fn:
        raise HTTPException(400, "Bilinmeyen alarm türü")
    return _cmd(fn, str(b.get("args", "")).split())


@app.delete("/api/alerts/{aid}")
def api_alert_delete(aid: int):
    return _cmd(c.cmd_sil, [str(aid)])


@app.post("/api/watchlist")
async def api_watch(request: Request):
    b = await request.json()
    return _cmd(c.cmd_takip, str(b.get("symbols", "")).split())


@app.delete("/api/watchlist/{sym}")
def api_unwatch(sym: str):
    return _cmd(c.cmd_cikar, [sym])


# ---------------------------------------------------------------- backtest
def _equity(c_, trades, start):
    """İşlemler art arda yapılsaydı 100 birimin seyri (çıkış günlerinde)."""
    eq, pts = 100.0, [{"time": _day(c_["t"][start]), "value": 100.0}]
    for t in trades:
        if t["reason"] == "açık":
            continue
        eq *= 1 + t["ret"]
        pts.append({"time": _day(c_["t"][t["j"]]), "value": round(eq, 3)})
    return pts


@app.get("/api/backtest")
def api_backtest(q: str, conds: str = ""):
    market, symbol = _resolve(q)
    cd = data.candles(market, symbol, "1d", 1300)
    name = display(symbol)
    if conds.strip():
        try:
            cs = analysis.parse_conditions(conds.split())
        except analysis.ConditionError as e:
            raise HTTPException(400, str(e))
        if any(x["i"] != "1d" for x in cs):
            raise HTTPException(400, "Backtest sadece günlük (1d) koşullarla çalışır.")
        return {"symbol": name, "text": backtest.conditions_report(name, cd, cs)}
    if len(cd["c"]) <= strategy.WARMUP + 20:
        raise HTTPException(400, backtest.short_history_msg(name, len(cd["c"]), strategy.WARMUP + 21))
    bench = c.bench_for(data, market, symbol, 1300)
    start = strategy.WARMUP
    bh = [{"time": _day(t), "value": round(100 * x / cd["c"][start], 3)}
          for t, x in zip(cd["t"][start:], cd["c"][start:])]
    out = {"symbol": name, "unit": unit(market, symbol), "from": _day(cd["t"][start]), "to": _day(cd["t"][-1]),
           "buy_hold": bh, "strategies": []}
    for kind, label, mf in (("geri", "📉 Geri çekilme" + (" + piyasa filtresi" if market == "bist" else ""),
                             market == "bist"), ("kirilim", "🚀 Günlük hacimli kırılım", False), ("kisa", "⚡ Kısa vade", False)):
        tr = backtest.simulate(cd, "iz", bench, kind=kind, market_filter=mf)
        s = backtest._summary(tr)
        out["strategies"].append({
            "kind": kind, "label": label, "equity": _equity(cd, tr, start),
            "stats": None if not s else {"n": s["n"], "win": s["win"], "avg": s["avg"], "total": s["total"],
                                         "days": s["days"]},
            "trades": [{"date": t["date"], "entry": t["entry"], "exit": t["exit"], "ret": t["ret"],
                        "reason": t["reason"], "days": t["days"]} for t in tr]})
    return out


@app.get("/api/backtest/portfolio")
def api_portfolio_backtest(market: str = "bist", mode: str = "uzun",
                           days: int = portfolio.DEFAULT_DAYS, cash: float = 100000):
    try:
        return portfolio.run(store, data, market, mode, days, cash)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(503, str(exc)) from exc


# ---------------------------------------------------------------- simülasyon
def _sim_json(s):
    for sym, p in s["positions"].items():
        try:
            p["last"] = float(data.price(p["market"], sym))
        except Exception:
            pass
    eq = paper.equity(s)
    bench = {}
    for m, b0 in s.get("bench_start", {}).items():
        try:
            bench["BIST 100" if m == "bist" else "BTC"] = (float(data.price(m, paper.BENCH[m])) / b0 - 1) * 100
        except Exception:
            pass
    intraday_watch = None
    if s["mode"] == "uzun" and "bist" in paper.MARKETS[s["market"]]:
        intraday_watch = [{"symbol": display(w["symbol"]), "after": w["after"], "level": w["level"]}
                          for w in s.get("watch", [])]
    tr = s["trades"]
    return {"id": s["id"], "active": s["active"], "mode": paper.MODES[s["mode"]]["label"], "market": s["market"],
            "started": s["started_str"], "currency": paper.currency(s), "start_cash": s["start_cash"],
            "equity": eq, "cash": s["cash"], "ret_pct": (eq / s["start_cash"] - 1) * 100, "bench": bench,
            "last_scan": s["last_scan"], "slots": paper.SLOTS, "intraday_watch": intraday_watch,
            "pending_fx_usdt": sum(sale["net_quote"] for sale in s.get("pending_fx", [])),
            "updated": datetime.fromtimestamp(s["last_tick"], TZ).strftime("%d.%m %H:%M") if s.get("last_tick") else None,
            "positions": [{"symbol": display(k), "entry": p["entry"], "last": p["last"], "stop": p["stop"], "cost": p["cost"],
                           "days": p["days"], "kind": p["kind"], "trigger": p.get("trigger"),
                           "opened": p.get("opened_str"), "late": p.get("late", False),
                           "exit": paper.exit_plan(s, k, p, data),
                           "ret_pct": (p["qty"] * p["last"] * paper._factor(s, p["market"]) * (1 - paper.fee(p["market"])) / p["cost"] - 1) * 100}
                          for k, p in s["positions"].items()],
            "orders": [{"symbol": display(o["symbol"]), "kind": o["kind"], "stop": o["stop"], "price": o.get("price"),
                        "day": o["day"]} for o in s.get("orders", [])],
            "trades": tr[-50:][::-1], "n_trades": len(tr), "wins": sum(t["pnl"] > 0 for t in tr),
            "pnl_closed": sum(t["pnl"] for t in tr)}


@app.get("/api/sim")
def api_sim():
    return {"sims": [_sim_json(s) for s in paper.load_all(store)], "max": paper.MAX_SIMS}


SIM_STALE = 300  # Telegram botu bu kadar süredir simülasyonları ilerletmediyse site ilerletir


def _sim_loop():
    """Sadece web.bat açıkken (Telegram botu kapalı) simülasyonlar durmasın diye.
    Bot çalışıyorsa her dakika kendisi ilerletir (kalp atışı yazar); site o zaman karışmaz."""
    while True:
        time.sleep(60)
        try:
            beat = float(store.get(paper.HEARTBEAT) or 0)
            if time.time() - beat > SIM_STALE and any(s["active"] for s in paper.load_all(store)):
                paper.tick(store, data)
        except Exception as e:
            print(f"Simülasyon güncellenemedi: {e}")


@app.post("/api/sim")
async def api_sim_action(request: Request):
    b = await request.json()
    act = b.get("action")
    if act == "start":
        args = ["baslat", str(b.get("cash", 50000)), b.get("mode", "uzun"), b.get("market", "hepsi")]
        if (b.get("name") or "").strip():
            args.append(b["name"].strip())
    elif act in ("durdur", "devam", "sifirla"):
        if not b.get("id"):
            raise HTTPException(400, "Simülasyon kimliği gerekli")
        args = [act, str(b["id"])]
    else:
        raise HTTPException(400, "Bilinmeyen işlem")
    return _cmd(c.cmd_sim, args)


def main():
    import uvicorn
    host = os.environ.get("WEB_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.environ.get("WEB_PORT", "8000"))
    if host != "127.0.0.1" and not PASSWORD:
        print("⚠️  WEB_HOST dışarıya açık ama WEB_PASSWORD boş! Ağdaki herkes siteye girebilir.")
    print(f"YatBot web: http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{port}")
    threading.Thread(target=_sim_loop, daemon=True).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
