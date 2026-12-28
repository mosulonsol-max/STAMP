import datetime as dt, unittest
from stamp_readiness import audit,UTC
class Readiness(unittest.TestCase):
 def setUp(self):
  self.now=dt.datetime(2026,12,29,tzinfo=UTC);now=self.now.isoformat()
  self.d={"workflow_health.json":{"pipeline_passed":True,"timestamp_utc":now,"steps":{"test":"success"},"trace":[]},"candle_quality.json":{x:{"count":100,"gaps":0,"last_open_ms":1} for x in ("15m","1h","4h","1d")},"forecast_scorecard.json":{"generated_at_utc":now,"evaluated_total":77,"evaluated_historical_total":1111,"models":{"m":{"promotion_eligible":True}}},"model_diagnosis.json":{"generated_at_utc":now},"latest.json":{"raw":{"pumpswap":{"ticker":{"retrieved_at_utc":now,"data":{"lastPrice":.001},"error":None}}}}}
 def result(self):return audit(self.d,"a"*40,self.now)
 def test_healthy(self):self.assertTrue(self.result()["marketEvidenceReady"])
 def test_stale_quote(self):
  self.d["latest.json"]["raw"]["pumpswap"]["ticker"]["retrieved_at_utc"]=(self.now-dt.timedelta(hours=1)).isoformat();self.assertIn("live_quote_missing_or_stale",self.result()["blockers"])
 def test_future_quote(self):
  self.d["latest.json"]["raw"]["pumpswap"]["ticker"]["retrieved_at_utc"]=(self.now+dt.timedelta(minutes=1)).isoformat();self.assertFalse(self.result()["marketEvidenceReady"])
 def test_nan_price(self):
  self.d["latest.json"]["raw"]["pumpswap"]["ticker"]["data"]["lastPrice"]=float("nan");self.assertFalse(self.result()["marketEvidenceReady"])
 def test_missing_bars(self):
  self.d["candle_quality.json"]["1h"]["gaps"]=25;r=self.result();self.assertEqual(r["evidence"]["candles"]["1h"]["missingPct"],20);self.assertIn("candle_gaps_1h",r["blockers"])
 def test_no_model(self):
  self.d["forecast_scorecard.json"]["models"]["m"]["promotion_eligible"]=False;self.assertIn("no_validated_forecast_model",self.result()["blockers"])
 def test_failed_workflow(self):
  self.d["workflow_health.json"]["steps"]["test"]="failure";self.assertFalse(self.result()["marketEvidenceReady"])
 def test_bad_telemetry(self):
  self.d["workflow_health.json"]["trace"]=[{"telemetry_failed":2}];self.assertIn("pipeline_telemetry_delivery_failed",self.result()["blockers"])
 def test_stale_model(self):
  self.d["model_diagnosis.json"]["generated_at_utc"]=(self.now-dt.timedelta(hours=3)).isoformat();self.assertIn("forecast_evidence_stale",self.result()["blockers"])
if __name__=="__main__":unittest.main()
