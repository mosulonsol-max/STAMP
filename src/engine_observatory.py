"""A bounded view of the worker's actual computation and prospective evidence."""
import datetime as dt
import math
from array import array
from collections import Counter
from multi_asset_governor import audit_records
try:
    from forecast_adaptation import drift, transferred_model
except ImportError:
    from src.forecast_adaptation import drift, transferred_model

FRAMES=("15m","1h","4h","1d")

def forecast_model_key(record):
    model = record.get("model_version") or record.get("method") or "unknown"
    if (record.get("news_effect") or {}).get("used_in_directional_forecast"):
        return model.removesuffix("_validated_news") + "_validated_news"
    return model

def empirical_range(record, outcomes):
    """Estimate a central residual range from outcomes available at issuance."""
    issued = dt.datetime.fromisoformat(record["reference_at_utc"])
    known = []
    for row in reversed(outcomes):
        if (dt.datetime.fromisoformat(row["reference_at_utc"]) < issued
            and dt.datetime.fromisoformat(row["due_at_utc"]) <= issued
            and dt.datetime.fromisoformat(row["outcome"]["measured_at_utc"]) <= issued):
            known.append(row)
            if len(known) == 100:
                break
    if len(known) < 30:
        return None
    residuals = sorted(math.log(float(row["outcome"]["actual_price"])) -
                       math.log(float(row["predicted_price"])) for row in known)
    def quantile(q):
        index = q * (len(residuals)-1)
        left = math.floor(index)
        fraction = index-left
        return residuals[left]*(1-fraction)+residuals[min(left+1,len(residuals)-1)]*fraction
    try:
        target = math.log(float(record["predicted_price"]))
        lower,upper = math.exp(target+quantile(.1)),math.exp(target+quantile(.9))
    except OverflowError:
        return None
    if not (0 < lower <= upper and math.isfinite(upper)):
        return None
    return {"lower":lower,"upper":upper,"samples":len(known),"method":"historical_residual_p10_p90"}

def summarize(data,pair,worker=None):
    now=dt.datetime.now(dt.timezone.utc)
    records=[r for r in data.get("records",[]) if r.get("pair")==pair]
    records.sort(key=lambda r:(r.get("reference_at_utc", ""),r.get("id", "")))
    reviews=(data.get("autonomous_review") or {}).get("decisions") or {}
    groups = {}
    def entry(r):
        features=r.get("features") or {}
        returns=features.get("recent_returns")
        version=r.get("model_version") or r.get("method") or "unknown"
        base_version=version.removesuffix("_validated_news")
        scale=0 if base_version=="no_change" else .5 if base_version.startswith("damped_") else -.5 if base_version.startswith("reversal_") else 1
        lookback=int(base_version.split("_")[-1]) if base_version.startswith(("momentum_","damped_","reversal_")) and base_version.split("_")[-1].isdigit() else 6
        neural=base_version.startswith("neural_")
        model=features.get("neural_model") or {}
        if neural:lookback=20
        valid=(not neural or (model.get("version")==base_version and "weights" in model)) and isinstance(returns,(list,array)) and len(returns)>=lookback and all(isinstance(x,(float,int)) and math.isfinite(x) for x in returns)
        expected=None;matches=None
        if valid:
            try:
                expected=float(r["reference_price"])*math.exp(drift(returns,model) if neural else scale*sum(returns[-lookback:])/lookback)
                news_effect=r.get("news_effect") or {}
                if news_effect.get("used_in_directional_forecast"):
                    expected*=math.exp(float(news_effect["applied_log_return_adjustment"]))
                if not math.isfinite(expected) or expected<=0:raise ValueError("invalid_calculation")
                matches=math.isclose(expected,float(r["predicted_price"]),rel_tol=1e-9)
            except (IndexError,KeyError,TypeError,ValueError,OverflowError):expected=None
        news_effect=r.get("news_effect") or {}
        display_version=forecast_model_key(r)
        return {k:r.get(k) for k in ("id","frame","reference_at_utc","due_at_utc","reference_price","predicted_price","outcome","validation_at_issue","model_origin","settlement_status")}|{
            "model_version":display_version,"inputs":{"source":"MEXC closed spot candles","recent_log_returns":list(returns) if valid else [],"lookback":lookback,"news":features.get("news"),"available":valid},
            "calculation":{"formula":"Reference × exp(neural network output + validated news correction)" if neural else f"Reference × exp({scale:g} × mean of last {lookback} log returns + validated news correction)","recomputed_price":expected,"matches_recorded":matches},
            "news_effect":r.get("news_effect"),
            "historical_range":empirical_range(r,groups.get(r["frame"],{}).get(display_version,[])),
            "review":reviews.get(r.get("id"),{"status":"unreviewed","reason":"no_saved_decision"})}
    ids = Counter(record.get("id") for record in records)
    valid = [record for record in records if ids[record.get("id")] == 1
             and audit_records([record], now)["passed"]]
    settled = [record for record in valid if record.get("outcome")]
    # A target is achieved when the audited close is within 1% of its price.
    # Compare only the same pair, frame and model, with no pooling across venues.
    for record in settled:
        groups.setdefault(record["frame"], {}).setdefault(forecast_model_key(record), []).append(record)
    latest = {}
    for record in reversed(valid):
        frame = record["frame"]
        if frame not in latest:
            latest[frame] = entry(record)
    target_rates = {}
    for frame, models in groups.items():
        target_rates[frame] = {}
        for model, outcomes in models.items():
            sample = outcomes[-100:]
            hits = sum(abs(float(record["outcome"]["actual_price"]) /
                           float(record["predicted_price"]) - 1) <= .01 for record in sample)
            actual_and_forecast = [(float(record["outcome"]["actual_price"]),
                                    float(record["predicted_price"]), float(record["reference_price"]))
                                   for record in sample]
            correct = sum((predicted > reference, predicted < reference) ==
                          (actual > reference, actual < reference)
                          for actual, predicted, reference in actual_and_forecast)
            mean_error = 100 * sum(abs(predicted / actual - 1)
                                   for actual, predicted, _ in actual_and_forecast) / len(sample)
            flat_hits = sum(abs(actual / reference - 1) <= .01
                            for actual, _, reference in actual_and_forecast)
            baseline = sum(row["outcome"]["baseline_squared_log_error"] for row in sample)
            model_error = sum(row["outcome"]["squared_log_error"] for row in sample)
            interval_samples = interval_hits = 0
            for offset, record in enumerate(sample, start=len(outcomes)-len(sample)):
                band = empirical_range(record, outcomes[:offset])
                if band is not None:
                    actual = float(record["outcome"]["actual_price"])
                    interval_samples += 1
                    interval_hits += ((band["lower"] <= actual or math.isclose(band["lower"], actual))
                                      and (actual <= band["upper"] or math.isclose(band["upper"], actual)))
            target_rates[frame][model] = {
                                         "interval_coverage":{"nominal": .8, "hits": interval_hits,
                                             "samples": interval_samples,
                                             "rate": interval_hits / interval_samples if interval_samples >= 30 else None},
                                         "direction_accuracy": correct / len(sample),
                                         "flat_target_rate":flat_hits / len(sample) if len(sample)>=30 else None,
                                         "skill_vs_flat":1-model_error/baseline if baseline>0 and len(sample)>=30 else None, "mean_price_error_pct": mean_error,"hits": hits, "samples": len(sample),
                                         "rate": hits / len(sample) if len(sample) >= 30 else None}
    by_verified_at = sorted(settled, key=lambda record: record["outcome"]["measured_at_utc"])[-16:]
    scene_outcomes = [{"id": record["id"], "frame": record["frame"],
                       "measured_at_utc": record["outcome"]["measured_at_utc"]}
                      for record in by_verified_at]
    invalid_outcomes = sum(bool(record.get("outcome")) for record in records) - len(settled)
    counts = {status: sum(reviews.get(record.get("id"), {}).get("status") == status
                          for record in valid) for status in ("accepted", "rejected", "pending", "unmeasurable")}
    last_cycle=data.get("cycle_result") or {}
    diagnostic=data.get("model_selection_diagnostics") or {}
    news=data.get("news_intelligence") or {}
    news_models=news.get("models") or {}
    news_active=any((record.get("news_effect") or {}).get("used_in_directional_forecast") for record in latest.values())
    used_inputs=["Closed candle prices","Recorded recent log returns","Verified target candle outcomes for evaluation"]
    if news_active:used_inputs.append("Economic, political and digital-asset headline correction with prospective walk-forward validation")
    observed_inputs=["Corroborated headline sentiment awaiting prospective validation","Cross-venue order books","Cross-venue candle momentum","Global exchange sessions","Public executed buy/sell samples"]
    return {"symbol":pair,"source":"worker_recorded_computation","generated_utc":now.isoformat(),"storage":"postgres" if worker and worker.get("storage")=="postgres" else "ephemeral_filesystem",
        "worker":worker or {},"archive_updated_at_utc":data.get("loop_updated_at_utc"),"review_updated_at_utc":(data.get("autonomous_review") or {}).get("checked_at_utc"),
        "coverage":{"universe":(data.get("universe") or {}).get("count"),"archive_records":data.get("archive_records_total",len(data.get("records",[]))),"pair_records":len(records),"settled":len(settled),"invalid_outcomes":invalid_outcomes,"decisions":counts},
        "collection":{"source":"MEXC closed spot candles","processed_in_last_batch":pair in last_cycle.get("processed",[]),"last_batch_at_utc":last_cycle.get("at_utc"),"last_error":last_cycle.get("failed",{}).get(pair),"retry_queued":pair in data.get("retry_pairs",[])},
        "target_rates":target_rates,"scene_outcomes":scene_outcomes,"settlement_queue":data.get("settlement") or {},"latest":latest,"recent_outcomes":[entry(r) for r in settled[-16:]],
        "validation":{frame:(data.get("validation") or {}).get(pair+"|"+frame,{}) for frame in FRAMES},
        "learning":{"peer_models":{frame:model for frame in FRAMES if (model:=transferred_model(data,pair,frame))},"selected_models":{frame:value for frame in FRAMES if (value:=(data.get("model_selections") or {}).get(pair+"|"+frame))},"adaptation":{frame:value for frame in FRAMES if (value:=(data.get("forecast_adaptation") or {}).get(pair+"|"+frame))},"next_action":diagnostic.get("next_action"),"missing_historical_features":diagnostic.get("historical_features_unrecoverable"),"policy":"Candidates must improve error by 5% on a chronological holdout and 20 later outcomes. Degraded adaptive models revert to unchanged price."},
        "news_model":{"status":"validated" if news_active else "collecting_prospective_evidence","models":news_models,"source_status":news.get("status"),"checked_at_utc":news.get("checked_at_utc")},
        "input_contract":{"used":used_inputs,"observed_only":observed_inputs,"not_implemented":["On-chain holder features in this model","Automatic live trade execution"]},
        "trading_approved":False}
