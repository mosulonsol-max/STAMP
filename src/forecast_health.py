"""Forecast issuance watchdog: successful pipeline steps do not imply fresh predictions."""
import datetime as dt,json,pathlib,sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
MAX_FORECAST_AGE_SECONDS=9000  # 150 minutes, tolerant of GitHub schedule drift
MAX_MARKET_AGE_SECONDS=5400  # 90 minutes
def parse(s):
 try:
  value=dt.datetime.fromisoformat(str(s).replace("Z","+00:00"))
  return value.astimezone(dt.timezone.utc) if value.tzinfo is not None else None
 except (TypeError,ValueError):return None
def refresh_report(report,now=None):
 """Re-evaluate cached issuance evidence at request time; never promote validation."""
 now=now or dt.datetime.now(dt.timezone.utc)
 result=dict(report) if isinstance(report,dict) else {}
 timing={"forecast_not_issued_recently","market_snapshot_stale","forecast_timestamp_in_future","market_timestamp_in_future"}
 reasons=[x for x in (result.get("reasons") or []) if x not in timing]
 for field,age_field,limit,stale,future in (
  ("last_forecast_utc","last_forecast_age_seconds",MAX_FORECAST_AGE_SECONDS,"forecast_not_issued_recently","forecast_timestamp_in_future"),
  ("last_market_observation_utc","market_age_seconds",MAX_MARKET_AGE_SECONDS,"market_snapshot_stale","market_timestamp_in_future")):
  timestamp=parse(result.get(field))
  age=(now-timestamp).total_seconds() if timestamp else None
  result[age_field]=age
  if age is None or age>limit:reasons.append(stale)
  elif age<0:reasons.append(future)
 result["evaluated_at_utc"]=now.isoformat()
 result["reasons"]=list(dict.fromkeys(reasons))
 result["status"]="degraded" if reasons else "healthy"
 return result

def assess(root=ROOT,now=None):
 now=now or dt.datetime.now(dt.timezone.utc)
 data=root/"data"
 try:
  journal=[json.loads(line) for line in (data/"forecast_journal.jsonl").read_text().splitlines() if line.strip()]
 except (OSError,ValueError):journal=[]
 try:snapshot=json.loads((data/"latest.json").read_text())
 except (OSError,ValueError):snapshot={}
 market_id=((snapshot.get("raw") or {}).get("market") or {}).get("id")
 forecasts=[x for x in journal if x.get("event")=="forecast" and x.get("market_id")==market_id]
 dated=[(parse(x.get("created_at_utc")),x) for x in forecasts]
 last=max(((t,x) for t,x in dated if t is not None),key=lambda item:item[0],default=(None,{}))[1]
 issued=parse(last.get("created_at_utc"))
 market=parse((snapshot.get("raw") or {}).get("collected_at_utc"))
 forecast_age=(now-issued).total_seconds() if issued else None
 market_age=(now-market).total_seconds() if market else None
 reasons=[]
 if forecast_age is None or forecast_age>MAX_FORECAST_AGE_SECONDS:reasons.append("forecast_not_issued_recently")
 if last.get("forecast_class")=="pool_quote_no_change_baseline":reasons.append("only_pool_quote_baseline_available")
 if market_age is None or market_age>MAX_MARKET_AGE_SECONDS:reasons.append("market_snapshot_stale")
 report={"checked_at_utc":now.isoformat(),"status":"healthy" if not reasons else "degraded",
  "forecast_total":len(forecasts),"last_forecast_utc":last.get("created_at_utc"),
  "last_forecast_class":last.get("forecast_class"),"last_forecast_age_seconds":forecast_age,
  "last_market_observation_utc":(snapshot.get("raw") or {}).get("collected_at_utc"),
  "market_age_seconds":market_age,"reasons":reasons,
  "model_validated":last.get("forecast_class") in ("validated_experimental","approved_internal_model"),
  "note":"Shadow forecasts are recorded but not validated trading signals."}
 report=refresh_report(report,now)
 (data/"forecast_activity.json").write_text(json.dumps(report,indent=2)+"\n")
 return report
if __name__=="__main__":
 report=assess()
 print(json.dumps(report))
 sys.exit(0 if report["status"]=="healthy" else 1)

