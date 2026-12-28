import unittest
import datetime as dt
from src.forecast_health import refresh_report, parse

class RuntimeFreshness(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime(2026,12,28,18,0,tzinfo=dt.timezone.utc)
        self.report={"last_forecast_utc":"2026-12-28T17:50:00Z","last_market_observation_utc":"2026-12-28T17:50:00Z","model_validated":False,"reasons":[]}
    def test_fresh_does_not_validate(self):
        out=refresh_report(self.report,self.now)
        self.assertEqual(out["status"],"healthy")
        self.assertFalse(out["model_validated"])
    def test_cache_expires(self):
        out=refresh_report(self.report,self.now+dt.timedelta(hours=3))
        self.assertEqual(out["status"],"degraded")
        self.assertIn("market_snapshot_stale",out["reasons"])
        self.assertIn("forecast_not_issued_recently",out["reasons"])
    def test_future_timestamp_rejected(self):
        out=refresh_report(self.report,self.now-dt.timedelta(hours=1))
        self.assertIn("forecast_timestamp_in_future",out["reasons"])
        self.assertIn("market_timestamp_in_future",out["reasons"])
    def test_naive_and_missing(self):
        self.assertIsNone(parse("2026-12-28T18:00:00"))
        self.assertEqual(refresh_report({},self.now)["status"],"degraded")
    def test_baseline_reason_preserved(self):
        self.report["reasons"]=["only_pool_quote_baseline_available"]
        self.assertIn("only_pool_quote_baseline_available",refresh_report(self.report,self.now)["reasons"])
