import datetime as dt
import os
import tempfile
import unittest
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError
from src import gecko_quota, stamp_pool

class QuotaTests(unittest.TestCase):
    def test_retry_after_seconds_and_http_date(self):
        h=Message(); h["Retry-After"]="180"
        self.assertEqual(gecko_quota.retry_after_seconds(h,0),180)
        h.replace_header("Retry-After","Thu, 01 Jan 1970 00:03:00 GMT")
        self.assertEqual(gecko_quota.retry_after_seconds(h,0),180)

    def test_429_cooldown_shared_persisted_without_truncation(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"STAMP_GECKO_STATE_DIR":folder}):
            h=Message(); h["Retry-After"]="180"
            def rejected(): raise HTTPError("https://api.geckoterminal.com",429,"Too Many Requests",h,None)
            with self.assertRaises(HTTPError):
                gecko_quota.gecko_request(rejected,0)
            with self.assertRaises(gecko_quota.RateDeferred):
                gecko_quota.gecko_request(lambda: self.fail("quota bypassed"),0)
            with gecko_quota.locked_state(gecko_quota.state_directory()) as (until,_):
                self.assertGreaterEqual(until-gecko_quota.time.time(),175)

    def test_success_request_spacing_and_no_burst(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"STAMP_GECKO_STATE_DIR":folder}):
            self.assertEqual(gecko_quota.gecko_request(lambda: 1,0),1)
            with self.assertRaises(gecko_quota.RateDeferred):
                gecko_quota.gecko_request(lambda: self.fail("burst"),0)

    def test_worker_does_not_retry_429_independently(self):
        with patch.object(stamp_pool,"public_json",side_effect=HTTPError("https://api.geckoterminal.com",429,"Too Many Requests",None,None)) as request:
            with self.assertRaises(HTTPError): stamp_pool.load_json("url",True)
            self.assertEqual(request.call_count,1)

class CandleCacheTests(unittest.TestCase):
    def test_exact_closed_data_only_and_error_timestamp_preserved(self):
        step=900000
        current={"data":None,"error":"HTTP 429","retrieved_at_utc":"1970-01-01T02:00:00Z"}
        previous={"market":stamp_pool.MARKET,"source":"provider","retrieved_at_utc":"1970-01-01T01:00:00Z",
          "data":[[step,2,4,1,3,5,2*step],[2*step,2,4,1,3,0,3*step],
                  [3*step,2,4,1,3,5,4*step],[4*step,2,4,1,3,5,5*step]]}
        out=stamp_pool.cached_15m(current,previous,4*step)
        self.assertEqual([r[0] for r in out["data"]],[step,3*step])
        self.assertEqual(out["retrieved_at_utc"],previous["retrieved_at_utc"])
        self.assertEqual(out["attempted_at_utc"],current["retrieved_at_utc"])
        self.assertEqual(out["error"],"HTTP 429")
        self.assertTrue(out["cached"])
        self.assertIs(stamp_pool.cached_15m(current,dict(previous,market={}),4*step),current)

if __name__=="__main__": unittest.main()
