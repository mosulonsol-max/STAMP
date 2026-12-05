"""Resilient independent worker loop. Run under a platform process supervisor."""
import datetime as dt,gc,hmac,json,logging,os,pathlib,signal,time,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
from multi_asset_governor import cycle,audit_records,POOL_RESEARCH_SYMBOLS
from research_storage import load_pair
import pipeline_telemetry
STOP=False
def stop(*_):
 global STOP
 STOP=True
signal.signal(signal.SIGTERM,stop)
signal.signal(signal.SIGINT,stop)
ROOT=pathlib.Path(__file__).resolve().parents[1]
LAST={"success":None,"attempt":None,"error":None,"cycles":0,"failures":0,"running":False,"discovered":0,"processed":0}
REVIEW_STATUSES=("accepted","rejected","pending","unmeasurable")

def settlement_group(record):
 if record.get("outcome"):return "settled"
 if record.get("settlement_status")=="unmeasurable":return "unmeasurable"
 return "pending"

def valid_bearer(header, secret):
 return bool(secret) and hmac.compare_digest(header.encode(),("Bearer "+secret).encode())

class Health(BaseHTTPRequestHandler):
 def do_POST(self):
  path=urlsplit(self.path).path
  if path=="/research/priority":
   from multi_asset import symbol
   from market_gateway import serve
   import watch_priority
   secret=os.getenv("STAMP_PRIORITY_TOKEN","")
   if not valid_bearer(self.headers.get("Authorization",""),secret):
    return self.respond(401,{"error":"authorization_required"})
   try:
    length=int(self.headers.get("Content-Length","0"))
    if not 0<length<=128:return self.respond(400,{"error":"invalid_request_size"})
    pair=symbol(json.loads(self.rfile.read(length))["symbol"])
    if pair in POOL_RESEARCH_SYMBOLS or pair not in serve("universe")["pairs"]:
     return self.respond(422,{"status":"not_in_worker_universe","symbol":pair})
    watch_priority.request(pair)
    return self.respond(202,{"status":"prioritized","symbol":pair})
   except (ValueError,AttributeError,TypeError,KeyError):
    return self.respond(400,{"error":"invalid_symbol"})
   except OSError:
    return self.respond(503,{"error":"catalog_unavailable"})
  if path!="/pipeline/events":return self.respond(404,{"error":"not_found"})
  try:
   length=int(self.headers.get("Content-Length","0"))
   if not 0<length<=2048:return self.respond(400,{"error":"invalid_event_size"})
   auth=self.headers.get("Authorization","")
   if not auth.startswith("Bearer "):return self.respond(401,{"error":"token_required"})
   payload=json.loads(self.rfile.read(length))
   result=pipeline_telemetry.accept(auth[7:],payload)
   return self.respond(200,result)
  except (ValueError,TypeError,KeyError):return self.respond(400,{"error":"invalid_event"})
  except Exception:return self.respond(503,{"error":"telemetry_verification_unavailable"})
 def do_GET(self):
  path=urlsplit(self.path).path
  if path in ("/research/measurements","/research/audit","/research/diagnostics"):
   secret=os.getenv("STAMP_WORKER_DIAGNOSTICS_TOKEN") or os.getenv("STAMP_PRIORITY_TOKEN","")
   if not valid_bearer(self.headers.get("Authorization",""),secret):
    return self.respond(401,{"error":"authorization_required"})
  if path in ("/research/news","/research/engine","/research/loop","/pipeline/events"):
   secret=os.getenv("STAMP_WORKER_READ_TOKEN","")
   if secret and not valid_bearer(self.headers.get("Authorization",""),secret):
    return self.respond(401,{"error":"authorization_required"})
  if path=="/research/news":
   try:
    from news_intelligence import public_snapshot
    pair=parse_qs(urlsplit(self.path).query).get("symbol",[""])[0].upper()
    if pair and (not pair.endswith("USDT") or len(pair)>26 or not pair.isalnum()):return self.respond(400,{"error":"invalid_symbol"})
    if os.getenv("DATABASE_URL"):
     saved=load_pair("__market_news__")
    else:
     from multi_asset_governor import load
     saved=load()
    return self.respond(200,public_snapshot(saved.get("news_intelligence"),pair or None))
   except Exception as exc:return self.respond(503,{"error":"news_intelligence_unavailable","reason":type(exc).__name__})
  if path=="/world/rankings":
   try:
    from session_rankings import snapshot
    code=parse_qs(urlsplit(self.path).query).get("exchange",[""])[0]
    return self.respond(200,snapshot(code))
   except ValueError:return self.respond(400,{"error":"unknown_exchange"})
   except Exception:return self.respond(503,{"error":"rankings_source_unavailable"})
  if path.startswith("/market/"):
   try:
    from market_gateway import serve
    query=parse_qs(urlsplit(self.path).query)
    return self.respond(200,serve(path.rsplit("/",1)[1],query.get("symbol",[""])[0],query.get("venue",[""])[0]))
   except ValueError as exc:return self.respond(400,{"error":str(exc)})
   except Exception as exc:return self.respond(503,{"error":"market_source_unavailable","reason":type(exc).__name__})
  if path=="/research/engine":
   pair=parse_qs(urlsplit(self.path).query).get("symbol",[""])[0].upper()
   if not pair.endswith("USDT") or len(pair)>26 or not pair.isalnum():return self.respond(400,{"error":"invalid_symbol"})
   try:
    from engine_observatory import summarize
    worker={"running":LAST["running"],"cycles":LAST["cycles"],"failures":LAST["failures"],"error":LAST["error"],"last_success_utc":dt.datetime.fromtimestamp(LAST["success"],dt.timezone.utc).isoformat() if LAST["success"] else None,"storage":"postgres" if os.getenv("DATABASE_URL") else "ephemeral_filesystem"}
    return self.respond(200,summarize(load_pair(pair),pair,worker))
   except Exception as exc:return self.respond(503,{"error":"engine_evidence_unavailable","reason":type(exc).__name__})
  if path=="/pipeline/events":
   try:return self.respond(200,pipeline_telemetry.read(parse_qs(urlsplit(self.path).query).get("after",["0"])[0]))
   except ValueError:return self.respond(400,{"error":"invalid_cursor"})
  if path=="/research/measurements":
   pair=parse_qs(urlsplit(self.path).query).get("symbol",["BTCUSDT"])[0].upper()
   if not pair.endswith("USDT") or len(pair)>26 or not pair.isalnum():return self.respond(400,{"error":"invalid_symbol"})
   try:
    archive=load_pair(pair)
    records=[r for r in archive.get("records",[]) if r.get("pair")==pair]
    decisions=(archive.get("autonomous_review") or {}).get("decisions") or {}
    rows=[]
    for rec in records[-200:]:
     outcome=rec.get("outcome") or {}
     decision=decisions.get(rec.get("id")) or {"status":"unreviewed","reason":"no_saved_decision"}
     rows.append({"id":rec.get("id"),"frame":rec.get("frame"),"reference_at_utc":rec.get("reference_at_utc"),"due_at_utc":rec.get("due_at_utc"),"predicted_price":rec.get("predicted_price"),"reference_price":rec.get("reference_price"),"settlement_status":settlement_group(rec),"actual_price":outcome.get("actual_price"),"measured_at_utc":outcome.get("measured_at_utc"),"squared_log_error":outcome.get("squared_log_error"),"baseline_squared_log_error":outcome.get("baseline_squared_log_error"),"decision":decision})
    return self.respond(200,{"symbol":pair,"total_records":len(records),"recent_measurements":rows,"summary":{k:v for k,v in (archive.get("measurement_summary") or {}).items() if k.startswith(pair+"|")},"archive_updated_at_utc":archive.get("loop_updated_at_utc"),"review_updated_at_utc":(archive.get("autonomous_review") or {}).get("checked_at_utc"),"storage":"postgres" if os.getenv("DATABASE_URL") else "ephemeral_filesystem"})
   except Exception as exc:return self.respond(503,{"error":"measurements_unavailable","reason":type(exc).__name__})
  if path=="/research/audit":
   pair=parse_qs(urlsplit(self.path).query).get("symbol",["BTCUSDT"])[0].upper()
   if not pair.endswith("USDT") or len(pair)>26 or not pair.isalnum():return self.respond(400,{"error":"invalid_symbol"})
   try:
    archive=load_pair(pair)
    rows=[r for r in archive.get("records",[]) if r.get("pair")==pair]
    result=audit_records(rows)
    reviews=(archive.get("autonomous_review") or {}).get("decisions") or {}
    pair_reviews=[v for k,v in reviews.items() if k.startswith(pair+"|")]
    result["autonomous_decisions"]={status:sum(v.get("status")==status for v in pair_reviews) for status in REVIEW_STATUSES}
    result["decision_policy"]=(archive.get("autonomous_review") or {}).get("policy")
    result.update({"symbol":pair,"archive_updated_at_utc":archive.get("loop_updated_at_utc"),"storage":"postgres" if os.getenv("DATABASE_URL") else "ephemeral_filesystem","has_records":bool(rows)})
    return self.respond(200,result)
   except Exception as exc:return self.respond(503,{"error":"forecast_audit_unavailable","reason":type(exc).__name__})
  if path=="/research/diagnostics":
   pair=parse_qs(urlsplit(self.path).query).get("symbol",["BTCUSDT"])[0].upper()
   if not pair.endswith("USDT") or len(pair)>26 or not pair.isalnum():return self.respond(400,{"error":"invalid_symbol"})
   try:
    archive=load_pair(pair)
    rows=[r for r in archive.get("records",[]) if r.get("pair")==pair]
    settled=[r for r in rows if settlement_group(r)=="settled"]
    pending=sum(settlement_group(r)=="pending" for r in rows)
    unmeasurable=len(rows)-len(settled)-pending
    selected={k:v for k,v in (archive.get("model_selections") or {}).items() if k.startswith(pair+"|")}
    cycle_result=archive.get("cycle_result") or {}
    failed=(cycle_result.get("failed") or {}).get(pair)
    last_success=LAST.get("success")
    reviews=(archive.get("autonomous_review") or {}).get("decisions") or {}
    pair_reviews=[v for k,v in reviews.items() if k.startswith(pair+"|")]
    stages={"autonomous_review":{"ok":len(pair_reviews)==len(rows),"decisions":{status:sum(v.get("status")==status for v in pair_reviews) for status in REVIEW_STATUSES}},"worker":{"ok":bool(last_success),"last_success_utc":dt.datetime.fromtimestamp(last_success,dt.timezone.utc).isoformat() if last_success else None,"error":LAST.get("error")},"collection":{"ok":pair in (cycle_result.get("processed") or []),"last_cycle_utc":cycle_result.get("at_utc"),"last_failure":failed},"research":{"ok":bool(rows),"records":len(rows)},"forecast":{"ok":bool(rows),"pending":pending,"unmeasurable":unmeasurable},"outcome":{"ok":bool(settled),"settled":len(settled)},"learning":{"ok":bool(settled) and bool([v for k,v in (archive.get("learning") or {}).items() if k.startswith(pair+"|") and v.get("last_outcome_id")]),"evaluations":len(settled)},"model":{"ok":bool(selected),"selected":selected,"note":"research_only; no live-trading approval"}}
    return self.respond(200,{"symbol":pair,"checked_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"archive_updated_at_utc":archive.get("loop_updated_at_utc"),"storage":"postgres" if os.getenv("DATABASE_URL") else "ephemeral_filesystem","stages":stages})
   except Exception as exc:return self.respond(503,{"error":"diagnostics_unavailable","reason":type(exc).__name__})
  if path=="/research/loop":
   pair=parse_qs(urlsplit(self.path).query).get("symbol",[""])[0].upper()
   if not pair.endswith("USDT") or len(pair)>26 or not pair.isalnum():return self.respond(400,{"error":"invalid_symbol"})
   try:
    archive=load_pair(pair)
    records=[r for r in archive.get("records",[]) if r.get("pair")==pair]
    return self.respond(200,{"symbol":pair,"source":"worker_persistent_research_state","storage":"postgres" if os.getenv("DATABASE_URL") else "ephemeral_filesystem","loop_updated_at_utc":archive.get("loop_updated_at_utc"),"archive_checked_at_utc":archive.get("checked_at_utc"),"records_total":len(records),"settled_total":sum(settlement_group(r)=="settled" for r in records),"unmeasurable_total":sum(settlement_group(r)=="unmeasurable" for r in records),"pending_forecasts":[{"id":r.get("id"),"frame":r.get("frame"),"reference_price":r.get("reference_price"),"predicted_price":r.get("predicted_price"),"reference_at_utc":r.get("reference_at_utc"),"due_at_utc":r.get("due_at_utc"),"model_version":r.get("model_version"),"validation_at_issue":r.get("validation_at_issue")} for r in records if settlement_group(r)=="pending"][-40:],"recent_outcomes":[{"id":r.get("id"),"frame":r.get("frame"),"reference_price":r.get("reference_price"),"predicted_price":r.get("predicted_price"),"outcome":r.get("outcome"),"due_at_utc":r.get("due_at_utc")} for r in records if r.get("outcome")][-12:],"learning":{k:v for k,v in archive.get("learning",{}).items() if k.startswith(pair+"|")},"feedback":{k:v for k,v in archive.get("feedback",{}).items() if k.startswith(pair+"|")},"validation":{k:v for k,v in archive.get("validation",{}).items() if k.startswith(pair+"|")},"model_retraining_active":bool([k for k in archive.get("model_selections",{}) if k.startswith(pair+"|")]),"model_selections":{k:v for k,v in archive.get("model_selections",{}).items() if k.startswith(pair+"|")},"venue_evidence":(archive.get("venue_evidence") or {}).get("pairs",{}).get(pair,{}),"measurement_summary":{k:v for k,v in (archive.get("measurement_summary") or {}).items() if k.startswith(pair+"|")},"autonomous_review_counts":{status:sum(v.get("status")==status for k,v in ((archive.get("autonomous_review") or {}).get("decisions") or {}).items() if k.startswith(pair+"|")) for status in REVIEW_STATUSES},"review_updated_at_utc":(archive.get("autonomous_review") or {}).get("checked_at_utc"),"venue_evidence_at_utc":(archive.get("venue_evidence") or {}).get("retrieved_at_utc")})
   except Exception as exc:return self.respond(503,{"error":"research_state_unavailable","reason":type(exc).__name__})
  if path=="/healthz":return self.respond(200,{"alive":True})
  if path not in ("/readyz","/status"):return self.respond(404,{"error":"not_found"})
  state=LAST.copy()
  timestamp=state["success"]
  age=time.time()-timestamp if timestamp is not None else None
  max_age=max(3600,int(os.environ.get("STAMP_WORKER_INTERVAL_SECONDS","1800"))*3)
  fresh=age is not None and 0<=age<max_age
  payload={"healthy":fresh,"last_cycle_age_seconds":round(age) if age is not None else None,"max_cycle_age_seconds":max_age,"running":state["running"],"cycles":state["cycles"],"consecutive_failures":state["failures"],"last_attempt_utc":dt.datetime.fromtimestamp(state["attempt"],dt.timezone.utc).isoformat() if state["attempt"] else None,"last_cycle_utc":dt.datetime.fromtimestamp(timestamp,dt.timezone.utc).isoformat() if timestamp else None,"error":state["error"],"discovered":state["discovered"],"processed":state["processed"],"storage":"postgres" if os.getenv("DATABASE_URL") else "ephemeral_filesystem"}
  return self.respond(200 if fresh else 503,payload)
 def respond(self,code,data):
  body=json.dumps(data).encode()
  self.send_response(code);self.send_header("Content-Type","application/json");self.send_header("Cache-Control","no-store");self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
 def log_message(self,*_):pass
def serve():
 server=ThreadingHTTPServer(("0.0.0.0",int(os.getenv("PORT","10000"))),Health)
 server.serve_forever()
def release_cycle_memory():
 gc.collect()
 # A long-lived Linux worker can retain freed pages in libc's heap.
 if os.name=="posix":
  import ctypes
  trim=getattr(ctypes.CDLL(None),"malloc_trim",None)
  if trim:trim(0)

def run(interval=None):
 logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
 interval=max(60,int(interval or os.environ.get("STAMP_WORKER_INTERVAL_SECONDS","1800")))
 failures=0
 while not STOP:
  start=time.monotonic()
  LAST.update(attempt=time.time(),running=True)
  try:
   result=cycle()
   coverage=result.get("coverage") or {}
   logging.info("cycle ok discovered=%s processed=%s record_count=%s",coverage.get("discovered"),coverage.get("processed_this_cycle"),len(result.get("records") or []))
   review=(result.get("autonomous_review") or {}).get("counts") or {}
   measured=result.get("measurement_summary") or {}
   measured_total=sum(int(v.get("settled") or 0) for v in measured.values())
   trained=sum(bool(v) for v in (result.get("model_selections") or {}).values())
   logging.info("measurement evidence accepted=%s rejected=%s pending=%s learning_settled=%s selected_models=%s review_at=%s",review.get("accepted",0),review.get("rejected",0),review.get("pending",0),measured_total,trained,(result.get("autonomous_review") or {}).get("checked_at_utc"))
   logging.info("model selection diagnostics %s",json.dumps(result.get("model_selection_diagnostics") or {},sort_keys=True))
   actual=len((result.get("cycle_result") or {}).get("processed") or [])
   if not coverage.get("discovered") or actual==0:raise RuntimeError("market_discovery_or_data_collection_failed")
   LAST.update(discovered=coverage["discovered"],processed=actual)
   failures=0
   LAST.update(success=time.time(),error=None,failures=0,cycles=LAST["cycles"]+1)
  except Exception:
   failures+=1
   LAST.update(error="cycle_failed",failures=failures)
   logging.exception("cycle failed: will retry")
  finally:
   LAST["running"]=False
   if "result" in locals():del result
   release_cycle_memory()
  backoff=min(interval, min(300,2**min(8,failures))) if failures else interval
  sleep=max(1,backoff-(time.monotonic()-start)) if failures else max(1,interval-(time.monotonic()-start))
  end=time.monotonic()+sleep
  while not STOP and time.monotonic()<end:
   time.sleep(min(2,end-time.monotonic()))
if __name__=="__main__":
 threading.Thread(target=run,daemon=True).start()
 serve()
