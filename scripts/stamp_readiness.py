"""Read-only STAMP market-evidence production readiness audit.
A successful workflow is not proof of fresh quotes or validated forecasts."""
import argparse, datetime as dt, hashlib, json, math, os, pathlib, re, urllib.request
REPO="mosulonsol-max/STAMP"
FILES=("workflow_health.json","candle_quality.json","forecast_scorecard.json","model_diagnosis.json","latest.json")
UTC=dt.timezone.utc
def timestamp(value):
    try:
        x=dt.datetime.fromisoformat(value.replace("Z","+00:00"))
        return x.astimezone(UTC) if x.tzinfo else None
    except (ValueError,TypeError,AttributeError):return None
def age(value,now):
    v=timestamp(value)
    return round((now-v).total_seconds()) if v else None
def fresh(value,now,limit):
    seconds=age(value,now)
    return seconds is not None and 0<=seconds<=limit
def integer(value):
    return value if type(value) is int and value>=0 else None
def audit(inputs,revision,now):
    w=inputs["workflow_health.json"]; c=inputs["candle_quality.json"]; s=inputs["forecast_scorecard.json"]; m=inputs["model_diagnosis.json"]; latest=inputs["latest.json"]
    blockers=[]; evidence={}
    stage=w.get("steps")
    workflow_ok=w.get("pipeline_passed") is True and isinstance(stage,dict) and bool(stage) and all(x=="success" for x in stage.values())
    wf_age=age(w.get("timestamp_utc"),now)
    evidence["workflow"]={"passed":workflow_ok,"ageSeconds":wf_age,"at":w.get("timestamp_utc"),"runId":str(w.get("run_id",""))}
    if not workflow_ok: blockers.append("workflow_failed_or_unverified")
    if not fresh(w.get("timestamp_utc"),now,7200):blockers.append("workflow_observation_stale")
    ticker=latest.get("raw",{}).get("pumpswap",{}).get("ticker",{})
    value=ticker.get("data",{});price=value.get("lastPrice")
    quote_time=ticker.get("retrieved_at_utc")
    price_valid=type(price) in (int,float) and math.isfinite(price) and price>0
    ticker_ok=ticker.get("error") is None and price_valid and fresh(quote_time,now,900)
    evidence["quote"]={"at":quote_time,"ageSeconds":age(quote_time,now),"source":ticker.get("source"),"fresh":ticker_ok,"priceObservedUSD":price if price_valid else None}
    if not ticker_ok:blockers.append("live_quote_missing_or_stale")
    evidence["candles"]={}
    for tf in ("15m","1h","4h","1d"):
        row=c.get(tf,{})
        count=integer(row.get("count"));gaps=integer(row.get("gaps"))
        pct=round(100*gaps/(count+gaps),2) if count is not None and gaps is not None and count+gaps>0 else None
        evidence["candles"][tf]={"count":count,"missingIntervals":gaps,"missingPct":pct,"lastOpenMs":integer(row.get("last_open_ms"))}
        if pct is None or gaps>0:blockers.append("candle_gaps_"+tf)
    eligible=[k for k,v in s.get("models",{}).items() if isinstance(v,dict) and v.get("promotion_eligible") is True] if isinstance(s.get("models"),dict) else []
    forecast_fresh=fresh(s.get("generated_at_utc"),now,7200) and fresh(m.get("generated_at_utc"),now,7200)
    evidence["forecast"]={"scorecardAt":s.get("generated_at_utc"),"diagnosisAt":m.get("generated_at_utc"),"evaluatedLive":integer(s.get("evaluated_total")),"historicalReconstructions":integer(s.get("evaluated_historical_total")),"promotionEligibleCount":len(eligible),"diagnosisFresh":forecast_fresh}
    if not forecast_fresh:blockers.append("forecast_evidence_stale")
    if not eligible:blockers.append("no_validated_forecast_model")
    trace=w.get("trace",[]);failed=0
    if isinstance(trace,list):failed=sum(integer(x.get("telemetry_failed")) or 0 for x in trace if isinstance(x,dict))
    evidence["telemetry"]={"reportedFailedHandoffs":failed}
    if failed:blockers.append("pipeline_telemetry_delivery_failed")
    return {"schema":1,"project":"STAMP","at":int(now.timestamp()),"sourceRevision":revision,"state":"qualified_evidence" if not blockers else "degraded","marketEvidenceReady":not blockers,"forecastSaleReady":False,"blockers":blockers,"evidence":evidence,"note":"Evidence audit only; observed quote may be stale. No trade or payment is executed. No forecast accuracy is asserted."}
def download(url,limit):
    r=urllib.request.Request(url,headers={"User-Agent":"TELORITH-AQIC-readiness/1","Accept":"application/json"})
    with urllib.request.urlopen(r,timeout=12) as response:
        b=response.read(limit+1)
    if len(b)>limit:raise ValueError("source too large")
    return b
def collect():
    rev=json.loads(download("https://api.github.com/repos/"+REPO+"/commits/main",400000))["sha"]
    if not re.fullmatch("[0-9a-f]{40}",rev):raise ValueError("invalid revision")
    data={};hashes={}
    for name in FILES:
        raw=download("https://raw.githubusercontent.com/"+REPO+"/"+rev+"/data/"+name,10_000_000)
        hashes[name]=hashlib.sha256(raw).hexdigest(); data[name]=json.loads(raw)
    out=audit(data,rev,dt.datetime.now(UTC));out["artifactSha256"]=hashes;return out
def main():
    p=argparse.ArgumentParser();p.add_argument("--out",type=pathlib.Path,required=True);args=p.parse_args()
    try:result=collect()
    except Exception as exc:
        result={"schema":1,"project":"STAMP","at":int(dt.datetime.now(UTC).timestamp()),"state":"source_unavailable","marketEvidenceReady":False,"forecastSaleReady":False,"blockers":["market_evidence_source_unavailable"],"error":type(exc).__name__}
    temp=args.out.with_suffix(".tmp");temp.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n");os.replace(temp,args.out)
    print(json.dumps({k:result.get(k) for k in ("state","sourceRevision","forecastSaleReady","blockers")}))
if __name__=="__main__":main()
