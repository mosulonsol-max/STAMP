"""Immutable forecast journal and strictly time-ordered outcome scoring.

Forecasts are experimental observations, NOT trading recommendations.
Run on every monitoring cycle; outcomes use future observed prices only.
"""
import datetime as dt,json,math,pathlib,uuid
from adaptive_feedback import calibrate
import stamp_pool
ROOT=pathlib.Path(__file__).resolve().parents[1]
JOURNAL=ROOT/"data"/"forecast_journal.jsonl"
HORIZONS={"15m":900,"1h":3600,"4h":14400,"24h":86400,"7d":604800}
POOL_BASELINE="pool_quote_no_change_baseline"
POOL_MARK_SOURCES={stamp_pool.SOURCE,"DexScreener · PumpSwap"}
def utc(s):return dt.datetime.fromisoformat(s.replace("Z","+00:00"))
def read():
    if not JOURNAL.exists():return []
    out=[]
    for line in JOURNAL.read_text().splitlines():
        if line.strip():
            try:out.append(json.loads(line))
            except json.JSONDecodeError:pass
    return out
def append(event):
    JOURNAL.parent.mkdir(exist_ok=True)
    with JOURNAL.open("a") as f:f.write(json.dumps(event,ensure_ascii=False,sort_keys=True)+"\n")
def historical_close(due,now,root=ROOT,market_id=None):
    """Nearest *completed* 15m exchange candle close at/after due (max 15m late).

    This is a retrospective, approximate outcome, never a live-at-due tick.
    """
    path=root/"data"/"candles"/"15m.json"
    if not market_id and (path.parent/"mexc"/path.name).exists():path=path.parent/"mexc"/path.name
    try: candles=json.loads(path.read_text())
    except (OSError,ValueError):return None
    due_ms=int(due.timestamp()*1000)
    now_ms=int(now.timestamp()*1000)
    choices=[]
    for c in candles:
        if c.get("market_id")!=market_id:continue
        try:
            close_ms=int(c["t"])+900000
            price=float(c["c"])
            if due_ms<=close_ms<=min(due_ms+900000,now_ms) and math.isfinite(price) and price>0:
                choices.append((close_ms,price))
        except (TypeError,ValueError,KeyError):continue
    if not choices:return None
    close_ms,price=min(choices)
    return price,dt.datetime.fromtimestamp(close_ms/1000,dt.timezone.utc)

def verified_pool_mark(feed, market, now):
    """Timestamp provider retrieval separately from executed trades."""
    entry=feed.get("ticker") or {}
    identity=entry.get("market") or {}
    source=entry.get("source")
    if (market.get("id")!=stamp_pool.MARKET["id"] or identity.get("id")!=market["id"]
            or identity.get("price_currency")!="USD" or source not in POOL_MARK_SOURCES or entry.get("error")):
        return None
    try:
        observed=utc(entry["retrieved_at_utc"])
        price=float(entry["data"]["lastPrice"])
        if math.isfinite(price) and price>0 and 0<=(now-observed).total_seconds()<=600:
            return price,observed,source
    except (KeyError,TypeError,ValueError):
        pass
    return None


def pool_baseline(horizon, mark, market, issued_at):
    price,observed,source=mark
    return dict(horizon=horizon,created_at_utc=issued_at.isoformat(),reference_at_utc=observed.isoformat(),
                due_at_utc=(observed+dt.timedelta(seconds=HORIZONS[horizon])).isoformat(),
                source_candle="pool-mark:"+observed.strftime("%Y-%m-%dT%H"),reference_price=price,
                predicted_price=price,predicted_log_return=0.0,market_id=market["id"],price_currency="USD",
                price_source=source,forecast_class=POOL_BASELINE,model_version=POOL_BASELINE,approval_passed=False)


def evaluate(rows,now,price,root=ROOT,market_id=None, pool_mark=None):
    """Use exchange candle history when GitHub scheduled runs arrive too late.

    Preserve original missing outcomes and append a separately labelled recovery;
    never silently promote retrospective candles to live observations.
    """
    outcomes={x.get("forecast_id"):x for x in rows if x.get("event")=="outcome"}
    for event in rows:
        if event.get("event")!="forecast":continue
        fid=event["id"]
        previous=outcomes.get(fid,{})
        if previous.get("status") in ("evaluated","evaluated_historical"):continue
        due=utc(event["due_at_utc"])
        elapsed=(now-due).total_seconds()
        if elapsed<0:continue
        origin=event.get("market_id")
        baseline=event.get("forecast_class")==POOL_BASELINE
        observation=None if baseline else historical_close(due,now,root,origin)
        if baseline and pool_mark and origin==market_id and pool_mark[2]==event.get("price_source"):
            mark_price,measured,_=pool_mark
            if 0<=(measured-due).total_seconds()<=900:
                observation=(mark_price,measured)
        if observation is not None:
            actual_price,measurement_time=observation
            status="evaluated_historical"
            provenance={"price_source":"PumpSwap_observed_pool_mark" if baseline else "PumpSwap_15m_completed_candle" if origin else "MEXC_15m_completed_candle","market_id":origin,"measurement_time_utc":measurement_time.isoformat(),
                        "measurement_offset_seconds":round((measurement_time-due).total_seconds()),
                        "historical_reconstruction":True}
        elif price is not None and origin is None and market_id is None and 0<=elapsed<=120 and not previous:
            # Accept only a ticker sampled within 2 minutes of due; otherwise await the completed 15m candle.
            actual_price=price
            status="evaluated"
            provenance={"price_source":"MEXC_current_ticker","measurement_time_utc":now.isoformat(),
                        "measurement_offset_seconds":round(elapsed),"historical_reconstruction":False}
        else:
            if elapsed>1200 and not previous:
                append({"event":"outcome","forecast_id":fid,"status":"missing_timely_observation",
                        "evaluated_at_utc":now.isoformat(),"reason":"No close-enough completed candle or timely ticker"})
            continue
        base=float(event["reference_price"])
        predicted=float(event["predicted_log_return"])
        if not all(map(math.isfinite,(base,actual_price,predicted))) or base<=0:continue
        actual=math.log(actual_price/base)
        append({"event":"outcome","forecast_id":fid,"status":status,"evaluated_at_utc":now.isoformat(),
                "actual_price":actual_price,"actual_log_return":actual,"predicted_log_return":predicted,
                "absolute_log_error":abs(actual-predicted),"baseline_zero_error":abs(actual),
                "direction_correct":(actual>0)==(predicted>0) if actual!=0 and predicted!=0 else None,
                "explanation":("Sampled pool valuation, separate from executed trades and model-approval evidence." if baseline else "Historical candle close is approximate, not proof of execution or a live price at due."),
                **provenance})
def run(snapshot, *, issue=True, clock=None):
    now=utc(snapshot["raw"]["collected_at_utc"])
    raw=snapshot["raw"];market=raw.get("market") or {}
    feed=raw.get("pumpswap" if market else "mexc") or {}
    ticker=(feed.get("ticker") or {}).get("data")
    try:
        price=float(ticker["lastPrice"])
        if not math.isfinite(price) or price<=0:price=None
    except (KeyError,TypeError,ValueError):
        price=None
    rows=read()
    evaluate(rows,now,price,market_id=market.get("id"),pool_mark=verified_pool_mark(feed,market,now))
    if not issue:return {"status":"settlement_checked"}
    if price is None:return {"status":"invalid_price" if isinstance(ticker,dict) else "no_ticker"}
    model=snapshot["analysis"]["ml_experimental"]
    reports=snapshot["analysis"].get("prediction_report",{}).get("horizons")
    if reports:
        issued=[]
        issue_time=clock or dt.datetime.now(dt.timezone.utc)
        mark=verified_pool_mark(feed,market,issue_time)
        for horizon,report in reports.items():
            f=report.get("forecast")
            fallback=not isinstance(f,dict) and mark and horizon in HORIZONS and (
                report.get("inference_status")=="stale_or_disconnected_latest_window")
            if fallback:f=pool_baseline(horizon,mark,market,issue_time)
            if not isinstance(f,dict):continue
            # Persist the first issued output, never overwrite it after retraining.
            existing=next((x for x in rows if x.get("event")=="forecast" and x.get("source_candle")==f["source_candle"] and x.get("horizon")==horizon and x.get("market_id")==market.get("id") and x.get("model_version")==f["model_version"]),None)
            if existing:
                if fallback:continue
                report["forecast"]={k:v for k,v in existing.items() if k not in ("event","id")}
                snapshot["analysis"]["forecast_"+horizon]=report
                continue
            if utc(f["due_at_utc"])<=(issue_time if fallback else now):continue
            event=dict(f,event="forecast",id=str(uuid.uuid4()),model_status=report["status"],
                       predicted_direction="up" if f["predicted_log_return"]>0 else "down" if f["predicted_log_return"]<0 else "flat",
                       validation_mae=None if fallback else report["challengers"].get(report["selected_model"],{}).get("mae"),
                       baseline_mae=None if fallback else report.get("baseline_mae"),evidence_flags=snapshot["analysis"].get("flags",[]))
            append(event);issued.append(event["id"])
        return {"status":"forecast_issued" if issued else "already_issued_or_abstained","ids":issued}
    if market:return {"status":"abstain","reason":"No same-market model report"}
    # Predictions are issued only when out-of-sample gate passed.
    validated=model.get("status")=="experimental_validated"
    # Shadow forecasts accumulate evidence even when ML fails validation; never publish as signals.
    if not validated and snapshot["analysis"]["indicators"]["1h"].get("quality")!="indicators_only_not_calibrated_forecast":
        return {"status":"abstain","reason":"insufficient hourly indicators"}
    # one forecast per hourly candle, prevent duplicate issuance across five-minute polls
    candle=snapshot["analysis"]["indicators"]["1h"].get("last_closed_open_time_ms")
    if candle is None:return {"status":"no_candle"}
    key=str(candle)
    if any(x.get("event")=="forecast" and x.get("source_candle")==key for x in rows):
        return {"status":"already_issued"}
    prediction=float(model["predicted_return_log"]) if validated else math.log(snapshot["analysis"]["indicators"]["1h"]["ema6"]/snapshot["analysis"]["indicators"]["1h"]["ema20"])*0.10
    if not math.isfinite(prediction):return {"status":"invalid_prediction"}
    version="gradient_boosting_v1" if validated else "ema_gap_shadow_v1"
    # Re-read to include outcomes appended by evaluate() in this cycle.
    feedback=calibrate(read(),version,prediction)
    prediction=feedback["prediction"]
    fid=str(uuid.uuid4())
    append({"event":"forecast","id":fid,"source_candle":key,"created_at_utc":now.isoformat(),
            "due_at_utc":(now+dt.timedelta(hours=1)).isoformat(),"horizon":"1h",
            "reference_price":price,"predicted_log_return":prediction,
            "predicted_direction":"up" if prediction>0 else "down" if prediction<0 else "flat",
            "model_status":model["status"],"forecast_class":"validated_experimental" if validated else "shadow_unvalidated",
            "model_version":version,"feedback":feedback,
            "validation_mae":model.get("mae"),
            "baseline_mae":model.get("zero_return_baseline_mae"),
            "evidence_flags":snapshot["analysis"].get("flags",[])})
    return {"status":"forecast_issued","id":fid}
if __name__=="__main__":
    p=ROOT/"data"/"latest.json"
    snapshot=json.loads(p.read_text())
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--settle-only",action="store_true")
    issue=not parser.parse_args().settle_only
    result=run(snapshot,issue=issue)
    if issue:p.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(result,ensure_ascii=False))

