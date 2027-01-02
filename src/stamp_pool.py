"""Exact-mint PumpSwap market data. Pool executions and valuations are in USD."""
import datetime as dt
import math
import time
from urllib.error import HTTPError
from urllib.parse import urlencode

try:
    from src.multi_asset import public_json
    from src.trade_tape import dex_rows
except ImportError:
    from multi_asset import public_json
    from trade_tape import dex_rows

MINT = "EKtmPPLaCbEEKiwoHHtV7TsRsmPXs5CMGtQtZFSiinsc"
POOL = "Bgf45Fjqeobgd5viMX8P8AfhiydRewEFKPd7nmcFNQRb"
QUOTE_MINT = "A7bdiYdS5GjqGFtxf17ppRHtDKPkkRqbKtR27dxvQXaS"
SOURCE = "GeckoTerminal · PumpSwap"
MARKET = {"id": "pumpswap:" + POOL, "venue": "PumpSwap", "network": "solana",
          "pool": POOL, "base_mint": MINT, "quote_mint": QUOTE_MINT,
          "pool_quote": "ZEC", "price_currency": "USD", "market_type": "AMM"}
POOL_URL = "https://api.geckoterminal.com/api/v2/networks/solana/pools/" + POOL
FRAMES = {"15m": ("minute", 15, 900_000, 1000), "1h": ("hour", 1, 3_600_000, 1000),
          "4h": ("hour", 4, 14_400_000, 500), "1d": ("day", 1, 86_400_000, 300)}


def load_json(url, retry):
    for delay in ((4, 20, None) if retry else (None,)):
        try:
            return public_json(url, timeout=8, limit=2_000_000)
        except HTTPError as exc:
            # Shared quota state already recorded the provider's 429.
            # Defer to the next collection cycle instead of retrying in parallel.
            if exc.code not in (502, 503, 504) or delay is None:
                raise
            retry = exc.headers.get("Retry-After", "") if exc.headers else ""
            time.sleep(min(60, max(delay, int(retry))) if retry.isdigit() else delay)


def retrieve(url, parse, source=SOURCE, retry=False):
    try:
        data = parse(load_json(url, retry))
        error = None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        data, error = None, str(exc)[:200]
    return {"source": source, "url": url, "market": MARKET, "data": data,
            "retrieved_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(), "error": error}


def number(value, minimum=0):
    n = float(value)
    if not math.isfinite(n) or n < minimum:
        raise ValueError("invalid_provider_number")
    return n


def pool_quote(payload):
    pool = payload["data"]
    a, refs = pool["attributes"], pool["relationships"]
    if (pool["id"] != "solana_" + POOL or a["address"] != POOL or
        refs["dex"]["data"]["id"] != "pumpswap" or
        refs["base_token"]["data"]["id"] != "solana_" + MINT or
        refs["quote_token"]["data"]["id"] != "solana_" + QUOTE_MINT):
        raise ValueError("unverified_pumpswap_pool")
    return {"symbol": "STAMP", "lastPrice": number(a["base_token_price_usd"], 1e-20),
            "price_zec": number(a["base_token_price_quote_token"], 1e-20),
            "priceChangePercent": number(a["price_change_percentage"]["h24"], -math.inf) / 100,
            "quoteVolume": number(a["volume_usd"]["h24"]),
            "liquidity_usd": number(a["reserve_in_usd"])}


def dexscreener_quote(payload):
    pairs = [p for p in payload["pairs"] if p["chainId"] == "solana" and
             p["dexId"] == "pumpswap" and p["pairAddress"] == POOL and
             p["baseToken"]["address"] == MINT and p["quoteToken"]["address"] == QUOTE_MINT]
    if len(pairs) != 1:
        raise ValueError("unverified_pumpswap_pool")
    pair = pairs[0]
    return {"symbol": "STAMP", "lastPrice": number(pair["priceUsd"], 1e-20),
            "price_zec": number(pair["priceNative"], 1e-20),
            "priceChangePercent": number(pair["priceChange"]["h24"], -math.inf) / 100,
            "quoteVolume": number(pair["volume"]["h24"]),
            "liquidity_usd": number(pair["liquidity"]["usd"])}


def ticker(retry=False):
    result = retrieve(POOL_URL, pool_quote, retry=retry)
    if result["data"] is not None:
        return result
    alternative = retrieve("https://api.dexscreener.com/latest/dex/pairs/solana/" + POOL,
                           dexscreener_quote, "DexScreener · PumpSwap")
    return dict(alternative, primary_error=result["error"])


def candle_record(frame, limit=None, retry=False):
    unit, aggregate, step, size = FRAMES[frame]
    url = POOL_URL + "/ohlcv/" + unit + "?" + urlencode({
        "aggregate": aggregate, "limit": limit or size, "currency": "usd",
        "token": "base", "include_empty_intervals": "false"})

    def parse(payload):
        meta = payload["meta"]
        if meta["base"]["address"] != MINT or meta["quote"]["address"] != QUOTE_MINT:
            raise ValueError("unexpected_candle_mints")
        result = {}
        now = int(time.time() * 1000)
        for stamp, o, h, l, c, v in payload["data"]["attributes"]["ohlcv_list"]:
            start = int(stamp) * 1000
            o, h, l, c, v = map(number, (o, h, l, c, v))
            if 0 < start <= now and start % step == 0 and 0 < l <= min(o, c) <= max(o, c) <= h and v > 0:
                result[start] = [start, o, h, l, c, v, start + step]
        return [result[t] for t in sorted(result)]

    return retrieve(url, parse, retry=retry)


def cached_15m(current, previous, now_ms):
    """Carry closed exact-pool data through a transient failed retrieval.

    Keep the previous retrieval timestamp and current error. Never use an
    older snapshot to claim the latest collection succeeded.
    """
    if current.get("data") is not None or not current.get("error"):
        return current
    if not isinstance(previous, dict) or previous.get("market") != MARKET:
        return current
    timestamp=previous.get("retrieved_at_utc")
    try:
        parsed=dt.datetime.fromisoformat(timestamp.replace("Z","+00:00"))
        if parsed.tzinfo is None or parsed.timestamp()*1000 > now_ms:
            return current
    except (AttributeError, TypeError, ValueError, OverflowError):
        return current
    rows={}
    step=FRAMES["15m"][2]
    for row in previous.get("data") or []:
        try:
            t,o,h,l,c,v,end=row
            if (type(t) is int and t>0 and t%step==0 and end==t+step and end<=now_ms
                and all(type(n) in (int,float) and math.isfinite(n) for n in (o,h,l,c,v))
                and 0<l<=min(o,c)<=max(o,c)<=h and v>0):
                rows[t]=row
        except (TypeError, ValueError, OverflowError):
            continue
    if not rows:
        return current
    return {**current,"data":[rows[t] for t in sorted(rows)],
            "retrieved_at_utc":timestamp,
            "attempted_at_utc":current["retrieved_at_utc"],
            "cached":True,"cache_source":previous.get("source")}

def recover_closed_candles(record, finer, frame, finer_frame, now_ms):
    """Recover only complete candles from the same verified pool."""
    step, child_step = FRAMES[frame][2], FRAMES[finer_frame][2]
    if step <= child_step or step % child_step or finer.get("market") != MARKET:
        return record
    existing = {row[0]:row for row in record.get("data") or []}
    children = {row[0]:row for row in finer.get("data") or [] if row[6] <= now_ms}
    restored = {}
    for start in children:
        if start % step or start in existing or start + step > now_ms:
            continue
        group = [children.get(t) for t in range(start, start + step, child_step)]
        if any(row is None for row in group):
            continue
        restored[start] = [start, group[0][1], max(row[2] for row in group),
                           min(row[3] for row in group), group[-1][4],
                           sum(row[5] for row in group), start + step]
    if not restored:
        return record
    combined = existing | restored
    return {**record, "data": [combined[key] for key in sorted(combined)],
            "source": record["source"] + " · same-pool " + finer_frame + " recovery",
            "retrieved_at_utc":max(record["retrieved_at_utc"],finer["retrieved_at_utc"]),
            "primary_error":record.get("error"),"error":None,"restored_candles":len(restored)}


def recent_trades(retry=False):
    def parse(payload):
        rows = [row for row in payload["data"] if {
            row["attributes"]["from_token_address"], row["attributes"]["to_token_address"]
        } == {MINT, QUOTE_MINT}]
        return dex_rows("solana", MINT, {"address": POOL, "venue": SOURCE}, rows, int(time.time() * 1000))

    return retrieve(POOL_URL + "/trades", parse, retry=retry)


def trade_summary(rows):
    if rows is None:
        return {"status": "unavailable"}
    unique = list({row["id"]: row for row in rows}.values())
    buy = sum(row["notional"] for row in unique if row["side"] == "buy")
    sell = sum(row["notional"] for row in unique if row["side"] == "sell")
    times = [row["time_ms"] for row in unique]
    return {"status": "limited_recent_trades_snapshot" if times else "empty",
            "source": SOURCE, "market_type": "AMM", "quote_currency": "USD",
            "unique_trade_ids": len(unique),
            "aggressive_buy_count": sum(row["side"] == "buy" for row in unique),
            "aggressive_sell_count": sum(row["side"] == "sell" for row in unique),
            "aggressive_buy_notional_usd": buy, "aggressive_sell_notional_usd": sell,
            "net_aggressive_notional_usd": buy - sell,
            "taker_buy_fraction": buy / (buy + sell) if buy + sell else None,
            "first_trade_ms": min(times, default=None), "last_trade_ms": max(times, default=None)}


def live_quote(symbol="STAMPUSDT"):
    entry = ticker()
    q = entry["data"]
    if not q:
        return {"status": "unavailable", "source": entry["source"], "symbol": symbol, "error": entry["error"]}
    return {"status": "snapshot", "source": entry["source"], "symbol": symbol, "market": MARKET,
            "price": q["lastPrice"], "price_kind": "pool_usd_valuation", "transport": "rest",
            "retrieved_at_utc": entry["retrieved_at_utc"], "change_24h_pct": q["priceChangePercent"] * 100,
            "volume_24h_usd": q["quoteVolume"], "liquidity_usd": q["liquidity_usd"]}
