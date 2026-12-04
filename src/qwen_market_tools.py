"""Read public, timestamped STAMP market quotes for the Qwen chat workflow."""
import datetime as dt

from .multi_asset import VENUES as CEX_VENUES, quote_snapshot, symbol
from .stamp_pool import live_quote

VENUES = (*CEX_VENUES, "PumpSwap")


def public_spot_quote(pair, venue):
    if not isinstance(pair, str) or not isinstance(venue, str) or venue not in VENUES:
        return {"state": "invalid_request"}
    try:
        pair = symbol(pair)
        if venue == "PumpSwap":
            if pair != "STAMPUSDT":
                return {"state": "invalid_request", "reason": "PumpSwap is configured only for the exact STAMP pool"}
            quote = live_quote(pair)
            return {"state": "pool_valuation" if quote["status"] == "snapshot" else "unavailable", **quote}
        quote = quote_snapshot(pair, venue)
        provider_time = quote["provider_at_utc"]
        if not provider_time:
            return {
                "state": "unverified_exchange_time",
                "symbol": pair,
                "source": quote["source"],
                "retrieved_at_utc": quote["retrieved_at_utc"],
            }
        age = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(provider_time)).total_seconds()
        if not -5 <= age <= 60:
            return {
                "state": "stale_or_invalid_exchange_time",
                "symbol": pair,
                "source": quote["source"],
                "provider_at_utc": provider_time,
                "retrieved_at_utc": quote["retrieved_at_utc"],
            }
        return {"state": "current", **quote}
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError):
        return {"state": "unavailable", "symbol": pair, "venue": venue}
