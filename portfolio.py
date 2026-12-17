"""Portföy backtesti: paper simülasyonunun geçmiş mumlarla çalıştırılması."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta

import paper
import scanner
import strategy
from positions import TZ, day_of

MIN_DAYS = 15
MAX_DAYS = 180
DEFAULT_DAYS = 90


def _history(data, market, symbols, limit):
    if market == "bist":
        return scanner.bist_batch(symbols, lookback=limit)

    def load(symbol):
        try:
            c = data.candles(market, symbol, "1d", limit)
        except Exception:
            return symbol, None
        return symbol, c

    with ThreadPoolExecutor(max_workers=8) as pool:
        return {sym: c for sym, c in pool.map(load, symbols) if c and c["t"]}


def _load_market(memo, market, store, start, end, limit):
    if market == "bist":
        symbols = {sym + ".IS" for sym in scanner.BIST_UNIVERSE}
        symbols.update(sym for m, sym in store.watchlist() if m == market)
    else:
        try:
            symbols = set(scanner.crypto_universe(memo.data))
        except Exception as exc:
            raise LookupError("Binance kripto tarama evreni alınamadı.") from exc
    ref = paper.BENCH[market]
    if market == "bist":
        symbols.discard(ref)
    got = _history(memo.data, market, sorted(symbols | {ref}), limit)
    bench = got.get(ref)
    if not bench:
        raise LookupError(f"{ref} geçmiş verisi alınamadı.")
    items = [(sym, got[sym]) for sym in sorted(symbols) if sym in got]
    usable = sum(paper.closed_index_at(market, c, end) > strategy.WARMUP for _, c in items)
    if not usable:
        raise LookupError(f"{market} için yeterli günlük geçmiş bulunamadı.")
    memo.c[("_scan_items", market)] = items, bench if market == "bist" else None
    memo.c.update({(market, sym, "1d"): c for sym, c in got.items()})

    scans = []
    for j, ts in enumerate(bench["t"]):
        at = paper.avail_ts(market, bench, j)
        if start <= at < end:
            scans.append((at, market, day_of(ts)))
    if not scans:
        raise LookupError(f"{ref} için seçilen dönemde kapanış kaydı yok.")
    ready = sum(paper.closed_index_at(market, c, scans[0][0]) > strategy.WARMUP for _, c in items)
    return scans, {"requested": len(symbols), "usable": usable, "ready": ready, "first_scan": day_of(scans[0][0]),
                   "last_scan": day_of(scans[-1][0])}


def run(store, data, market="bist", mode="uzun", days=DEFAULT_DAYS, cash=100000.0, now=None):
    if market not in paper.MARKETS or mode not in paper.MODES:
        raise ValueError("Piyasa bist, kripto veya hepsi; mod uzun veya kisa olmalı.")
    if not MIN_DAYS <= days <= MAX_DAYS:
        raise ValueError(f"Dönem {MIN_DAYS}–{MAX_DAYS} gün olmalı.")
    if not 1000 <= cash <= 100_000_000:
        raise ValueError("Bakiye 1.000 ile 100.000.000 arasında olmalı.")

    today = (datetime.now(TZ) if now is None else datetime.fromtimestamp(now, TZ)).date()
    first_day = today - timedelta(days=days)
    start = datetime.combine(first_day, time.min, TZ).timestamp()
    end = datetime.combine(today, time.min, TZ).timestamp()
    memo = paper._Memo(data, hourly_limit=(days + 8) * 24)
    scans, coverage = [], {}
    for m in paper.MARKETS[market]:
        events, coverage[m] = _load_market(memo, m, store, start, end, scanner.LOOKBACK + days + 10)
        scans.extend(events)
    scans.sort()

    s = {"market": market, "mode": mode, "cash": cash, "positions": {}, "trades": [], "last_scan": {}}
    curve = [{"time": (first_day - timedelta(days=1)).isoformat(), "value": cash}]
    peak, drawdown, i = cash, 0.0, 0
    for day_index in range(days):
        date = first_day + timedelta(days=day_index)
        cutoff = datetime.combine(date + timedelta(days=1), time.min, TZ).timestamp() - 0.001
        j = i
        while j < len(scans) and scans[j][0] <= cutoff:
            j += 1
        paper._process_window(s, memo, scans[i:j], cutoff, [], historical=True)
        i = j
        fx = memo.fx_at(cutoff) if paper._needs_fx(s) else None
        value = paper.equity(s, fx)
        peak = max(peak, value)
        drawdown = min(drawdown, value / peak - 1)
        curve.append({"time": date.isoformat(), "value": value})

    trades = s["trades"]
    hourly_missing = sum(1 for bars, _ in memo.hours_by_day.values() if not bars["t"])
    return {"from": first_day.isoformat(), "to": (today - timedelta(days=1)).isoformat(),
            "mode": mode, "market": market, "currency": paper.currency(s), "start_cash": cash,
            "equity": value, "return_pct": 100 * (value / cash - 1), "max_drawdown_pct": 100 * drawdown,
            "realized": sum(t["pnl"] for t in trades), "wins": sum(t["pnl"] > 0 for t in trades),
            "n_trades": len(trades), "n_open": len(s["positions"]), "n_orders": len(s.get("orders", [])),
            "fees": s.get("fees_paid", 0), "cash": s["cash"], "curve": curve, "coverage": coverage,
            "hourly_missing": hourly_missing, "fx_skipped_buys": s.get("fx_skipped_buys", 0),
            "pending_fx": len(s.get("pending_fx", [])), "trades": trades[-100:][::-1]}


def report(r):
    u = r["currency"]
    n = r["n_trades"]
    win = f" · kazanma %{100 * r['wins'] / n:.0f}" if n else ""
    out = [f"🧪 Portföy backtesti · {r['market']} / {r['mode']}",
           f"{r['from']} → {r['to']}",
           f"Başlangıç {r['start_cash']:,.0f}{u} → bitiş {r['equity']:,.0f}{u} (%{r['return_pct']:+.2f})",
           f"Gün sonu en büyük düşüş %{r['max_drawdown_pct']:.2f} · maliyet {r['fees']:,.0f}{u}",
           f"Kapanan {n}{win} · açık {r['n_open']} · bekleyen emir {r['n_orders']}"]
    for market, coverage in r["coverage"].items():
        out.append(f"{market} · yeterli günlük veri başlangıçta {coverage['ready']}, dönem sonunda "
                   f"{coverage['usable']}/{coverage['requested']} · {coverage['first_scan']} → {coverage['last_scan']}")
    if r["hourly_missing"]:
        out.append(f"⚠️ {r['hourly_missing']} sembolde saatlik veri yok.")
    if r["fx_skipped_buys"] or r["pending_fx"]:
        out.append(f"⚠️ Tarihsel kur eksik · atlanan alış {r['fx_skipped_buys']} · kur bekleyen satış {r['pending_fx']}.")
    out.append("Bugünkü tarama evreni kullanılır. Gün içi kırılımlar saatlik kapanışlarla oynatılır.")
    return "\n".join(out)
