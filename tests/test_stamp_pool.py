import datetime as dt
import json
import pathlib
import tempfile
import unittest

from src import stamp_pool
from src.context_prediction import pool_features, rows_for
from src.forecast_audit import historical_close


class PoolDataTests(unittest.TestCase):
    def test_requires_the_exact_pumpswap_pool_and_quote_mint(self):
        pool = {"id": "solana_" + stamp_pool.POOL,
                "attributes": {"address": stamp_pool.POOL, "base_token_price_usd": "0.00004",
                               "base_token_price_quote_token": "0.000000045",
                               "price_change_percentage": {"h24": "2"}, "volume_usd": {"h24": "100"},
                               "reserve_in_usd": "2000"},
                "relationships": {key: {"data": {"id": value}} for key, value in
                                  (("dex", "pumpswap"), ("base_token", "solana_" + stamp_pool.MINT),
                                   ("quote_token", "solana_" + stamp_pool.QUOTE_MINT))}}
        value = stamp_pool.pool_quote({"data": pool})
        self.assertEqual(value["lastPrice"], 0.00004)
        self.assertEqual(value["liquidity_usd"], 2000)
        self.assertNotIn("bidPrice", value)
        pool["relationships"]["quote_token"]["data"]["id"] = "solana_wrong"
        with self.assertRaisesRegex(ValueError, "unverified_pumpswap_pool"):
            stamp_pool.pool_quote({"data": pool})

    def test_recovers_only_complete_exact_pool_candles(self):
        hour = 3_600_000
        step = hour // 4
        bars = [[hour + step*i, 2+i, 5+i, 1+i, 3+i, 7, hour+step*(i+1)]
                for i in range(10)]
        primary = {"data":[], "source":"test", "error":"unavailable", "retrieved_at_utc":"2026-12-07T01:00:00Z"}
        child = {"data":bars[:4]+bars[5:], "market":stamp_pool.MARKET,
                 "retrieved_at_utc":"2026-12-07T01:00:01Z"}
        result = stamp_pool.recover_closed_candles(primary,child,"1h","15m",4*hour)
        self.assertEqual(result["data"], [[hour,2,8,1,6,28,2*hour]])
        self.assertEqual(result["restored_candles"], 1)
        self.assertEqual(result["primary_error"], "unavailable")
        self.assertIs(stamp_pool.recover_closed_candles(primary,dict(child,market={}),"1h","15m",4*hour), primary)

    def test_missing_lags_remain_missing_and_labels_use_exact_clock_horizon(self):
        import math
        hour = 3_600_000
        bars = [dict(t=i*hour, c=1+i/100, h=2, l=1, v=10) for i in range(36) if i != 30]
        keyed = {bar["t"]: bar for bar in bars}
        self.assertTrue(math.isnan(pool_features(keyed, 31*hour)[0]))

        class Inputs:
            def vector(self, candles, index):
                return []

        rows, skipped = rows_for(bars, 4, Inputs(), stamp_pool.MARKET)
        pairs = {(r["feature_ms"]-hour, r["target_ms"]-hour) for r in rows}
        self.assertNotIn((26*hour, 30*hour), pairs)
        self.assertIn((27*hour, 31*hour), pairs)
        self.assertTrue(all(b-a == 4*hour for a, b in pairs))
        self.assertGreater(skipped, 0)

    def test_legacy_forecasts_cannot_be_scored_against_pool_candles(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            archive = root / "data/candles"
            archive.mkdir(parents=True)
            due = dt.datetime(2026, 12, 4, tzinfo=dt.timezone.utc)
            bar = {"t": int(due.timestamp()*1000)-900_000, "c": 0.00004, "market_id": stamp_pool.MARKET["id"]}
            (archive / "15m.json").write_text(json.dumps([bar]))
            self.assertIsNone(historical_close(due, due, root))
            self.assertEqual(historical_close(due, due, root, stamp_pool.MARKET["id"]), (bar["c"], due))
