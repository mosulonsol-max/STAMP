"""Autonomous per-asset prospective validation. Never promote from backtests alone."""
import datetime as dt,gzip,json,math,os,pathlib
from array import array
from collections import deque
import watch_priority
from multi_asset import symbol,forecasts,candles,universe,recent_closed_returns
from forecast_adaptation import DEFAULT, advance, drift, shared_models, transferred_model

ROOT=pathlib.Path(__file__).resolve().parents[1]
PATH=ROOT/"data"/"multi_asset_forecasts.json"
HORIZONS={"15m":900000,"1h":3600000,"4h":14400000,"1d":86400000}
MIN_VERIFIED=30
# New STAMP forecasts belong to the exact-mint PumpSwap pipeline.
POOL_RESEARCH_SYMBOLS={"STAMPUSDT"}
from research_storage import encode_state, decode_state, prepare_archive_chunks, read_archive, write_archive, publish_pair_states, release_cycle_memory
from news_intelligence import refresh as refresh_news, apply_model as apply_news_model, evaluate_model as evaluate_news_model
def merge_state(computed,persisted):
    """Preserve the union of forecasts when overlapping worker deployments finish out of order."""
    newest=max((computed,persisted),key=lambda state:str(state.get("loop_updated_at_utc") or ""))
    merged=dict(newest)
    by_id={}
    for state in (persisted,computed):
        for record in state.get("records") or []:
            if not isinstance(record,dict) or not isinstance(record.get("id"),str):continue
            previous=by_id.get(record["id"])
            if previous is None or (record.get("outcome") and not previous.get("outcome")):
                by_id[record["id"]]=record
    merged["records"]=sorted(by_id.values(),key=lambda record:(str(record.get("reference_at_utc") or ""),record["id"]))
    merged["known_pairs"]=sorted(set(persisted.get("known_pairs") or [])|set(computed.get("known_pairs") or []))
    return autonomous_review(merged)
def load():
    if os.getenv("DATABASE_URL"):
        import psycopg
        with psycopg.connect(os.environ["DATABASE_URL"],connect_timeout=10) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS research_state_compact (id INTEGER PRIMARY KEY, payload BYTEA NOT NULL, updated_at TIMESTAMPTZ DEFAULT NOW())")
            prepare_archive_chunks(conn)
            row=conn.execute("SELECT updated_at FROM research_state_compact WHERE id=1 FOR SHARE").fetchone()
            if not row:raise RuntimeError("research_state_not_initialized")
            data=read_archive(conn,row[0],for_cycle=True)
            data["_storage_revision"]=row[0].isoformat()
            return data
    try:
        d=json.loads(PATH.read_text())
        return d if isinstance(d,dict) else {}
    except (OSError,ValueError):return {}
def retrain_candidates(data):
    """Prospective research-only model selection with chronological holdout."""
    selections=data.get("model_selections") or {}
    records=data.get("records") or []
    adaptation=data.get("forecast_adaptation") or {}
    diagnostics={"evaluated_pairs":0,"insufficient_samples":0,"no_holdout_improvement":0,"selected_this_cycle":0,"eligible_samples":0,"at_utc":dt.datetime.now(dt.timezone.utc).isoformat()}
    diagnostics["exclusions"]={"unsettled":0,"invalid_audit":0,"missing_features":0,"short_returns":0,"eligible":0}
    grouped={}
    for rec in records:
        if not rec.get("outcome"):
            diagnostics["exclusions"]["unsettled"]+=1
            continue
        if (rec.get("news_effect") or {}).get("used_in_directional_forecast"):
            # News corrections are evaluated separately from the candle model.
            continue
        if not audit_records([rec])["passed"]:
            diagnostics["exclusions"]["invalid_audit"]+=1
            continue
        returns=(rec.get("features") or {}).get("recent_returns")
        if not isinstance(returns,(list,array)):
            diagnostics["exclusions"]["missing_features"]+=1
            continue
        if len(returns)<20 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in returns[-20:]):
            diagnostics["exclusions"]["short_returns"]+=1
            continue
        grouped.setdefault((rec['pair'],rec['frame']),[]).append(rec)
        diagnostics["exclusions"]["eligible"]+=1
    group_counts={key:len(rows) for key,rows in grouped.items()}
    diagnostics["eligible_groups_ge_40"]=sum(n>=40 for n in group_counts.values())
    diagnostics["max_eligible_per_group"]=max(group_counts.values(),default=0)
    diagnostics["groups_with_eligible_data"]=len(group_counts)
    diagnostics["historical_features_unrecoverable"]=diagnostics["exclusions"]["missing_features"]
    keys=sorted({(r["pair"],r["frame"]) for r in records if r.get("pair") and r.get("frame")})
    for pair,frame in keys:
        eligible=sorted(grouped.get((pair,frame),[]),key=lambda r:r["reference_at_utc"])
        eligible=eligible[-160:]
        diagnostics["eligible_samples"]+=len(eligible)
        diagnostics["evaluated_pairs"]+=1
        if len(eligible)<40:
            diagnostics["insufficient_samples"]+=1
            continue
        key=pair+"|"+frame
        incumbent=selections.get(key,DEFAULT)
        chosen,report=advance(eligible,incumbent,adaptation.get(key,{}),diagnostics["at_utc"])
        adaptation[key]=report
        if chosen is not incumbent:
            selections[key]=chosen
            diagnostics["selected_this_cycle"]+=int(report["status"]=="promoted")
        else:
            diagnostics["no_holdout_improvement"]+=int(report["status"]=="retain_incumbent")
    data["forecast_adaptation"]=adaptation
    data["peer_models"],data["peer_model_overrides"]=shared_models(grouped)
    # Self-governed next action; do not bypass holdout evidence.
    if diagnostics["selected_this_cycle"]:
        action="monitor_promoted_models"
    elif diagnostics["insufficient_samples"]:
        action="collect_more_prospective_outcomes"
    else:
        action="retain_incumbents_and_retest_next_cycle"
    diagnostics["next_action"]=action
    diagnostics["automatic_retry"]=True
    diagnostics["human_approval_required"]=False
    diagnostics["promotion_requires_holdout"]=True
    data["model_selection_diagnostics"]=diagnostics
    data["model_selections"]=selections
    return data

def audit_records(records,now=None):
    """Read-only audit: never silently repair or count unverified forecasts as successes."""
    now=now or dt.datetime.now(dt.timezone.utc)
    problems=[]
    counts={"total":0,"pending":0,"settled":0,"invalid":0,"duplicates":0,"future_issued":0,"early_settlements":0,"metric_mismatches":0}
    seen=set()
    by_frame={}
    for index,r in enumerate(records):
        counts["total"]+=1
        errors=[]
        pair=r.get("pair");frame=r.get("frame");rid=r.get("id")
        if not isinstance(pair,str) or not pair.endswith("USDT") or frame not in HORIZONS:errors.append("invalid_identity_or_frame")
        if not isinstance(rid,str) or not rid:errors.append("missing_id")
        elif rid in seen:counts["duplicates"]+=1;errors.append("duplicate_id")
        seen.add(rid)
        try:
            reference=float(r["reference_price"]);predicted=float(r["predicted_price"])
            if not all(math.isfinite(x) and x>0 for x in (reference,predicted)):raise ValueError()
            issued=dt.datetime.fromisoformat(r["reference_at_utc"]);due=dt.datetime.fromisoformat(r["due_at_utc"])
            if issued.tzinfo is None or due.tzinfo is None:raise ValueError()
            if frame in HORIZONS and abs((due-issued).total_seconds()*1000-HORIZONS[frame])>1000:errors.append("horizon_mismatch")
            if issued>now+dt.timedelta(minutes=2):counts["future_issued"]+=1;errors.append("future_reference")
            outcome=r.get("outcome")
            if outcome:
                counts["settled"]+=1
                actual=float(outcome["actual_price"])
                if not math.isfinite(actual) or actual<=0:raise ValueError()
                measured=dt.datetime.fromisoformat(outcome["measured_at_utc"])
                if measured.tzinfo is None or measured<due-dt.timedelta(seconds=1):counts["early_settlements"]+=1;errors.append("invalid_measurement_time")
                expected=math.log(actual/predicted)**2
                baseline=math.log(actual/reference)**2
                if not math.isclose(expected,float(outcome["squared_log_error"]),rel_tol=1e-7,abs_tol=1e-12) or not math.isclose(baseline,float(outcome["baseline_squared_log_error"]),rel_tol=1e-7,abs_tol=1e-12):
                    counts["metric_mismatches"]+=1;errors.append("metric_mismatch")
                if not errors:
                    x=by_frame.setdefault(frame,{"settled":0,"squared_log_error_sum":0.0,"baseline_squared_log_error_sum":0.0})
                    x["settled"]+=1;x["squared_log_error_sum"]+=expected;x["baseline_squared_log_error_sum"]+=baseline
            elif r.get("settlement_status")=="unmeasurable":
                counts["unmeasurable"]=counts.get("unmeasurable",0)+1
            else:counts["pending"]+=1
        except (KeyError,ValueError,TypeError,OverflowError,ZeroDivisionError):
            errors.append("invalid_price_or_timestamp")
        if errors:
            counts["invalid"]+=1
            if len(problems)<30:problems.append({"index":index,"id":rid,"errors":errors})
    for frame,x in by_frame.items():
        n=x["settled"];x["mse"]=x["squared_log_error_sum"]/n
        x["baseline_mse"]=x["baseline_squared_log_error_sum"]/n
        x["skill_vs_no_change"]=1-x["mse"]/x["baseline_mse"] if x["baseline_mse"]>0 else None
    return {"passed":counts["invalid"]==0,"counts":counts,"by_frame":by_frame,"problems_sample":problems,"audit_at_utc":now.isoformat(),"note":"Integrity and historical error checks only; not proof of prospective trading performance"}

def reconcile(data,now=None):
    now=now or dt.datetime.now(dt.timezone.utc)
    records=data.get("records") or []
    # De-duplicate by pair/frame/reference; once issued, values stay immutable.
    by_id={}
    for rec in records:
        if isinstance(rec,dict) and isinstance(rec.get("id"),str):by_id.setdefault(rec["id"],rec)
    records=list(by_id.values())
    del by_id
    data["records"]=records
    # Never evaluate against a later/future candle without matching the recorded target.
    due_groups={}
    for record in records:
        if record.get("outcome") or record.get("settlement_status")=="unmeasurable" or record.get("frame") not in HORIZONS or not record.get("pair"):continue
        try:
            if dt.datetime.fromisoformat(record["due_at_utc"])>now:continue
        except (KeyError,TypeError,ValueError):continue
        due_groups.setdefault((record["pair"],record["frame"]),[]).append(record)
    due_pairs=sorted({key[0] for key in due_groups})
    limit=min(256,max(8,int(os.getenv("STAMP_SETTLEMENT_BATCH","16"))))
    cursor=int(data.get("settlement_cursor",0))%max(1,len(due_pairs))
    priorities=[pair for pair in os.getenv("STAMP_PRIORITY_PAIRS","BTCUSDT,ETHUSDT,SOLUSDT,STAMPUSDT").split(",") if pair in due_pairs]
    chosen=list(dict.fromkeys(priorities))[:limit]
    scanned=0
    while due_pairs and len(chosen)<min(limit,len(due_pairs)) and scanned<len(due_pairs):
        pair=due_pairs[(cursor+scanned)%len(due_pairs)]
        if pair not in chosen:chosen.append(pair)
        scanned+=1
    data["settlement_cursor"]=(cursor+scanned)%max(1,len(due_pairs))
    diagnostics={"due_pairs":len(due_pairs),"processed_pairs":len(chosen),"settled_this_cycle":0,"failed_groups":0,"next_cursor":data["settlement_cursor"],"at_utc":now.isoformat()}
    from concurrent.futures import ThreadPoolExecutor,as_completed
    measured_at=now.isoformat()
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(candles,pair,{"1h":"60m"}.get(frame,frame),500,timeout=4):(pair,frame) for pair,frame in due_groups if pair in chosen}
        for task in as_completed(jobs):
            pair,frame=jobs.pop(task)
            try:rows=task.result()
            except (OSError,ValueError,TimeoutError):
                diagnostics["failed_groups"]+=1
                continue
            indexed={int(c["t"]):c for c in rows}
            step=HORIZONS[frame]
            targets=[int(dt.datetime.fromisoformat(rec["due_at_utc"]).timestamp()*1000)-step
                     for rec in due_groups[(pair,frame)]]
            oldest=min(indexed,default=int(now.timestamp()*1000)-500*step)
            old_targets=[target for target in targets if target not in indexed
                         and target<oldest]
            covered_history=None
            if old_targets:
                start=min(old_targets)
                end=min(start+499*step,int(now.timestamp()*1000)-step)
                try:
                    historical=candles(pair,{"1h":"60m"}.get(frame,frame),500,timeout=4,window=(start,end))
                    indexed.update((int(c["t"]),c) for c in historical)
                    covered_history=(start,end)
                    diagnostics["historical_windows"]=diagnostics.get("historical_windows",0)+1
                except (OSError,ValueError,TimeoutError):
                    diagnostics["failed_historical_windows"]=diagnostics.get("failed_historical_windows",0)+1
            for rec in due_groups[(pair,frame)]:
                due=dt.datetime.fromisoformat(rec["due_at_utc"])
                target=int(due.timestamp()*1000)-step
                prev=indexed.get(target)
                if prev is None:
                    covered=bool(rows) and oldest<=target<=int(rows[-1]["t"])
                    covered=covered or (covered_history is not None and covered_history[0]<=target<=covered_history[1])
                    if covered and now-due>=dt.timedelta(hours=24):
                        attempts=rec.get("missing_target_checks",0)+1
                        rec["missing_target_checks"]=attempts
                        if attempts>=3:
                            rec["settlement_status"]="unmeasurable"
                            diagnostics["unmeasurable_this_cycle"]=diagnostics.get("unmeasurable_this_cycle",0)+1
                    continue
                if int(prev["t"])+step>int(now.timestamp()*1000):continue
                rec.pop("missing_target_checks",None)
                actual=float(prev["c"])
                rec["outcome"]={"actual_price":actual,"measured_at_utc":measured_at,"target_at_utc":due.isoformat(),
                    "squared_log_error":math.log(actual/rec["predicted_price"])**2,
                    "baseline_squared_log_error":math.log(actual/rec["reference_price"])**2}
                diagnostics["settled_this_cycle"]+=1
    del due_groups
    data["settlement"]=diagnostics
    # Keep every issued forecast and outcome. Do not truncate evidence or silently discard history.
    data["records"]=records
    approvals={}
    learning={}
    feedback={}
    validation={}
    grouped_settled={}
    for record in records:
        key=(record["pair"],record["frame"])
        group=grouped_settled.setdefault(key,None)
        if record.get("outcome") and audit_records([record])["passed"]:
            if group is None:
                group=grouped_settled[key]=deque(maxlen=120)
            group.append(record)
    for pair,frame in sorted(grouped_settled):
        settled=grouped_settled.pop((pair,frame)) or ()
        skill=None
        if settled:
            err=sum(r["outcome"]["squared_log_error"] for r in settled)
            base=sum(r["outcome"]["baseline_squared_log_error"] for r in settled)
            skill=1-err/base if base>0 else None
        eligible=len(settled)>=MIN_VERIFIED and skill is not None and skill>0.05
        approvals[pair+"|"+frame]={"status":"validated_research" if eligible else "research_only",
            "prospective_samples":len(settled),"prospective_skill_vs_no_change":skill,
            "reason":"Prospective accuracy threshold passed; not approval to trade" if eligible else "Insufficient verified outcomes or no demonstrated predictive advantage"}
        key=pair+"|"+frame
        latest=settled[-1] if settled else None
        outcome_id=latest.get("id") if latest else None
        selected=(data.get("model_selections") or {}).get(key) or {}
        learning[key]={"status":"evaluated" if settled else "awaiting_outcomes","model_version":selected.get("version","causal_6_return_momentum_v1"),"prospective_samples":len(settled),"skill_vs_baseline":skill,"last_outcome_id":outcome_id,"retraining_performed":bool(selected)}
        feedback[key]={"status":"recorded" if settled else "awaiting_outcomes","last_outcome_id":outcome_id,"evidence_samples":len(settled),"validation_status":"eligible_research" if eligible else "research_only","updated_at_utc":now.isoformat()}
        validation[key]={"status":"eligible_research" if eligible else "research_only","evidence_source":"prospective_closed_candles_MEXC","min_samples":MIN_VERIFIED,"observed_samples":len(settled),"skill_threshold":0.05,"observed_skill":skill,"last_evaluated_outcome_id":outcome_id,"trading_approved":False,"model_retrained":bool(selected)}
    # Forecast decisions are computed by the worker; learning eligibility must use valid outcomes only.
    data["measurement_summary"]={key:{"settled":entry["prospective_samples"],"skill_vs_baseline":entry["skill_vs_baseline"],"last_outcome_id":entry["last_outcome_id"],"research_eligible":validation[key]["status"]=="eligible_research"} for key,entry in learning.items()}
    data["learning"]=learning
    data["feedback"]=feedback
    data["validation"]=validation
    data["loop_updated_at_utc"]=now.isoformat()
    data["approvals"]=approvals
    data["checked_at_utc"]=now.isoformat()
    return data
def autonomous_review(data):
    """System-owned forecast acceptance decisions. No human approval required."""
    records=data.get("records") or []
    # Audit all records individually; the public audit response samples only 30 problems.
    reviews={}
    for rec in records:
        if rid:=rec.get("id"):
            reviews[rid]=review_record(rec)
    data["autonomous_review"]=review_summary(reviews.values())|{"decisions":reviews}
    return data

def review_record(rec):
    outcome=rec.get("outcome")
    if not audit_records([rec])["passed"]:
        return {"status":"rejected","reason":"integrity_or_chronology_failure"}
    if not outcome:
        if rec.get("settlement_status")=="unmeasurable":
            return {"status":"unmeasurable","reason":"target_candle_missing_after_retries"}
        return {"status":"pending","reason":"awaiting_verified_target_candle"}
    if float(outcome["squared_log_error"])<float(outcome["baseline_squared_log_error"]):
        return {"status":"accepted","reason":"outperformed_no_change_baseline"}
    return {"status":"rejected","reason":"did_not_outperform_no_change_baseline"}

def review_summary(decisions=()):
    counts=dict.fromkeys(("accepted","rejected","pending","unmeasurable"),0)
    for value in decisions:
        counts[value["status"]]+=1
    return {"counts":counts,"checked_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),
            "policy":"per_forecast_integrity_then_error_vs_no_change; model approval separately requires prospective holdout"}

def cycle(pairs=None):
    import logging,resource
    def checkpoint(stage):logging.info('cycle stage=%s peak_rss_mib=%.1f',stage,resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)
    data=load()
    release_cycle_memory()
    checkpoint('archive_loaded')
    try:
        data['news_intelligence']=refresh_news(data.get('news_intelligence'))
    except Exception as exc:
        news=data.get('news_intelligence') or {}
        news['status']='unavailable'
        news['last_error']=type(exc).__name__
        data['news_intelligence']=news
    if pairs is None:
        # Rotate through the entire discovered market universe to respect API quotas.
        try:
            available=universe()["pairs"]
            if not available:raise ValueError("empty_exchange_universe")
            data["universe"]={"source":"MEXC exchangeInfo","count":len(available)}
        except (OSError,ValueError,KeyError,TypeError) as exc:
            available=data.get("known_pairs") or []
            data["universe_error"]=type(exc).__name__
        available=set(available)-POOL_RESEARCH_SYMBOLS
        known=set(data.get("known_pairs") or [])-POOL_RESEARCH_SYMBOLS
        requested=sorted(available|known)
        data["known_pairs"]=requested
        cursor=int(data.get("cursor",0))%max(len(requested),1)
        batch=min(max(1,int(os.getenv("STAMP_BATCH_SIZE","48"))),len(requested))
        retry=[p for p in (data.get("retry_pairs") or []) if p in requested][:max(1,batch//4)]
        # Revisit actively monitored liquid pairs each cycle, without bypassing market discovery.
        priority=[p.strip().upper() for p in os.getenv("STAMP_PRIORITY_PAIRS","BTCUSDT,ETHUSDT,SOLUSDT,STAMPUSDT").split(",")]
        priority=[p for p in dict.fromkeys(priority) if p in requested]
        watched=watch_priority.select(set(available)-set(priority),min(4,max(0,(batch-len(priority))//4)))
        pairs=(priority+watched)[:batch]
        for p in retry:
            if p not in pairs and len(pairs)<batch:pairs.append(p)
        scanned=0
        while requested and len(pairs)<batch and scanned<len(requested):
            candidate=requested[(cursor+scanned)%len(requested)]
            if candidate not in pairs:pairs.append(candidate)
            scanned+=1
        data["cursor"]=(cursor+scanned)%max(len(requested),1)
        data["coverage"]={"discovered":len(requested),"processed_this_cycle":len(pairs),
                          "next_cursor":data["cursor"],"complete_this_cycle":batch==len(requested)}
    pairs=[pair for pair in pairs if pair not in POOL_RESEARCH_SYMBOLS]
    # Retain and settle existing MEXC records with the original candle source.
    data=reconcile(data)
    release_cycle_memory()
    checkpoint('outcomes_reconciled')
    data=retrain_candidates(data)
    release_cycle_memory()
    checkpoint('models_evaluated')
    news_state=data.setdefault('news_intelligence',{})
    news_state['models']={frame:evaluate_news_model(data['records'],frame) for frame in HORIZONS}
    checkpoint('news_models_evaluated')
    issuing_pairs=set(pairs)
    issued={r["id"] for r in data["records"] if r.get("pair") in issuing_pairs}
    processed=[]
    failed={}
    for pair in pairs:
        try:
            frame_rows={tf:candles(pair,{"1h":"60m"}.get(tf,tf)) for tf in HORIZONS}
            values=forecasts(frame_rows)
        except (OSError,ValueError,TimeoutError) as exc:
            failed[pair]=type(exc).__name__
            continue
        processed.append(pair)
        for frame,result in values.items():
            if result.get("status")!="research_only":continue
            rid=pair+"|"+frame+"|"+result["reference_at_utc"]
            if rid in issued:continue
            key=pair+"|"+frame
            selected=(data.get("model_selections") or {}).get(key) or transferred_model(data,pair,frame)
            gate=(data.get("validation") or {}).get(key) or {}
            reference_ms=int(dt.datetime.fromisoformat(result["reference_at_utc"]).timestamp()*1000)
            _,returns=recent_closed_returns(frame_rows[frame],HORIZONS[frame],reference_ms)
            recent=returns[-20:]
            if selected and len(recent)<selected["lookback"]:
                selected=None
            if selected:
                result=dict(result,predicted_price=result["reference_price"]*math.exp(drift(recent,selected)),method=selected["version"])
            base_prediction=result["predicted_price"]
            news_prediction,news_feature=apply_news_model(data.get("news_intelligence") or {},data["records"],pair,frame,base_prediction,result["reference_price"],result["reference_at_utc"])
            if news_feature["used_in_directional_forecast"]:
                result=dict(result,predicted_price=news_prediction)
            models=(data.get("news_intelligence") or {}).setdefault("models",{})
            models[frame]=news_feature["model"]
            features={"recent_returns":recent,"base_predicted_log_return":news_feature["base_predicted_log_return"],"news":news_feature["analysis"]}
            if selected and "weights" in selected and result["method"]==selected["version"]:
                features["neural_model"] = selected
            data["records"].append(dict(features=features,news_effect={"used_in_directional_forecast":news_feature["used_in_directional_forecast"],"applied_log_return_adjustment":news_feature["applied_log_return_adjustment"],"model_status":news_feature["model"]["status"]},validation_at_issue=gate.get("status","research_only"),model_version=result["method"],model_origin=("pair" if selected and key in (data.get("model_selections") or {}) else "peer" if selected else "default"),id=rid,pair=pair,frame=frame,reference_price=result["reference_price"],
                predicted_price=result["predicted_price"],reference_at_utc=result["reference_at_utc"],
                due_at_utc=result["due_at_utc"],method=result["method"],outcome=None))
            issued.add(rid)
    del issued
    # Cross-venue microstructure is independently sourced and timestamped.
    # Only major verified-symbol pairs are eligible for cross-venue comparison.
    if os.getenv("STAMP_MULTI_VENUE","1")=="1":
        try:
            from venue_microstructure import collect
            from concurrent.futures import ThreadPoolExecutor
            monitored=[p for p in ("BTCUSDT","ETHUSDT","SOLUSDT") if p in processed]
            with ThreadPoolExecutor(max_workers=6) as pool:
                tasks={(p,v):pool.submit(collect,v,p) for p in monitored for v in ("MEXC","Binance","OKX","Bybit","KuCoin","Gate")}
                multi={}
                for (p,v),task in tasks.items():
                    try:
                        item=task.result(timeout=18)
                        multi.setdefault(p,{})[v]={"book":item["book"],"candles":item["candles"],"engine_effect":item["engine_effect"]}
                    except Exception as exc:multi.setdefault(p,{})[v]={"status":"unavailable","reason":type(exc).__name__}
            data["venue_evidence"]={"retrieved_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"pairs":multi,"used_in_forecast":False,"identity_scope":"major_pairs_only"}
        except Exception as exc:data["venue_evidence_error"]=type(exc).__name__
    data["retry_pairs"]=sorted(failed)
    checkpoint('forecasts_issued')
    data["cycle_result"]={"processed":processed,"failed":failed,"at_utc":dt.datetime.now(dt.timezone.utc).isoformat()}
    if os.getenv("DATABASE_URL"):
        import psycopg
        with psycopg.connect(os.environ["DATABASE_URL"],connect_timeout=10) as conn:
            row=conn.execute("SELECT updated_at FROM research_state_compact WHERE id=1 FOR UPDATE").fetchone()
            if not row:raise RuntimeError("research_state_not_initialized")
            loaded_revision=data.pop("_storage_revision",None)
            if row[0].isoformat()!=loaded_revision:
                # A newer cycle already committed. Retry from that revision instead
                # of decoding a second full archive inside a busy worker.
                raise RuntimeError("archive_revision_changed_retry")
            data["autonomous_review"]=review_summary()
            publish_pair_states(conn,data,review=review_record)
            write_archive(conn,data)
            checkpoint('archive_published')
    else:
        data=autonomous_review(data)
        PATH.parent.mkdir(parents=True,exist_ok=True)
        temp=PATH.with_suffix(".json.tmp")
        temp.write_text(json.dumps(data,indent=2,allow_nan=False))
        temp.replace(PATH)
    return data
if __name__=="__main__":
    d=cycle()
    print(json.dumps({"total":len(d["records"]),"approvals":d["approvals"]},ensure_ascii=False))
