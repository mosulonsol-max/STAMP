"""Security and rendering regressions for the private STAMP dashboard."""
import base64,datetime,io,importlib.util,json,os,pathlib,sys,tempfile,unittest,threading,http.client
from http.server import ThreadingHTTPServer
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
import private_dashboard as app
class PrivateDashboardTests(unittest.TestCase):
 def test_direct_github_connection_is_not_assumed_from_configured_token(self):
  self.assertEqual(app.github_connection_state(None,True),"not_checked")
  self.assertEqual(app.github_connection_state(None,False),"not_configured")
  self.assertEqual(app.github_connection_state({"source":"deployment_snapshot"},True),"not_checked")
  self.assertEqual(app.github_connection_state({"source":"private_github_api","errors":{}},True),"connected")
  self.assertEqual(app.github_connection_state({"source":"private_github_api","errors":{"candles/1h.json":"HTTPError"}},True),"degraded")
  self.assertEqual(app.github_connection_state({"source":"private_github_api","errors":{"latest.json":"HTTPError"}},True),"failed")
  self.assertEqual(app.github_connection_state({"source":"deployment_snapshot_github_fallback","github_errors":{"latest.json":"HTTPError"}},True),"failed_fallback")
 def test_engine_history_proxy_returns_saved_worker_data(self):
  upstream={"symbol":"BTCUSDT","source":"worker_recorded_computation","coverage":{"pair_records":3}}
  response=io.BytesIO(json.dumps(upstream).encode())
  with patch.dict(os.environ,{"DASHBOARD_USER":"private","DASHBOARD_PASSWORD":"test-only"}), patch.object(app,"urlopen",return_value=response) as fetch:
   with ThreadingHTTPServer(("127.0.0.1",0),app.Handler) as server:
    worker=threading.Thread(target=server.serve_forever,daemon=True)
    worker.start()
    conn=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=3)
    try:
     header="Basic "+base64.b64encode(b"private:test-only").decode()
     conn.request("GET","/api/engine-state?symbol=BTCUSDT",headers={"Authorization":header})
     result=conn.getresponse()
     self.assertEqual(result.status,200)
     self.assertEqual(json.load(result),upstream)
     self.assertTrue(fetch.call_args.args[0].full_url.endswith("/research/engine?symbol=BTCUSDT"))
    finally:
     conn.close()
     server.shutdown()

 def test_workspace_uses_only_the_matching_pool_journal_for_stamp(self):
  snapshot={"market":{"price":0.00004,"provenance":app.stamp_pool.MARKET},
            "candles":{"1h":[{"t":1796410800000,"o":0.00003,"h":0.00005,"l":0.00002,"c":0.00004}]},
            "forecasts":{"1h":{"forecast":{"predicted_price":0.27}}},"forecast_review":{
             "rows":[{"id":"issued","horizon":"1h","predicted_price":0.00005}]}}
  with patch.object(app,"cached_research_only",return_value=snapshot), patch.object(app,"worker_research") as worker:
   result=app.research_workspace("STAMPUSDT")
   worker.assert_not_called()
  self.assertEqual(result["instrument"]["price_currency"],"USD")
  self.assertEqual(result["research"]["hourly_candles"],snapshot["candles"]["1h"])
  self.assertIsNone(result["engine"])
  self.assertEqual(result["research"]["forecasts"]["1h"]["id"],"issued")
  self.assertEqual(result["research"]["forecasts"]["1h"]["predicted_price"],0.00005)
  self.assertNotIn("forecasts",result["project"])

 def test_workspace_rejects_stamp_archive_from_a_different_market(self):
  snapshot={"market":{"price":0.00004}}
  with patch.object(app,"cached_research_only",return_value=snapshot):
   result=app.research_workspace("STAMPUSDT")
  self.assertEqual(result["instrument"]["venue"],"PumpSwap")
  self.assertIsNone(result["research"])

 def test_workspace_preserves_worker_when_archive_is_missing(self):
  engine={"symbol":"SOLUSDT","source":"worker_recorded_computation","coverage":{"pair_records":3}}
  with patch.object(app,"cached_research_only",return_value=None), patch.object(
      app,"urlopen",return_value=io.BytesIO(json.dumps(engine).encode())):
   result=app.research_workspace("SOLUSDT")
  self.assertEqual(result["engine"],engine)
  self.assertEqual(result["research"]["issued"],3)
  self.assertEqual(result["research"]["currency"],"USDT")

 def test_workspace_preserves_project_operations_when_worker_fails(self):
  snapshot={"market":{},"health":{"passed":True,"run":"42"}}
  mismatched={"symbol":"ETHUSDT","source":"worker_recorded_computation"}
  with patch.object(app,"cached_research_only",return_value=snapshot), patch.object(
      app,"urlopen",return_value=io.BytesIO(json.dumps(mismatched).encode())):
   result=app.research_workspace("BTCUSDT")
  self.assertIsNone(result["research"])
  self.assertEqual(result["project"]["run"],"42")
  self.assertTrue(result["project"]["passed"])

 def test_full_workspace_keeps_archived_candles_when_pool_is_unavailable(self):
  bar={"t":1796410800000,"o":0.00003,"h":0.00005,"l":0.00002,"c":0.00004}
  snapshot={"market":{"price":0.00004,"provenance":app.stamp_pool.MARKET},"candles":{"4h":[bar]}}
  with patch.object(app,"cached_research_only",return_value=snapshot),patch.object(app,"stamp_market_update",side_effect=OSError):
   data=app.full_workspace("STAMPUSDT","4h")
  self.assertEqual(data["market"]["status"],"archived")
  self.assertEqual(data["market"]["candles"],[bar])
  self.assertEqual(data["instrument"]["id"],app.stamp_pool.MARKET["id"])

 def test_authentication_denies_missing_and_invalid(self):
  with patch.dict(os.environ,{"DASHBOARD_USER":"private","DASHBOARD_PASSWORD":"long-test-password"},clear=True):
   self.assertFalse(app.authorized(None))
   self.assertFalse(app.authorized("Bearer abc"))
   self.assertFalse(app.authorized("Basic invalid@@"))
   self.assertFalse(app.authorized("Basic "+base64.b64encode(b"private:wrong").decode()))
   self.assertTrue(app.authorized("Basic "+base64.b64encode(b"private:long-test-password").decode()))
 def test_http_requires_auth_for_ui_and_market_api(self):
  with patch.dict(os.environ,{"DASHBOARD_USER":"private","DASHBOARD_PASSWORD":"long-test-password"},clear=True):
   server=ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
   worker=threading.Thread(target=server.serve_forever,daemon=True)
   worker.start()
   try:
    conn=http.client.HTTPConnection("127.0.0.1",server.server_address[1],timeout=3)
    for path in ("/api/workspace","/api/dashboard","/api/pipeline/live","/api/pipeline/events","/api/research/workspace?symbol=BTCUSDT","/assets/workspace.js"):
     conn.request("GET",path)
     res=conn.getresponse()
     self.assertEqual(res.status,401)
     res.read()
    conn.request("GET","/")
    res=conn.getresponse();self.assertEqual(res.status,200)
    self.assertIn(b'action="/login"',res.read())
    with patch.object(app,"cached",return_value={"source":"deployment_snapshot","market":{"price":0.0001851},"observed_utc":"2026-10-22T11:24:29Z"}):
     header="Basic "+base64.b64encode(b"private:long-test-password").decode()
     conn.request("GET","/api/dashboard",headers={"Authorization":header})
     res=conn.getresponse()
     self.assertEqual(res.status,200)
     self.assertEqual(res.getheader("Cache-Control"),"no-store, max-age=0")
     self.assertEqual(json.loads(res.read())["market"]["price"],0.0001851)
    conn.request("GET","/healthz")
    res=conn.getresponse()
    self.assertEqual(res.status,200)
    self.assertEqual(res.read(),b"ok")
    conn.close()
   finally:
    server.shutdown()
    server.server_close()
    worker.join(timeout=3)
 def test_cookie_login_protects_api_and_survives_browser_subrequests(self):
  with patch.dict(os.environ,{"DASHBOARD_USER":"private","DASHBOARD_PASSWORD":"long-test-password"},clear=True):
   server=ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
   worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
   try:
    conn=http.client.HTTPConnection("127.0.0.1",server.server_address[1],timeout=3)
    form="user=private&password=long-test-password"
    conn.request("POST","/login",body=form,headers={"Content-Type":"application/x-www-form-urlencoded"})
    res=conn.getresponse();self.assertEqual(res.status,303)
    cookie=res.getheader("Set-Cookie");self.assertIn("HttpOnly",cookie);self.assertIn("Secure",cookie)
    res.read()
    with patch.object(app,"cached",return_value={"market":{"price":0.0002}}):
     conn.request("GET","/api/dashboard",headers={"Cookie":cookie.split(";",1)[0]})
     res=conn.getresponse();self.assertEqual(res.status,200)
     self.assertEqual(json.loads(res.read())["market"]["price"],0.0002)
    conn.request("POST","/login",body="user=private&password=wrong",headers={"Content-Type":"application/x-www-form-urlencoded"})
    res=conn.getresponse();self.assertEqual(res.status,401);res.read()
    self.assertFalse(app.session_valid("stamp_session=bad"))
    conn.close()
   finally:
    server.shutdown();server.server_close();worker.join(timeout=3)
 def test_complete_login_session_loads_html_assets_research_and_logout(self):
  archived={"market":{"price":0.0001751},"observed_utc":"2026-10-22T23:30:00Z","source":"deployment_snapshot","candles":{}}
  with patch.dict(os.environ,{"DASHBOARD_USER":"private","DASHBOARD_PASSWORD":"test-long-password"},clear=True),patch.object(app,"read_embedded",return_value=archived),patch.object(app,"fetch_mexc_quote",return_value={"status":"unavailable"}):
   server=ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
   worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
   try:
    conn=http.client.HTTPConnection("127.0.0.1",server.server_address[1],timeout=4)
    conn.request("GET","/")
    res=conn.getresponse();self.assertEqual(res.status,200)
    self.assertIn(b'action="/login"',res.read())
    conn.request("POST","/login",body="user=private&password=test-long-password",headers={"Content-Type":"application/x-www-form-urlencoded"})
    res=conn.getresponse();self.assertEqual(res.status,303)
    cookie=res.getheader("Set-Cookie").split(";",1)[0];res.read()
    for path,expected in (("/",b'id="market-form"'),("/assets/workspace.js",b'function refresh()'),("/assets/workspace.css",b'body'),("/api/dashboard-lite",b'0.0001751'),("/api/status",b'"api": "ok"')):
     conn.request("GET",path,headers={"Cookie":cookie})
     res=conn.getresponse();self.assertEqual(res.status,200,path)
     self.assertIn(expected,res.read(),path)
    conn.request("POST","/logout",headers={"Cookie":cookie})
    res=conn.getresponse();self.assertEqual(res.status,303)
    self.assertIn("Max-Age=0",res.getheader("Set-Cookie"));res.read()
    conn.close()
   finally:
    server.shutdown();server.server_close();worker.join(timeout=3)
 def test_authenticated_live_quote_and_freshness_diagnostics(self):
  archived={"market":{"price":0.00017},"observed_utc":"2026-10-22T23:30:00Z","source":"deployment_snapshot"}
  live={"status":"fresh","price":0.0001777,"change_24h_pct":1.8,"retrieved_at_utc":"2026-10-22T23:31:00Z"}
  with patch.dict(os.environ,{"DASHBOARD_USER":"private","DASHBOARD_PASSWORD":"long-test-password","GITHUB_READ_TOKEN":""},clear=True),patch.object(app,"read_embedded",return_value=archived),patch.object(app,"fetch_mexc_quote",return_value=live):
   server=ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
   worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
   try:
    conn=http.client.HTTPConnection("127.0.0.1",server.server_address[1],timeout=3)
    conn.request("GET","/api/quote")
    res=conn.getresponse();self.assertEqual(res.status,401);res.read()
    auth={"Authorization":"Basic "+base64.b64encode(b"private:long-test-password").decode()}
    conn.request("GET","/api/quote",headers=auth)
    res=conn.getresponse();self.assertEqual(res.status,200)
    payload=json.loads(res.read());self.assertEqual(payload["quote"]["price"],0.0001777)
    conn.request("GET","/api/status",headers=auth)
    res=conn.getresponse();self.assertEqual(res.status,200)
    status=json.loads(res.read());self.assertEqual(status["research_source"],"deployment_snapshot")
    self.assertFalse(status["github_refresh_enabled"])
    self.assertGreaterEqual(status["observation_age_seconds"],0)
    conn.close()
   finally:
    server.shutdown();server.server_close();worker.join(timeout=3)
 def test_recovery_api_returns_archived_research_without_network(self):
  archived={"source":"deployment_snapshot","observed_utc":"2026-10-22T10:00:00Z","market":{"price":0.00019}}
  with patch.dict(os.environ,{"DASHBOARD_USER":"private","DASHBOARD_PASSWORD":"test-password"},clear=True),patch.object(app,"read_embedded",return_value=archived),patch.object(app,"fetch_mexc_quote",side_effect=AssertionError("should not call network")),patch.dict(app.CACHE,{"time":0.0,"payload":None},clear=True):
   server=ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
   worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
   try:
    conn=http.client.HTTPConnection("127.0.0.1",server.server_address[1],timeout=3)
    conn.request("GET","/api/dashboard-lite")
    response=conn.getresponse();self.assertEqual(response.status,401);response.read()
    auth={"Authorization":"Basic "+base64.b64encode(b"private:test-password").decode()}
    conn.request("GET","/api/dashboard-lite",headers=auth)
    response=conn.getresponse();self.assertEqual(response.status,200)
    payload=json.loads(response.read())
    self.assertEqual(payload["market"]["price"],0.00019)
    self.assertEqual(payload["live_quote"]["status"],"unavailable")
    self.assertEqual(payload["source"],"deployment_snapshot_recovery")
    conn.request("GET","/api/status",headers=auth)
    response=conn.getresponse();self.assertEqual(response.status,200)
    self.assertTrue(json.loads(response.read())["embedded_research"])
    conn.close()
   finally:
    server.shutdown();server.server_close();worker.join(timeout=3)

 def test_github_failure_falls_back_to_archived_research(self):
  archived={"market":{"price":0.00019},"observed_utc":"2026-10-22T10:00:00Z"}
  broken={"market":{"price":None},"live_quote":{"status":"unavailable"},"errors":{"latest.json":"HTTPError"}}
  with patch.dict(os.environ,{"GITHUB_READ_TOKEN":"test-token"},clear=True),patch.object(app,"build",return_value=broken),patch.object(app,"read_embedded",return_value=archived),patch.dict(app.CACHE,{"time":0.0,"payload":None},clear=True):
   result=app.cached()
   self.assertEqual(result["market"]["price"],0.00019)
   self.assertEqual(result["source"],"deployment_snapshot_github_fallback")
   self.assertEqual(result["github_errors"]["latest.json"],"HTTPError")
 def test_diagnostics_reports_snapshot_freshness_without_credentials(self):
  archived={"market":{"price":0.00019},"observed_utc":"2026-10-22T10:00:00Z"}
  with patch.dict(os.environ,{"DASHBOARD_USER":"private","DASHBOARD_PASSWORD":"long-test-password","GITHUB_READ_TOKEN":""},clear=True),patch.object(app,"read_embedded",return_value=archived):
   server=ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
   worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
   try:
    conn=http.client.HTTPConnection("127.0.0.1",server.server_address[1],timeout=3)
    conn.request("GET","/api/diagnostics")
    res=conn.getresponse();self.assertEqual(res.status,401);res.read()
    header="Basic "+base64.b64encode(b"private:long-test-password").decode()
    conn.request("GET","/api/diagnostics",headers={"Authorization":header})
    res=conn.getresponse();self.assertEqual(res.status,200)
    body=res.read().decode();payload=json.loads(body)
    self.assertTrue(payload["snapshot_available"])
    self.assertFalse(payload["github_live_refresh_configured"])
    self.assertNotIn("long-test-password",body)
    conn.close()
   finally:server.shutdown();server.server_close();worker.join(timeout=3)
 def test_forecast_history_joins_outcomes_without_fabricating_results(self):
  events=[
   {"event":"forecast","id":"f1","created_at_utc":"2026-10-22T10:00:00Z","due_at_utc":"2026-10-22T11:00:00Z","predicted_log_return":0.02,"reference_price":0.00018,"model_version":"shadow","forecast_class":"shadow_unvalidated"},
   {"event":"outcome","forecast_id":"f1","status":"evaluated","actual_price":0.000181,"actual_log_return":0.0055,"direction_correct":True},
   {"event":"forecast","id":"f2","created_at_utc":"2026-10-22T12:00:00Z","due_at_utc":"2026-10-22T13:00:00Z","predicted_log_return":-0.01,"reference_price":0.000181},
   {"event":"outcome","forecast_id":"f2","status":"missing_timely_observation"},
   {"event":"forecast","id":"f3","created_at_utc":"2099-10-22T12:00:00Z","due_at_utc":"2099-10-22T13:00:00Z","predicted_log_return":-0.01,"reference_price":0.000182}
  ]
  history=app.recent_forecasts(events)
  self.assertEqual([x["status"] for x in history],["pending","missing_timely_observation","evaluated"])
  self.assertIsNone(history[1]["actual_price"])
  self.assertIsNone(history[0]["actual_price"])
  self.assertTrue(history[2]["direction_correct"])
  self.assertEqual(history[2]["actual_price"],0.000181)
 def test_live_quote_has_independent_timestamp_and_correct_percent(self):
  stamp=datetime.datetime.now(datetime.timezone.utc)
  provider=int(stamp.timestamp()*1000)
  payload=json.dumps({"symbol":"STAMPUSDT","lastPrice":"0.0001837","bidPrice":"0.0001836","askPrice":"0.0001838","priceChangePercent":"0.042","quoteVolume":"1250","closeTime":provider}).encode()
  class Response(io.BytesIO):
   status=200
  with patch.object(app,"urlopen",return_value=Response(payload)):
   result=app.fetch_mexc_quote()
  self.assertEqual(result["status"],"fresh")
  self.assertEqual(result["price"],0.0001837)
  self.assertAlmostEqual(result["change_24h_pct"],4.2)
  self.assertIsNotNone(result["provider_at_utc"])
 def test_live_quote_fails_closed_on_bad_symbol(self):
  class Response(io.BytesIO):
   status=200
  with patch.object(app,"urlopen",return_value=Response(b'{"symbol":"WRONG","lastPrice":"1"}')):
   result=app.fetch_mexc_quote()
  self.assertEqual(result["status"],"unavailable")
  self.assertNotIn("price",result)
 def test_numeric_safety(self):
  self.assertIsNone(app.num(float("nan")))
  self.assertIsNone(app.num(float("inf")))
  self.assertIsNone(app.num("bad"))
  self.assertEqual(app.num("1.5"),1.5)
 def test_freshness(self):
  self.assertIsNone(app.age(None))
  self.assertIsNone(app.age("bad"))
 def test_dashboard_build_uses_snapshot_and_does_not_leak_secrets(self):
  fake={"latest.json":{"raw":{"collected_at_utc":"2020-01-01T00:00:00+00:00","mexc":{"ticker":{"data":{"lastPrice":"0.0002","priceChangePercent":"0.01"}}}},"analysis":{"advanced_indicators":{"1h":{"rsi14_simple":55}},"recent_executed_trades":{"aggressive_buy_notional_usdt":42},"forecast_1h":"insufficient_evidence"}},"workflow_health.json":{"pipeline_passed":True},"learning_controller.json":{"champion":None},"forecast_scorecard.json":{"forecasts_total":3},"candle_quality.json":{},"observations.jsonl":[]}
  def reader(path,token):return fake.get(path,[] if path.startswith("candles/") else {}),None
  with patch.dict(os.environ,{"DASHBOARD_PASSWORD":"SECRET_NEVER_EXPOSE","GITHUB_READ_TOKEN":""}),patch.object(app,"load",side_effect=reader),patch.object(app,"fetch_mexc_quote",return_value={"status":"unavailable"}):
   result=app.build()
   self.assertEqual(result["market_status"],"STALE")
   self.assertEqual(result["market"]["price"],0.0002)
   self.assertEqual(result["health"]["passed"],True)
   self.assertEqual(result["technical"]["1h"]["rsi14_simple"],55)
   self.assertEqual(result["market"]["trades"]["aggressive_buy_notional_usdt"],42)
   self.assertEqual(result["forecasts"]["1h"],"insufficient_evidence")
   self.assertNotIn("SECRET_NEVER_EXPOSE",json.dumps(result))
if __name__=="__main__":unittest.main()
