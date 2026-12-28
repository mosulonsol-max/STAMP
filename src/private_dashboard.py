"""Private read-only STAMP web dashboard. Optional private GitHub API refresh."""
import base64,datetime as dt,hmac,json,math,os,pathlib,threading,time,zlib,hashlib,secrets
from concurrent.futures import ThreadPoolExecutor,as_completed
from functools import lru_cache
from html import escape
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError
from urllib.parse import urlsplit,quote,parse_qs,urlencode
try:
 from src.market_events import STAMP, dashboard_events, pair_market_flow, symbol as event_symbol
 from src.operations import archive_view, worker_status
 from src.pipeline_live import worker_request
 from src.market_flow import exchange_depth_snapshot, market_flow_snapshot
 from src.market_updates import market_update
 from src import market_map
 from src.wallet_observer import observe as observe_wallet
except ModuleNotFoundError:
 from market_events import STAMP, dashboard_events, pair_market_flow, symbol as event_symbol
 from operations import archive_view, worker_status
 from pipeline_live import worker_request
 from market_flow import exchange_depth_snapshot, market_flow_snapshot
 from market_updates import market_update
 import market_map
 from wallet_observer import observe as observe_wallet
ROOT=pathlib.Path(__file__).resolve().parents[1]
REPO="mosulonsol-max/STAMP"
PATHS=("latest.json","workflow_health.json","operations.json","learning_controller.json","forecast_scorecard.json","forecast_activity.json","forecast_journal.jsonl","candles/15m.json","candles/1h.json","candles/4h.json","candles/1d.json","autonomous_lab.json","lab_experiments.json","lab_evaluations.json","lab_decisions.json")
CACHE={"time":0.0,"payload":None}
LOCK=threading.Lock()
def age(stamp):
 try:
  when=dt.datetime.fromisoformat(str(stamp).replace("Z","+00:00"))
  if when.tzinfo is None:return None
  return max(0,int((dt.datetime.now(dt.timezone.utc)-when).total_seconds()))
 except (ValueError,TypeError,OverflowError):return None
def num(v):
 try:
  f=float(v)
  return f if math.isfinite(f) else None
 except (TypeError,ValueError):return None
def load(path,token):
 if path not in PATHS:raise ValueError("path")
 try:
  if token:
   url="https://api.github.com/repos/"+REPO+"/contents/"+quote("data/"+path,safe="/")+"?ref=main"
   req=Request(url,headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github.raw+json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"STAMP-private-dashboard"})
   with urlopen(req,timeout=12) as res:raw=res.read(3000001)
  else:raw=(ROOT/"data"/path).read_bytes()
  if len(raw)>3000000:raise ValueError("size")
  text=raw.decode("utf-8")
  return ([json.loads(line) for line in text.splitlines() if line.strip()] if path.endswith(".jsonl") else json.loads(text)),None
 except HTTPError as exc:
  return ([] if path.endswith(".jsonl") or path.startswith("candles/") else {}),"HTTP_"+str(exc.code)
 except (OSError,URLError,ValueError,UnicodeError) as exc:
  return ([] if path.endswith(".jsonl") or path.startswith("candles/") else {}),type(exc).__name__
@lru_cache(maxsize=2)
def market_fear_greed(_refresh_bucket):
 """Retrieve the provider's daily Bitcoin sentiment benchmark."""
 req=Request("https://api.alternative.me/fng/?limit=1",headers={"Accept":"application/json","User-Agent":"STAMP-Nexus"})
 with urlopen(req,timeout=6) as response:
  result=json.loads(response.read(8192))
 row=result["data"][0]
 value=int(row["value"])
 classification=row["value_classification"]
 stamp=dt.datetime.fromtimestamp(int(row["timestamp"]),dt.timezone.utc)
 now=dt.datetime.now(dt.timezone.utc)
 if not 0<=value<=100 or classification not in ("Extreme Fear","Fear","Neutral","Greed","Extreme Greed") or not 0<stamp.timestamp()<=now.timestamp()+300:
  raise ValueError("invalid_fear_greed_reading")
 return {"value":value,"classification":classification,"observed_at_utc":stamp.isoformat(),"source":"Alternative.me"}

try:
 from src import stamp_pool
except ImportError:
 import stamp_pool

@lru_cache(maxsize=20)
def _stamp_market_update(frame,bucket):
 if frame not in stamp_pool.FRAMES:raise ValueError("invalid_live_interval")
 with ThreadPoolExecutor(max_workers=2) as pool:
  quote=pool.submit(stamp_pool.live_quote)
  record=stamp_pool.candle_record(frame,limit=240)
 now_ms=int(time.time()*1000)
 try:
  from src.market_updates import recent_candles
 except ImportError:
  from market_updates import recent_candles
 closed,forming=recent_candles(record["data"],stamp_pool.FRAMES[frame][2],now_ms)
 return {"symbol":"STAMPUSDT","frame":frame,"quote":quote.result(),"market":stamp_pool.MARKET,
         "closed":closed,"forming":forming,"observed_at_utc":record["retrieved_at_utc"],
         "candle_source":record["source"],"candle_error":record["error"]}

def stamp_market_update(frame):
 return _stamp_market_update(frame,int(time.monotonic()//20))

def fetch_mexc_quote(symbol="STAMPUSDT"):
 """Independently timestamped public MEXC ticker; never a substitute for archived analytics."""
 url="https://api.mexc.com/api/v3/ticker/24hr?symbol="+quote(symbol,safe="")
 try:
  req=Request(url,headers={"Accept":"application/json","User-Agent":"STAMP-private-dashboard/1.0"})
  with urlopen(req,timeout=5) as response:
   if response.status!=200:raise ValueError("unexpected_http_status")
   raw=response.read(16385)
  if len(raw)>16384:raise ValueError("oversized_quote")
  ticker=json.loads(raw)
  if not isinstance(ticker,dict) or ticker.get("symbol")!=symbol:raise ValueError("unexpected_symbol")
  price=num(ticker.get("lastPrice"));bid=num(ticker.get("bidPrice"));ask=num(ticker.get("askPrice"))
  if not price or price<=0 or (bid is not None and bid<=0) or (ask is not None and ask<=0):
   raise ValueError("invalid_quote")
  stamp=dt.datetime.now(dt.timezone.utc)
  provider_ms=num(ticker.get("closeTime"))
  provider_utc=None
  if provider_ms is not None:
   try:
    provider=dt.datetime.fromtimestamp(provider_ms/1000,dt.timezone.utc)
    provider_utc=provider.isoformat()
    if not -5<=(stamp-provider).total_seconds()<=600:raise ValueError("stale_provider_timestamp")
   except (OverflowError,OSError) as exc:raise ValueError("invalid_provider_timestamp") from exc
  return dict(status="fresh",source="MEXC public 24h ticker",retrieved_at_utc=stamp.isoformat(),
   symbol=symbol,transport="rest",price_kind="ticker",stats_at_utc=provider_utc,
   provider_at_utc=provider_utc,price=price,bid=bid,ask=ask,
   change_24h_pct=(num(ticker.get("priceChangePercent"))*100 if num(ticker.get("priceChangePercent")) is not None else None),
   volume_24h_usdt=num(ticker.get("quoteVolume")),base_volume_24h=num(ticker.get("volume")),
   high_24h=num(ticker.get("highPrice")),low_24h=num(ticker.get("lowPrice")))
 except (OSError,HTTPError,URLError,ValueError,TypeError,json.JSONDecodeError) as exc:
  return dict(status="unavailable",source="MEXC public 24h ticker",error=type(exc).__name__)

@lru_cache(maxsize=1)
def market_source_health(minute):
 # Public health metadata verifies egress from the deployed runtime. Prices
 # and candles are served only by the authenticated market update route.
 result=stamp_market_update("15m")
 archive=read_embedded() or {}
 provenance=(archive.get("market") or {}).get("provenance") or {}
 matching=provenance.get("id")==stamp_pool.MARKET["id"]
 forecasts=archive.get("forecasts") or {}
 return {
  "source":stamp_pool.SOURCE,"market":stamp_pool.MARKET,"symbol":result["symbol"],"checked_utc":result["observed_at_utc"],
  "quote_status":result["quote"]["status"],"forming_candle":result["forming"] is not None,
  "closed_candles":bool(result["closed"]),
  "archive": {
   "observed_utc":archive.get("observed_utc") if matching else None,
   "workflow_run":(archive.get("health") or {}).get("run") if matching else None,
   "closed_hourly_candles":len((archive.get("candles") or {}).get("1h",[])) if matching else 0,
   "forecast_horizons":[h for h,r in forecasts.items() if isinstance(r,dict) and
                        (r.get("forecast") or {}).get("market_id")==stamp_pool.MARKET["id"]],
   "measured_outcomes":((archive.get("forecast_review") or {}).get("summary") or {}).get("evaluated",0) if matching else 0,
  },
 }

def build(*, include_quote=True):
 token=os.getenv("GITHUB_READ_TOKEN","").strip()
 items={};errors={}
 # GitHub API fetches must run concurrently: serial network requests exceed
 # serverless time limits and can make the authenticated dashboard unusable.
 with ThreadPoolExecutor(max_workers=8) as pool:
  quote_task=pool.submit(fetch_mexc_quote) if include_quote else None
  tasks={pool.submit(load,path,token):path for path in PATHS}
  for task in as_completed(tasks):
   path=tasks[task]
   try:items[path],err=task.result()
   except Exception as exc:
    items[path]=[] if path.endswith(".jsonl") or path.startswith("candles/") else {}
    err=type(exc).__name__
   if err:errors[path]=err
  try:live_quote=quote_task.result() if quote_task else {}
  except Exception as exc:live_quote={"status":"unavailable","error":type(exc).__name__}
 latest=items["latest.json"];raw=latest.get("raw") or {};a=latest.get("analysis") or {}
 market=raw.get("market") or {}; feed=raw.get("pumpswap" if market else "mexc") or {}
 ticker=(feed.get("ticker") or {}).get("data") or {}
 if market and include_quote:live_quote=stamp_pool.live_quote()
 observed=raw.get("collected_at_utc");seconds=age(observed)
 journal=items["forecast_journal.jsonl"]
 forecast_ids={e.get("id") for e in journal if e.get("event")=="forecast" and e.get("market_id")==market.get("id")}
 active_journal=[e for e in journal if e.get("id") in forecast_ids or e.get("forecast_id") in forecast_ids] if market else journal
 health=items["workflow_health.json"];learning=items["learning_controller.json"];score=items["forecast_scorecard.json"];activity=refresh_forecast_activity(items["forecast_activity.json"])
 frames={}
 for tf in ("15m","1h","4h","1d"):
  frames[tf]=[]
  for c in (items["candles/"+tf+".json"] if isinstance(items["candles/"+tf+".json"],list) else [])[-5000:]:
   if not isinstance(c,dict) or c.get("market_id")!=market.get("id"):continue
   t=num(c.get("t"));vals=[num(c.get(k)) for k in ("o","h","l","c","v")]
   if t is not None and all(v is not None and v>0 for v in vals[:4]) and vals[1]>=max(vals[0],vals[3]) and vals[2]<=min(vals[0],vals[3]):
    frames[tf].append(dict(t=int(t),o=vals[0],h=vals[1],l=vals[2],c=vals[3],v=vals[4]))
 pools=[]
 for d in (raw.get("dex") or {}).get("data") or []:
  if not isinstance(d,dict):continue
  pools.append(dict(dex=d.get("dexId"),quote=(d.get("quoteToken") or {}).get("symbol"),liquidity=num((d.get("liquidity") or {}).get("usd")),volume=num((d.get("volume") or {}).get("h24"))))
 pools.sort(key=lambda p:p["liquidity"] or 0,reverse=True)
 # Surface upstream availability explicitly; a successful workflow is not proof
 # that every independent source returned usable data.
 sources={"mexc_ticker":(raw.get("mexc") or {}).get("ticker"),
          "mexc_orderbook":(raw.get("mexc") or {}).get("book"),
          "mexc_trades":(raw.get("mexc") or {}).get("trades"),
          "mexc_1h_candles":(raw.get("mexc") or {}).get("klines_1h"),
          "dexscreener":raw.get("dex"),"project_github":raw.get("project"),
          "macro_coingecko":raw.get("macro")}
 if market:sources.update({"pumpswap_"+name:feed.get(name) for name in ("ticker","trades","klines_15m","klines_1h","klines_4h","klines_1d")})
 source_health={}
 for name,entry in sources.items():
  valid=isinstance(entry,dict)
  item=entry if valid else {}
  payload=item.get("data")
  source_health[name]={"status":"ok" if bool(payload) and not item.get("error") else "unavailable",
                       "observed_utc":item.get("retrieved_at_utc"),"error":item.get("error")}
 payload=dict(fetched_utc=dt.datetime.now(dt.timezone.utc).isoformat(),source="private_github_api" if token else "deployment_snapshot",
  observed_utc=observed,age_seconds=seconds,market_status="FRESH" if seconds is not None and seconds<=900 else "STALE",
  live_quote=live_quote,source_health=source_health,operations=archive_view(items["operations.json"],raw,health),
  market=dict(price=num(ticker.get("lastPrice")),change=num(ticker.get("priceChangePercent")),bid=num(ticker.get("bidPrice")),ask=num(ticker.get("askPrice")),volume=num(ticker.get("quoteVolume")),base_volume_24h=num(ticker.get("volume")),high_24h=num(ticker.get("highPrice")),low_24h=num(ticker.get("lowPrice")),book=a.get("order_book_features") or {},trades=a.get("recent_executed_trades") or {},book_at_utc=((raw.get("mexc") or {}).get("book") or {}).get("retrieved_at_utc"),trades_at_utc=(feed.get("trades") or {}).get("retrieved_at_utc"),flags=a.get("flags") or []),
  technical=a.get("advanced_indicators") or {},forecasts={tf:a.get("forecast_"+tf) for tf in ("1h","4h","24h","7d")},forecast_history=recent_forecasts(active_journal),forecast_review=forecast_review_report(active_journal),forecast_activity=activity,candles=frames,dex=pools[:10],learning=learning,scorecard=score,
  health=dict(passed=health.get("pipeline_passed"),production_smoke_passed=health.get("production_smoke_passed"),
              at=health.get("timestamp_utc"),event=health.get("event_name"),run=health.get("run_id"),steps=health.get("steps") or {},trace=health.get("trace") or []),
  errors=errors,note="Research only. Experimental model outputs are not executable trading signals.")
 try:
  from src.market_overview import summarize
 except ImportError:
  from market_overview import summarize
 payload["asset"]={"name":"STAMP","symbol":"STAMP","quote_asset":"USDT","venue":"MEXC","contract":raw.get("contract") or "EKtmPPLaCbEEKiwoHHtV7TsRsmPXs5CMGtQtZFSiinsc"}
 if market:
  payload["asset"].update(venue=market["venue"],quote_asset=market["price_currency"],pool_quote=market["pool_quote"])
  payload["market"].update(provenance=market)
 payload["liquidity"]=summarize((raw.get("dex") or {}).get("data"),(raw.get("dex") or {}).get("retrieved_at_utc"))
 if market:
  payload["liquidity"]={"status":"measured" if ticker.get("liquidity_usd") is not None else "unavailable",
                        "liquidity_usd":ticker.get("liquidity_usd"),"market_type":"AMM","pool":market["pool"],
                        "source":(feed.get("ticker") or {}).get("source"),"observed_utc":(feed.get("ticker") or {}).get("retrieved_at_utc")}
 payload["model_decisions"]=a.get("model_decisions") or {h:r.get("model_decision") for h,r in (learning.get("horizons") or {}).items() if r.get("model_decision")}
 # Lab artifacts are recorded evidence; missing artifacts are explicitly unavailable.
 lab=items.get("autonomous_lab.json") or {}
 variants=items.get("lab_experiments.json") or {}
 evaluations=items.get("lab_evaluations.json") or {}
 decisions=items.get("lab_decisions.json") or {}
 payload["laboratory"]={
  "status":(lab.get("flow") or {}).get("state") or "unavailable",
  "audited_at_utc":lab.get("generated_at_utc"),
  "generated_at_utc":decisions.get("created_at_utc"),
  "proposals":len(variants.get("experiments") or []),
  "evaluated":evaluations.get("evaluated"),
  "decision_count":len(decisions.get("decisions") or []),
  "decisions":(decisions.get("decisions") or [])[:24],
  "source":"model_diagnosis research artifacts",
  "warning":"Sandbox research only; no model is approved by lab metrics alone",
  "errors":{k:errors[k] for k in ("autonomous_lab.json","lab_experiments.json","lab_evaluations.json","lab_decisions.json") if k in errors}
 }

 payload.update(market_context=a.get("market_context") or {},onchain=a.get("onchain") or {},news=a.get("news") or {},model_observed_utc=learning.get("at_utc"))
 try:
  from src.evidence_brief import compose
 except ImportError:
  from evidence_brief import compose
 payload["market_brief"]=compose(payload)
 return browser_projection(payload)
def browser_projection(value):
 """Keep training traces on the server/archive, not in every market refresh."""
 if isinstance(value,dict):return {k:browser_projection(v) for k,v in value.items() if k not in ("validation_trace","folds")}
 if isinstance(value,list):return [browser_projection(v) for v in value]
 return value

def forecast_review_report(events):
 try:
  from src.forecast_review import review
 except ImportError:
  from forecast_review import review
 return review(events)

def recent_forecasts(events,limit=12):
 """Join immutable forecast and outcome events without inventing evaluations."""
 if not isinstance(events,list):return []
 outcomes={}
 for e in events:
  if isinstance(e,dict) and e.get("event")=="outcome" and e.get("forecast_id"):
   outcomes[e["forecast_id"]]=e
 forecasts=[e for e in events if isinstance(e,dict) and e.get("event")=="forecast" and e.get("id")]
 now=dt.datetime.now(dt.timezone.utc)
 result=[]
 for e in forecasts[-limit:][::-1]:
  outcome=outcomes.get(e["id"],{})
  status=outcome.get("status")
  if not status:
   try:status="overdue_unverified" if dt.datetime.fromisoformat(e["due_at_utc"].replace("Z","+00:00"))<now else "pending"
   except (ValueError,KeyError,TypeError):status="pending"
  result.append({"created_utc":e.get("created_at_utc"),"due_utc":e.get("due_at_utc"),
   "model":e.get("model_version"),"class":e.get("forecast_class"),"horizon":e.get("horizon"),
   "reference_price":num(e.get("reference_price")),"predicted_log_return":num(e.get("predicted_log_return")),
   "direction":e.get("predicted_direction"),"status":status,
   "actual_price":num(outcome.get("actual_price")) if status in ("evaluated","evaluated_historical") else None,
   "actual_log_return":num(outcome.get("actual_log_return")) if status in ("evaluated","evaluated_historical") else None,
   "direction_correct":outcome.get("direction_correct") if status in ("evaluated","evaluated_historical") else None,
   "price_source":outcome.get("price_source"),"measurement_time_utc":outcome.get("measurement_time_utc"),
   "measurement_offset_seconds":outcome.get("measurement_offset_seconds"),
   "evaluated_utc":outcome.get("evaluated_at_utc")})
 return result

def read_embedded():
 """Import the GitHub Actions-built, private deployment snapshot as a Python module.
 This works even when Vercel's Python function excludes non-imported data files.
 """
 try:
  try:
   from src.deployment_snapshot import COMPRESSED_JSON
  except ImportError:
   # When started as `python src/private_dashboard.py`, the repo root is not on sys.path.
   from deployment_snapshot import COMPRESSED_JSON
  if not COMPRESSED_JSON:return None
  obj=json.loads(zlib.decompress(base64.b64decode(COMPRESSED_JSON)).decode("utf-8"))
  if not isinstance(obj,dict) or not isinstance(obj.get("market"),dict):return None
  return obj
 except (ImportError,ValueError,TypeError,zlib.error,UnicodeError):
  return None

def public_market_refresh(payload):
 try:
  try:
   from src.public_refresh import refresh
  except ImportError:
   from public_refresh import refresh
  return refresh(payload)
 except Exception as exc:
  payload["public_refresh_error"]=type(exc).__name__
  return payload

def refresh_forecast_activity(activity):
 try:
  from src.forecast_health import refresh_report
 except ImportError:
  from forecast_health import refresh_report
 return refresh_report(activity)

def with_assurance(payload):
 if not isinstance(payload,dict):return payload
 try:
  from src.output_assurance import assess
 except ImportError:
  from output_assurance import assess
 result=dict(payload);result["forecast_activity"]=refresh_forecast_activity(result.get("forecast_activity"));result["output_assurance"]=assess(result);return result

def cached():
 with LOCK:
  now=time.monotonic()
  if CACHE["payload"] is not None and now-CACHE["time"]<10:return CACHE["payload"]
  if not os.getenv("GITHUB_READ_TOKEN","").strip():
   result=read_embedded()
   if result is not None:
    # Only the exchange quote is fetched live. Research remains an archived snapshot.
    result["live_quote"]=stamp_pool.live_quote() if result.get("market",{}).get("provenance") else fetch_mexc_quote()
    result["source"]="deployment_snapshot"
    result["fetched_utc"]=dt.datetime.now(dt.timezone.utc).isoformat()
    result["age_seconds"]=age(result.get("observed_utc"))
    result["market_status"]="FRESH" if result["age_seconds"] is not None and result["age_seconds"]<=900 else "STALE"
    result=public_market_refresh(result)
    CACHE.update(time=now,payload=result)
    return result
  result=build()
  # A broken GitHub token/network must not replace a usable archived snapshot with blanks.
  if not isinstance(result.get("market"),dict) or result["market"].get("price") is None:
   archive=read_embedded()
   if archive is not None:
    archive=dict(archive)
    archive["live_quote"]=result.get("live_quote") or {"status":"unavailable"}
    archive["source"]="deployment_snapshot_github_fallback"
    archive["github_errors"]=result.get("errors") or {}
    archive["fetched_utc"]=dt.datetime.now(dt.timezone.utc).isoformat()
    archive["age_seconds"]=age(archive.get("observed_utc"))
    archive["market_status"]="FRESH" if archive["age_seconds"] is not None and archive["age_seconds"]<=900 else "STALE"
    result=archive
  result=public_market_refresh(result)
  CACHE.update(time=now,payload=result);return result
def github_connection_state(current,configured):
 """Report observed private GitHub API access, never just token presence."""
 if not configured:return "not_configured"
 if not isinstance(current,dict):return "not_checked"
 origin=current.get("source")
 if origin=="private_github_api":
  errors=current.get("errors") or {}
  if "latest.json" in errors:return "failed"
  return "degraded" if errors else "connected"
 if origin=="deployment_snapshot_github_fallback":return "failed_fallback"
 return "not_checked"

def cached_research_only():
 """Fast, network-independent recovery endpoint for the private UI.

 The public exchange ticker must not block access to the archived research.
 """
 with LOCK:
  current=CACHE.get("payload")
  if isinstance(current,dict) and isinstance(current.get("market"),dict):
   result=dict(current)
  else:
   result=read_embedded()
  if not isinstance(result,dict) or not isinstance(result.get("market"),dict):
   return None
  result=dict(result)
  result["live_quote"]={"status":"unavailable","source":"recovery_mode","error":"Live_quote_not_checked"}
  result["source"]="deployment_snapshot_recovery"
  result["fetched_utc"]=dt.datetime.now(dt.timezone.utc).isoformat()
  result["age_seconds"]=age(result.get("observed_utc"))
  result["market_status"]="FRESH" if result["age_seconds"] is not None and result["age_seconds"]<=900 else "STALE"
  return result

def authorized(header):
 user=os.getenv("DASHBOARD_USER","");password=os.getenv("DASHBOARD_PASSWORD","")
 if not user or not password or not header or not header.startswith("Basic "):return False
 try:u,p=base64.b64decode(header[6:],validate=True).decode("utf-8").split(":",1)
 except (ValueError,UnicodeError):return False
 return hmac.compare_digest(u.encode(),user.encode()) and hmac.compare_digest(p.encode(),password.encode())

SESSION_TTL=43200

def session_key():
 user=os.getenv("DASHBOARD_USER","")
 password=os.getenv("DASHBOARD_PASSWORD","")
 return hashlib.sha256(("STAMP:session:v1:"+user+"\0"+password).encode()).digest()
def make_session():
 expiry=int(time.time())+SESSION_TTL
 nonce=secrets.token_urlsafe(12)
 body=str(expiry)+"."+nonce
 sig=hmac.new(session_key(),body.encode(),hashlib.sha256).hexdigest()
 return body+"."+sig
def session_valid(cookie_header):
 if not cookie_header:return False
 try:
  cookies=dict(part.strip().split("=",1) for part in cookie_header.split(";") if "=" in part)
  expiry,nonce,sig=cookies.get("stamp_session","").split(".",2)
  now=int(time.time())
  if len(expiry)>12 or not expiry.isascii() or not expiry.isdecimal() or not now<int(expiry)<=now+SESSION_TTL:return False
  body=expiry+"."+nonce
  expected=hmac.new(session_key(),body.encode(),hashlib.sha256).hexdigest()
  return bool(os.getenv("DASHBOARD_USER") and os.getenv("DASHBOARD_PASSWORD")) and hmac.compare_digest(sig,expected)
 except (ValueError,TypeError):return False
def observatory_archive(snapshot):
 health=snapshot.get("health") or {};activity=snapshot.get("forecast_activity") or {}
 review=snapshot.get("forecast_review") or {}
 decisions=snapshot.get("model_decisions") or {}
 market=(snapshot.get("market") or {}).get("provenance") or {}
 lab=snapshot.get("laboratory") or {}
 stages=[]
 for run in (health.get("trace") or [])[-24:]:
  if not isinstance(run,dict):continue
  stage={k:run.get(k) for k in ("stage","status","started_utc","finished_utc")}
  stage["handoffs"]=[{k:edge.get(k) for k in ("from","to","observed_utc","artifact")}
                     for edge in (run.get("handoffs") or [])[:20] if isinstance(edge,dict)]
  stages.append(stage)
 forecasts={}
 for horizon,report in (snapshot.get("forecasts") or {}).items():
  if horizon not in ("1h","4h","24h","7d") or not isinstance(report,dict):continue
  forecast=report.get("forecast")
  if isinstance(forecast,dict):
   forecasts[horizon]={k:forecast.get(k) for k in ("created_at_utc","due_at_utc","predicted_price","forecast_class")}
   forecasts[horizon]["currency"]=forecast.get("price_currency") or market.get("price_currency") or "USDT"
 measured=[{k:row.get(k) for k in ("horizon","actual_price","predicted_price","measurement_time_utc","status")}
           for row in (review.get("rows") or []) if isinstance(row,dict) and
           row.get("status") in ("evaluated","evaluated_historical") and row.get("actual_price") is not None][:3]
 comparison=[{k:row.get(k) for k in ("horizon","reference_price","predicted_price","actual_price",
                                      "created_utc","due_utc","measurement_time_utc","status")}
             for row in (review.get("rows") or [])[:24] if isinstance(row,dict)]
 return {"symbol":STAMP,"venue":market.get("venue") or "MEXC","observed_utc":snapshot.get("observed_utc"),
         "price":num((snapshot.get("market") or {}).get("price")),
         "hourly_candles":[{key:bar.get(key) for key in ("t","o","h","l","c")} for bar in
                          ((snapshot.get("candles") or {}).get("1h") or [])[-120:] if isinstance(bar,dict)],
         "run":health.get("run"),"recorded_at_utc":health.get("at"),"passed":health.get("passed"),
         "comparison":comparison,"laboratory":{k:lab.get(k) for k in ("status","proposals","evaluated","audited_at_utc","decisions")},
         "stages":stages,"forecasts":forecasts,"issued":activity.get("forecast_total"),
         "measured":(review.get("summary") or {}).get("evaluated"),"recent_measurements":measured,
         "currency":market.get("price_currency") or "USDT",
         "approved":sum(r.get("status")=="approved" for r in decisions.values() if isinstance(r,dict)) if decisions else None}


def worker_research(pair, engine):
 endpoint="/research/"+("engine" if engine else "loop")+"?symbol="+quote(pair)
 request=worker_request(endpoint,"STAMP-dashboard-loop-proxy")
 with urlopen(request,timeout=8) as response:
  raw=response.read(150000)
  if len(raw)>=150000:raise ValueError("oversized_research_response")
 result=json.loads(raw)
 source="worker_recorded_computation" if engine else "worker_persistent_research_state"
 if not isinstance(result,dict) or result.get("symbol")!=pair or result.get("source")!=source:
  raise ValueError("invalid_worker_response")
 return result


def pool_forecast_results(snapshot, archive):
 """Use issued journal records even when the latest training run was interrupted."""
 forecasts={}
 currency=archive["currency"]
 rows=(snapshot.get("forecast_review") or {}).get("rows") or []
 for row in rows:
  horizon=row.get("horizon")
  price=num(row.get("predicted_price"))
  if horizon not in ("1h","4h","24h","7d") or horizon in forecasts or price is None or price<=0:
   continue
  forecasts[horizon]={"id":row.get("id"),"model_version":row.get("model"),
                     "created_at_utc":row.get("created_utc"),"due_at_utc":row.get("due_utc"),
                     "predicted_price":price,"forecast_class":row.get("forecast_class"),"currency":currency}
 keys=("observed_utc","price","hourly_candles","comparison","recent_measurements","issued","measured","approved","currency")
 return {**{key:archive[key] for key in keys},"forecasts":forecasts,
         "source":"stamp_pool_journal","recorded_at_utc":archive["observed_utc"]}


def worker_forecast_results(engine):
 coverage=engine.get("coverage") or {}
 comparison=[]
 for record in reversed(engine.get("recent_outcomes") or []):
  outcome=record.get("outcome") or {}
  comparison.append({
   "id":record.get("id"),"horizon":record.get("frame"),"created_utc":record.get("reference_at_utc"),
   "due_utc":record.get("due_at_utc"),"reference_price":record.get("reference_price"),
   "predicted_price":record.get("predicted_price"),"actual_price":outcome.get("actual_price"),
   "measurement_time_utc":outcome.get("measured_at_utc"),"status":"evaluated","currency":"USDT",
  })
 forecasts={frame:{**record,"currency":"USDT"} for frame,record in (engine.get("latest") or {}).items()}
 # Invalid records are excluded by the worker audit before an outcome is displayed.
 return {"source":"worker_recorded_computation","recorded_at_utc":engine.get("archive_updated_at_utc"),
         "forecasts":forecasts,"comparison":comparison,"recent_measurements":comparison[:3],
         "issued":coverage.get("pair_records"),"measured":coverage.get("settled"),"currency":"USDT"}


def research_workspace(pair, snapshot=None):
 """Use the authoritative research journal for the selected instrument."""
 if snapshot is None:snapshot=cached_research_only()
 archive=observatory_archive(snapshot) if snapshot else {}
 operations={key:archive.get(key) for key in ("run","recorded_at_utc","passed","stages","laboratory")}
 activity=refresh_forecast_activity((snapshot or {}).get("forecast_activity"))
 operations["forecast_activity"]={key:activity.get(key) for key in ("status","checked_at_utc","evaluated_at_utc","reasons")}
 engine=None
 research_status="archived" if pair==STAMP else "available"
 if pair==STAMP:
  instrument={**stamp_pool.MARKET,"symbol":pair}
  provenance=((snapshot or {}).get("market") or {}).get("provenance") or {}
  matching=provenance.get("id")==instrument["id"] and provenance.get("price_currency")==instrument["price_currency"]
  research=pool_forecast_results(snapshot,archive) if matching else None
  if not matching:research_status="archive_unavailable"
 else:
  instrument={"id":"mexc:"+pair,"symbol":pair,"venue":"MEXC","price_currency":"USDT"}
  try:
   engine=worker_research(pair,True)
  except (OSError,ValueError):
   research_status="worker_unavailable"
  research=worker_forecast_results(engine) if engine else None
  if engine and not research["forecasts"]:research_status="no_forecasts"
 return {"symbol":pair,"instrument":instrument,"engine":engine,"research":research,"research_status":research_status,"project":operations}


def workspace_archive(snapshot, frame="1h"):
 pair=STAMP
 report=research_workspace(pair,snapshot)
 report["market"]={"status":"archived","venue":stamp_pool.MARKET["venue"],"currency":"USD","candles":[]}
 if report["research"]:
  market=snapshot["market"]
  report["market"].update(price=market.get("price"),observed_utc=snapshot.get("observed_utc"),
                          change_pct=num(market.get("change"))*100 if num(market.get("change")) is not None else None,
                          candles=((snapshot.get("candles") or {}).get(frame) or [])[-240:])
 report["evidence"]={key:snapshot.get(key) for key in
                    ("source_health","market_brief","market_context","onchain","news","technical","operations","liquidity","dex")}
 learning=snapshot.get("learning") or {}
 manifest=learning.get("input_manifest")
 if isinstance(manifest,dict):
  report["evidence"]["model_inputs"]={
   "reference_utc":manifest.get("reference_utc"),"engine":learning.get("engine"),
   "horizon":learning.get("horizon"),"status":learning.get("status"),
   "inference_status":learning.get("inference_status"),"selected_groups":learning.get("selected_feature_groups"),
   "groups":manifest.get("groups") or {},
  }
 report["validation"]={"decisions":snapshot.get("model_decisions"),"assurance":with_assurance(snapshot).get("output_assurance")}
 return report


def stamp_target_report(target,hours):
 try:
  from src.model_inputs import Inputs
  from src.target_research import study
 except ImportError:
  from model_inputs import Inputs
  from target_research import study
 snapshot=cached_research_only() or {}
 archive=workspace_archive(snapshot)
 bars={bar["t"]:bar for bar in archive["market"]["candles"]}
 # The bundled archive keeps substantially more history than the chart.
 if archive["research"] is not None:
  bars.update({bar["t"]:bar for bar in (snapshot.get("candles") or {}).get("1h",[])})
 live=stamp_market_update("1h")
 if live.get("market",{}).get("id")==stamp_pool.MARKET["id"]:
  bars.update({bar["t"]:bar for bar in live.get("closed",[])})
 return study(list(bars.values()),target,hours,Inputs(ROOT,stamp_pool.MARKET["id"]),int(time.time()*1000))


def full_workspace(pair,frame,venue=None):
 try:from src import market_gateway
 except ImportError:import market_gateway
 with ThreadPoolExecutor(max_workers=2) as pool:
  lookup=pool.submit(stamp_market_update,frame) if pair==STAMP else pool.submit(market_gateway.snapshot,pair,venue)
  snapshot=cached_research_only() or {}
  if pair==STAMP:
   report=workspace_archive(snapshot,frame)
  else:
   report=research_workspace(pair,snapshot)
   report["validation"]=(report.get("engine") or {}).get("validation")
   report["evidence"]=(report.get("engine") or {}).get("input_contract")
   report["market"]={"status":"unavailable","currency":"USDT","candles":[]}
  try:
   live=lookup.result()
  except (OSError,ValueError,TypeError,KeyError):
   live={}
 if pair==STAMP and live.get("market",{}).get("id")==stamp_pool.MARKET["id"]:
  market=report["market"]
  recent={bar["t"]:bar for bar in market["candles"]}
  recent.update({bar["t"]:bar for bar in live.get("closed",[])})
  market["candles"]=[recent[key] for key in sorted(recent)][-240:]
  if live.get("closed"):
   market["candle_source"]=live.get("candle_source")
  elif market["candles"]:
   market["candle_source"]="archive"
  try:from src.multi_asset import forecasts
  except ImportError:from multi_asset import forecasts
  market["research_forecasts"]=forecasts({frame:market["candles"]})
  quote=live.get("quote") or {}
  if num(quote.get("price")):
   market.update(status="snapshot",price=quote["price"],observed_utc=quote.get("retrieved_at_utc"),
                 change_pct=quote.get("change_24h_pct"),volume=quote.get("volume_24h_usd"),liquidity=quote.get("liquidity_usd"))
 elif pair!=STAMP and live.get("symbol")==pair:
  ticker=live.get("ticker") or {}
  change=num(ticker.get("priceChangePercent"))
  if change is not None and live.get("venue")=="MEXC":change*=100
  report["market"].update(status="snapshot",venue=live.get("venue"),price=num(ticker.get("lastPrice")),
                          observed_utc=live.get("retrieved_at_utc"),change_pct=change,
                          volume=num(ticker.get("quoteVolume")),research_forecasts=live.get("research_forecasts"),candles=((live.get("candles") or {}).get(frame) or [])[-240:])
 return report


def integration_links():
 links=[]
 for variable,label in (("STAMP_AGENTGUI_URL","طرفية agentgui"),("STAMP_NOCODB_URL","بيانات NocoDB")):
  address=os.getenv(variable,"").strip()
  try:
   url=urlsplit(address)
   if url.scheme!="https" or not url.hostname or url.username is not None or url.password is not None:
    continue
  except ValueError:
   continue
  links.append(f'<a href="{escape(address,quote=True)}" target="_blank" rel="noopener noreferrer">{label}</a>')
 if not links:
  return b""
 return ('<div class="integration-links" aria-label="خدمات المشروع">'+''.join(links)+'</div>').encode()


def login_html(error=False, trades=False, preview=False):
 message='<p class="warning" role="alert">تحقّق من اسم المستخدم وكلمة المرور.</p>' if error else ''
 return ('<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
 '<meta name="robots" content="noindex,nofollow"><title>STAMP | تسجيل الدخول</title>'
 '<link rel="stylesheet" href="/assets/workspace.css"></head><body class="login-page">'
 '<main class="login-shell"><section class="login-intro" aria-labelledby="login-title"><div class="brand"><span class="brand-mark" aria-hidden="true">S</span><span>STAMP</span></div>'
 '<h1 id="login-title">مرصد السوق</h1><p>تابع حركة بيانات السوق وتوقعات STAMP ونتائجها عبر الزمن.</p></section>'
 '<section class="panel login-card" aria-labelledby="login-form-title"><h2 id="login-form-title">الدخول إلى لوحة السوق</h2>'+message+
 '<form method="post" action="'+('/login?view=preview' if preview else '/login?view=trades' if trades else '/login')+'"><p><label for="user">اسم المستخدم</label><input id="user" name="user" autocomplete="username" required></p>'
 '<p><label for="password">كلمة المرور</label><input id="password" type="password" name="password" autocomplete="current-password" required></p>'
 '<button type="submit">تسجيل الدخول</button></form></section></main></body></html>').encode("utf-8")

try:
 from src.coding_agent_gateway import PREFIX as AGENT_PREFIX, forward as forward_agent
except ImportError:
 from coding_agent_gateway import PREFIX as AGENT_PREFIX, forward as forward_agent

class Handler(BaseHTTPRequestHandler):
 server_version="STAMPPrivate"
 def send(self,status,body,kind="text/plain; charset=utf-8",extra=None):
  self.send_response(status)
  headers={"Content-Type":kind,"Content-Length":str(len(body)),"Cache-Control":"no-store, max-age=0","X-Content-Type-Options":"nosniff","X-Frame-Options":"SAMEORIGIN","Referrer-Policy":"no-referrer","Cross-Origin-Resource-Policy":"same-origin","Content-Security-Policy":"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' wss://wbs-api.mexc.com; frame-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'self'","Strict-Transport-Security":"max-age=31536000; includeSubDomains"}
  headers.update(extra or {})
  for k,v in headers.items():self.send_header(k,v)
  self.end_headers();self.wfile.write(body)
 def do_GET(self):
  path=urlsplit(self.path).path
  public_assets={"/assets/workspace.css":("workspace.css","text/css; charset=utf-8"),"/assets/chart.js":("vendor/lightweight-charts-5.0.9.js","text/javascript; charset=utf-8"),"/assets/chart-license.txt":("vendor/LICENSE-lightweight-charts.txt","text/plain; charset=utf-8")}
  if path in public_assets:
   name,kind=public_assets[path]
   try:return self.send(200,(ROOT/"dashboard"/name).read_bytes(),kind)
   except OSError:return self.send(503,b"Chart asset unavailable")
  if path=="/healthz":
   # A 200 response must mean the deployment can actually serve its UI and archived data.
   try:
    try:from src.world_sessions import session_status
    except ImportError:from world_sessions import session_status
    healthy=all((ROOT/"dashboard"/name).is_file() for name in
                ("workspace.html","workspace.js","workspace.css","vendor/lightweight-charts-5.0.9.js")) and read_embedded() is not None and all(item["status"]!="unknown" for item in session_status(dt.datetime.now(dt.timezone.utc)))
   except Exception:healthy=False
   if healthy and parse_qs(urlsplit(self.path).query).get("market")==["1"]:
    try:
     body=json.dumps(market_source_health(int(time.monotonic()//60)),allow_nan=False).encode()
     return self.send(200,body,"application/json; charset=utf-8")
    except Exception:return self.send(503,b'{"error":"market_health_unavailable"}',"application/json; charset=utf-8")
   revision=os.getenv("VERCEL_GIT_COMMIT_SHA","") or os.getenv("RENDER_GIT_COMMIT","")
   revision_header={"X-Stamp-Revision":revision} if len(revision)==40 and all(c in "0123456789abcdef" for c in revision) else {}
   return self.send(200 if healthy else 503,b"ok" if healthy else b"deployment_assets_or_research_missing",extra=revision_header)
  if not (authorized(self.headers.get("Authorization")) or session_valid(self.headers.get("Cookie"))):
   if path in ("/","/index.html","/nexus","/nexus-preview","/nexus-classic","/market-flow","/legacy","/login"):return self.send(200,login_html(trades=parse_qs(urlsplit(self.path).query).get("view")==["trades"],preview=path=="/nexus-preview" or parse_qs(urlsplit(self.path).query).get("view")==["preview"]),"text/html; charset=utf-8")
   if path.startswith("/api/"):
    # Browser fetches must not trigger a confusing HTTP Basic modal when a cookie expires.
    return self.send(401,b'{"error":"login_required"}',"application/json; charset=utf-8")
   return self.send(401,b"Authentication required",extra={"WWW-Authenticate":'Basic realm="STAMP Private Dashboard", charset="UTF-8"'})
  if path.startswith(AGENT_PREFIX+"/"):return forward_agent(self,path)
  if path=="/api/wallet/observe":
   address=parse_qs(urlsplit(self.path).query).get("address",[""])[0]
   try:return self.send(200,json.dumps(observe_wallet(address),allow_nan=False).encode(),"application/json; charset=utf-8")
   except ValueError as exc:
    code=400 if str(exc)=="invalid_public_address" else 503
    return self.send(code,json.dumps({"error":str(exc)}).encode(),"application/json; charset=utf-8")
   except (OSError,HTTPError,URLError,KeyError,TypeError):
    return self.send(503,b'{"error":"wallet_observation_unavailable"}',"application/json; charset=utf-8")
  if path=="/api/pipeline/live":
   try:
    try:from src.pipeline_live import current
    except ImportError:from pipeline_live import current
    return self.send(200,json.dumps(current(),allow_nan=False).encode(),"application/json; charset=utf-8")
   except Exception as exc:
    return self.send(503,json.dumps({"status":"unavailable","reason":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path=="/api/pipeline/events":
   try:
    try:from src.pipeline_live import worker_events
    except ImportError:from pipeline_live import worker_events
    after=parse_qs(urlsplit(self.path).query).get("after",["0"])[0]
    return self.send(200,json.dumps(worker_events(after),allow_nan=False).encode(),"application/json; charset=utf-8")
   except (ValueError,TypeError):return self.send(400,b'{"error":"invalid_cursor_or_telemetry"}',"application/json; charset=utf-8")
   except Exception as exc:
    return self.send(503,json.dumps({"error":"telemetry_unavailable","reason":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path in ("/api/market-map", "/api/market-map/windows"):
   try:
    if path.endswith("/windows"):
     query=parse_qs(urlsplit(self.path).query)
     result=market_map.windows(query.get("period", [""])[0], query.get("pairs", [""])[0].split(","))
    else:
     result=market_map.catalog()
    return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
   except ValueError:
    return self.send(400,b'{"error":"invalid_market_map_request"}',"application/json; charset=utf-8")
   except OSError:
    return self.send(503,b'{"error":"market_map_unavailable"}',"application/json; charset=utf-8")
  if path=="/api/market-flow/depth":
   try: pair=event_symbol(parse_qs(urlsplit(self.path).query).get("symbol",[""])[0])
   except ValueError: return self.send(400,b'{"error":"invalid_pair"}',"application/json; charset=utf-8")
   result=exchange_depth_snapshot(pair)
   if pair==STAMP:
    current=CACHE.get("payload") or read_embedded() or {}
    events=(current.get("operations") or {}).get("events") or {}
    result["chain"]={"coverage":events.get("liquidity"),
      "records":[row for row in events.get("records",[]) if row.get("kind") in ("liquidity_add","liquidity_remove")][:12]}
   body=json.dumps(result,allow_nan=False).encode("utf-8")
   return self.send(200,body,"application/json; charset=utf-8")
  if path=="/api/market-flow":
   try:
    pair=parse_qs(urlsplit(self.path).query,keep_blank_values=True).get("symbol")
    if pair is not None:
     try: result=pair_market_flow(pair[0])
     except ValueError: return self.send(400,b'{"error":"invalid_pair"}',"application/json; charset=utf-8")
    else: result=market_flow_snapshot()
    body=json.dumps(result,ensure_ascii=False,allow_nan=False).encode("utf-8")
    return self.send(200,body,"application/json; charset=utf-8")
   except Exception as exc:
    return self.send(503,json.dumps({"error":"market_data_unavailable","detail":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path=="/api/world-rankings":
   try:
    from src.session_rankings import snapshot as ranking_snapshot
   except ImportError:
    from session_rankings import snapshot as ranking_snapshot
   try:
    query=parse_qs(urlsplit(self.path).query)
    code=query.get("exchange",[""])[0]
    if not code:
     try:from src.world_sessions import session_status
     except ImportError:from world_sessions import session_status
     result={"sessions":session_status(dt.datetime.now(dt.timezone.utc))}
    else:
     try:
      with urlopen("https://stamp-autonomous-worker.onrender.com/world/rankings?"+urlencode({"exchange":code}),timeout=16) as upstream:
       result=json.load(upstream)
     except (OSError,ValueError):
      result=ranking_snapshot(code)
    return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
   except ValueError:
    return self.send(400,b'{"error":"unknown_exchange"}',"application/json; charset=utf-8")
   except Exception:
    return self.send(503,b'{"error":"rankings_source_unavailable"}',"application/json; charset=utf-8")
  if path=="/api/world-sessions":
   try:
    try:from src.world_sessions import session_status, snapshot as world_snapshot
    except ImportError:from world_sessions import session_status, snapshot as world_snapshot
    now=dt.datetime.now(dt.timezone.utc)
    result={"generated_utc":now.isoformat(),"sessions":session_status(now)} if parse_qs(urlsplit(self.path).query).get("calendar")==["1"] else world_snapshot()
    return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
   except Exception as exc:
    return self.send(503,json.dumps({"error":"world_sessions_unavailable","detail":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path=="/api/market/fear-greed":
   try:
    result=market_fear_greed(int(time.time()//900))
    return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
   except (OSError,ValueError,TypeError,KeyError,IndexError,OverflowError):
    return self.send(503,b'{"error":"market_fear_greed_unavailable"}',"application/json; charset=utf-8")
  if path=="/api/research/news":
   try:
    pair=parse_qs(urlsplit(self.path).query).get("symbol",[""])[0].upper()
    params={"symbol":pair} if pair else {}
    req=worker_request("/research/news?"+urlencode(params),"STAMP-dashboard-news")
    with urlopen(req,timeout=12) as response:result=json.loads(response.read(200000))
    return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
   except Exception as exc:return self.send(503,json.dumps({"error":"news_intelligence_unavailable","reason":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path=="/api/research/target":
   query=parse_qs(urlsplit(self.path).query)
   try:
    try:from src.target_research import WINDOWS
    except ImportError:from target_research import WINDOWS
    target=float(query.get("price",[""])[0])
    hours=int(query.get("hours",[""])[0])
    if query.get("symbol")!=[STAMP] or hours not in WINDOWS or not math.isfinite(target) or target<=0:
     raise ValueError("invalid_target")
   except (ValueError,OverflowError):
    return self.send(400,b'{"error":"invalid_target"}',"application/json")
   try:
    report=stamp_target_report(target,hours)
    return self.send(200,json.dumps(report,allow_nan=False).encode(),"application/json; charset=utf-8")
   except (OSError,ValueError,RuntimeError):
    return self.send(503,b'{"error":"target_research_unavailable"}',"application/json")
  if path=="/api/workspace":
   try:from src.multi_asset import VENUES
   except ImportError:from multi_asset import VENUES
   query=parse_qs(urlsplit(self.path).query)
   pair=query.get("symbol",[STAMP])[0].upper()
   frame=query.get("frame",["1h"])[0]
   if not pair.isascii() or not pair.isalnum() or not pair.endswith("USDT") or not 5<=len(pair)<=26 or frame not in stamp_pool.FRAMES:
    return self.send(400,b'{"error":"invalid_workspace_market"}',"application/json")
   venue=query.get("venue",[""])[0]
   if venue and (venue not in VENUES or pair==STAMP):
    return self.send(400,b'{"error":"invalid_workspace_venue"}',"application/json")
   result=full_workspace(pair,frame,venue) if venue else full_workspace(pair,frame)
   return self.send(200,json.dumps(browser_projection(result),allow_nan=False).encode(),"application/json; charset=utf-8")
  if path in ("/api/assets/learning-loop","/api/engine-state","/api/research/workspace"):
   try:
    q=parse_qs(urlsplit(self.path).query)
    pair=q.get("symbol",[""])[0].upper()
    if not pair.endswith("USDT") or not 5<=len(pair)<=26 or not pair.isascii() or not pair.isalnum():raise ValueError("invalid_symbol")
    if path=="/api/research/workspace":result=research_workspace(pair)
    else:result=worker_research(pair,path=="/api/engine-state")
    return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
   except ValueError as exc:return self.send(400,json.dumps({"error":str(exc)}).encode(),"application/json; charset=utf-8")
   except Exception as exc:return self.send(503,json.dumps({"error":"learning_loop_unavailable","reason":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path=="/api/assets/microstructure":
   try:
    try:from src import venue_microstructure
    except ImportError:import venue_microstructure
    q=parse_qs(urlsplit(self.path).query)
    result=venue_microstructure.microstructure(q.get("symbol",[""])[0],q.get("venue",[""])[0])
    return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
   except (ValueError,TypeError) as exc:return self.send(400,json.dumps({"error":str(exc)}).encode(),"application/json; charset=utf-8")
   except Exception as exc:return self.send(503,json.dumps({"error":"microstructure_unavailable","code":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path.startswith("/api/assets/"):
   try:
    try:from src import multi_asset
    except ImportError:import multi_asset
    query=parse_qs(urlsplit(self.path).query)
    try:from src import market_gateway
    except ImportError:import market_gateway
    if path=="/api/assets/universe":result=market_gateway.catalog()
    elif path=="/api/assets/snapshot":result=market_gateway.snapshot(query.get("symbol",[""])[0],query.get("venue",[None])[0])
    elif path=="/api/assets/quote":result=market_gateway.quote(query.get("symbol",[""])[0],query.get("venue",[""])[0])
    elif path=="/api/assets/venues":result=multi_asset.venue_comparison(query.get("symbol",[""])[0])
    elif path=="/api/assets/diagnostics":result=multi_asset.venue_diagnostics(query.get("symbol",[""])[0])
    elif path=="/api/assets/compare":result=multi_asset.compare(query.get("primary",[""])[0],query.get("secondary",[""])[0])
    else:return self.send(404,b"Not found")
    return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
   except json.JSONDecodeError:
    return self.send(503,b'{"error":"asset_source_unavailable"}',"application/json; charset=utf-8")
   except (ValueError,TypeError) as exc:
    return self.send(400,json.dumps({"error":type(exc).__name__,"reason":str(exc)}).encode(),"application/json; charset=utf-8")
   except Exception as exc:
    return self.send(503,json.dumps({"error":"asset_source_unavailable","code":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path=="/api/worker-status":
   try:
    return self.send(200,json.dumps(worker_status(),allow_nan=False).encode(),"application/json; charset=utf-8")
   except Exception as exc:
    return self.send(503,json.dumps({"error":"worker_status_unavailable","code":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path in ("/api/dex-markets","/api/dex-token-trades"):
   try:
    try:from src.trade_tape import dex_market_catalog,dex_token_trades
    except ImportError:from trade_tape import dex_market_catalog,dex_token_trades
    query=parse_qs(urlsplit(self.path).query)
    network=query.get("network",["solana"])[0]
    result=(dex_market_catalog(network,query.get("feed",["pump"])[0]) if path=="/api/dex-markets"
            else dex_token_trades(network,query.get("contract",[""])[0]))
    return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
   except ValueError as exc:
    return self.send(400,json.dumps({"error":str(exc)}).encode(),"application/json; charset=utf-8")
   except (OSError,KeyError,TypeError,IndexError):
    return self.send(503,b'{"error":"dex_source_unavailable"}',"application/json; charset=utf-8")
  if path=="/api/trade-tape":
   try:
    from src.trade_tape import snapshot as trade_tape_snapshot
   except ImportError:
    from trade_tape import snapshot as trade_tape_snapshot
   try:
    query=parse_qs(urlsplit(self.path).query)
    result=trade_tape_snapshot(*(query.get(key,[""])[0] for key in ("symbol","network","contract")))
    return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
   except ValueError as exc:
    return self.send(400,json.dumps({"error":str(exc)}).encode(),"application/json; charset=utf-8")
   except Exception:
    return self.send(503,b'{"error":"trade_tape_unavailable"}',"application/json; charset=utf-8")
  if path=="/api/market-events":
   query=parse_qs(urlsplit(self.path).query)
   try:
    pair=event_symbol(query.get("symbol",[""])[0])
   except ValueError as exc:
    return self.send(400,json.dumps({"error":str(exc)}).encode(),"application/json; charset=utf-8")
   archive={}
   if pair==STAMP:
    current=CACHE.get("payload") or {}
    archive=current.get("operations") or (read_embedded() or {}).get("operations") or {}
   result=dashboard_events(pair,archive)
   return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
  if path=="/api/market-update":
   query=parse_qs(urlsplit(self.path).query)
   try:
    pair=event_symbol(query.get("symbol",[""])[0]);frame=query.get("frame",[""])[0]
    result=stamp_market_update(frame) if pair==STAMP else market_update(pair,frame,fetch_mexc_quote)
    return self.send(200,json.dumps(result,allow_nan=False).encode(),"application/json; charset=utf-8")
   except ValueError as exc:
    return self.send(400,json.dumps({"error":str(exc)}).encode(),"application/json; charset=utf-8")
   except Exception:
    return self.send(503,b'{"error":"market_update_unavailable"}',"application/json; charset=utf-8")
  if path=="/api/quote":
   # Independently fetched public exchange quote; research can remain archived.
   # Endpoint stays authenticated, like the rest of the private dashboard.
   try:
    archive=CACHE.get("payload") or read_embedded() or {}
    live_quote=stamp_pool.live_quote() if (archive.get("market") or {}).get("provenance") else fetch_mexc_quote()
    return self.send(200,json.dumps({"quote":live_quote,"server_utc":dt.datetime.now(dt.timezone.utc).isoformat()},allow_nan=False).encode(),"application/json; charset=utf-8")
   except Exception as exc:
    return self.send(503,json.dumps({"error":"quote_unavailable","code":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path=="/api/dashboard":
   try:return self.send(200,json.dumps(with_assurance(cached()),allow_nan=False).encode(),"application/json; charset=utf-8")
   except Exception as exc:
    # Return a machine-readable, non-secret error code for client recovery.
    code=type(exc).__name__
    return self.send(503,json.dumps({"error":"dashboard_unavailable","code":code}).encode(),"application/json; charset=utf-8")
  if path=="/api/observatory":
   snapshot=cached_research_only()
   if not snapshot:return self.send(503,b'{"error":"no_embedded_research"}',"application/json; charset=utf-8")
   return self.send(200,json.dumps(observatory_archive(snapshot),allow_nan=False).encode(),"application/json; charset=utf-8")
  if path=="/api/dashboard-lite":
   try:
    data=cached_research_only()
    if data is None:return self.send(503,b'{"error":"no_embedded_research"}',"application/json; charset=utf-8")
    return self.send(200,json.dumps(with_assurance(data),allow_nan=False).encode(),"application/json; charset=utf-8")
   except Exception as exc:
    return self.send(503,json.dumps({"error":"recovery_unavailable","code":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path=="/api/assurance":
   current=cached_research_only()
   if current is None:return self.send(503,b'{"error":"no_research"}',"application/json; charset=utf-8")
   return self.send(200,json.dumps(with_assurance(current)["output_assurance"],allow_nan=False).encode(),"application/json; charset=utf-8")
  if path=="/api/diagnostics":
   # This endpoint is authenticated; never return credentials or token values.
   try:
    snapshot=read_embedded()
    current=cached_research_only()
    snapshot_age=age(snapshot.get("observed_utc")) if snapshot else None
    payload={"api":"ok","utc":dt.datetime.now(dt.timezone.utc).isoformat(),
      "snapshot_available":bool(snapshot),"snapshot_at_utc":snapshot.get("observed_utc") if snapshot else None,
      "snapshot_age_seconds":snapshot_age,"snapshot_fresh":snapshot_age is not None and snapshot_age<=900,
      "github_live_refresh_configured":bool(os.getenv("GITHUB_READ_TOKEN","").strip()),
      "github_connection_state":github_connection_state(CACHE.get("payload"),bool(os.getenv("GITHUB_READ_TOKEN","").strip())),
      "snapshot_mode":"per_research_cycle_deployment" if not os.getenv("GITHUB_READ_TOKEN","").strip() else "github_api_with_fallback",
      "research_available":bool(current),"live_quote_status":"not_checked",
      "auth":"authenticated_session"}
    return self.send(200,json.dumps(payload,allow_nan=False).encode(),"application/json; charset=utf-8")
   except Exception as exc:
    return self.send(503,json.dumps({"error":"diagnostics_unavailable","code":type(exc).__name__}).encode(),"application/json; charset=utf-8")
  if path=="/api/status":
   # No sensitive data, and still behind the same application authentication.
   try:
    embedded=read_embedded()
    current=CACHE.get("payload")
    obs=(current or embedded or {}).get("observed_utc")
    return self.send(200,json.dumps({"api":"ok","embedded_research":bool(embedded),"cached_research":isinstance(current,dict),
      "research_source":(current or embedded or {}).get("source","unavailable"),
      "observation_utc":obs,"observation_age_seconds":age(obs),
      "research_fresh":age(obs) is not None and age(obs)<=900,
      "github_refresh_enabled":bool(os.getenv("GITHUB_READ_TOKEN","").strip()),
      "github_connection_state":github_connection_state(current,bool(os.getenv("GITHUB_READ_TOKEN","").strip())),
      "github_errors":(current or {}).get("errors") or (current or {}).get("github_errors") or {},
      "quote_status":(current or {}).get("live_quote",{}).get("status","not_checked"),
      "utc":dt.datetime.now(dt.timezone.utc).isoformat()}).encode(),"application/json; charset=utf-8")
   except Exception:
    return self.send(503,b'{"api":"error"}',"application/json; charset=utf-8")
  if path=="/market-flow":return self.send(302,b"",extra={"Location":"/#tools"})
  pages={"/","/index.html","/nexus","/nexus-preview","/nexus-classic","/legacy","/login"}
  assets={"/assets/"+name:(name,"text/javascript") for name in ("workspace.js","technical-overlays.js","market-stream.js")}
  if path not in pages and path not in assets:return self.send(404,b"Not found")
  name,kind=("workspace.html","text/html") if path in pages else assets[path]
  try:
   content=(ROOT/"dashboard"/name).read_bytes()
   if name=="workspace.html":
    content=content.replace(b"<!-- integration-links -->",integration_links(),1)
    snapshot=read_embedded()
    if snapshot:
     payload=json.dumps(browser_projection(workspace_archive(snapshot)),ensure_ascii=False,allow_nan=False)
     payload=payload.replace("&","\\u0026").replace("<","\\u003c").replace(">","\\u003e")
     initial=('<template id="stamp-initial">'+payload+'</template>').encode()
     content=content.replace(b"</body>",initial+b"</body>",1)
   return self.send(200,content,kind+"; charset=utf-8")
  except OSError:return self.send(503,b"Asset unavailable")
 def do_POST(self):
  path=urlsplit(self.path).path
  if path.startswith(AGENT_PREFIX+"/"):
   if not session_valid(self.headers.get("Cookie")) and not authorized(self.headers.get("Authorization")):
    return self.send(401,b'{"error":"login_required"}',"application/json")
   return forward_agent(self,path,post=True)
  if path in ("/login","/logout") and self.headers.get("Sec-Fetch-Site")=="cross-site":
   return self.send(403,b"Same-site request required")
  if path=="/logout":
   return self.send(303,b"",extra={"Location":"/","Set-Cookie":"stamp_session=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax"})
  if path=="/api/research/priority":
   if not session_valid(self.headers.get("Cookie")):
    return self.send(401,b'{"error":"login_required"}',"application/json")
   if self.headers.get("Sec-Fetch-Site") not in (None,"same-origin") or self.headers.get("Content-Type")!="application/json":
    return self.send(403,b'{"error":"same_origin_required"}',"application/json")
   token=os.getenv("STAMP_PRIORITY_TOKEN","")
   if not token:return self.send(503,b'{"error":"priority_unavailable"}',"application/json")
   try:
    length=int(self.headers.get("Content-Length","0"))
    if not 0<length<=128:raise ValueError("invalid_request_size")
    payload=json.loads(self.rfile.read(length))
    pair=payload["symbol"]
    if not isinstance(pair,str) or not pair.isascii() or not pair.isalnum() or not 5<=len(pair)<=26 or not pair.endswith("USDT") or pair!=pair.upper():
     raise ValueError("invalid_symbol")
   except (ValueError,TypeError,KeyError):
    return self.send(400,b'{"error":"invalid_symbol"}',"application/json")
   req=Request("https://stamp-autonomous-worker.onrender.com/research/priority",
    data=json.dumps({"symbol":pair}).encode(),
    headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
   try:
    with urlopen(req,timeout=10) as response:
     return self.send(response.status,response.read(512),"application/json")
   except HTTPError as exc:
    if exc.code==422:return self.send(422,exc.read(512),"application/json")
    return self.send(503,b'{"error":"priority_unavailable"}',"application/json")
   except OSError:
    return self.send(503,b'{"error":"priority_unavailable"}',"application/json")
  if path!="/login":return self.send(405,b"Method not allowed")
  try:
   length=int(self.headers.get("Content-Length","0"))
   if length<1 or length>2048:return self.send(400,b"Invalid request")
   fields=parse_qs(self.rfile.read(length).decode("utf-8"),keep_blank_values=True)
   username=fields.get("user",[""])[0]
   password=fields.get("password",[""])[0]
   good=authorized("Basic "+base64.b64encode((username+":"+password).encode()).decode())
  except (ValueError,UnicodeError,TypeError):good=False
  trades=parse_qs(urlsplit(self.path).query).get("view")==["trades"]
  preview=parse_qs(urlsplit(self.path).query).get("view")==["preview"]
  if not good:return self.send(401,login_html(True,trades,preview),"text/html; charset=utf-8")
  return self.send(303,b"",extra={"Location":"/nexus-preview" if preview else "/#tools" if trades else "/","Set-Cookie":"stamp_session="+make_session()+f"; Path=/; Max-Age={SESSION_TTL}; HttpOnly; Secure; SameSite=Lax"})
def main():
 if not os.getenv("DASHBOARD_USER") or not os.getenv("DASHBOARD_PASSWORD"):raise SystemExit("Refusing to start without dashboard authentication")
 port=int(os.getenv("PORT","10000"))
 ThreadingHTTPServer(("0.0.0.0",port),Handler).serve_forever()
if __name__=="__main__":main()

