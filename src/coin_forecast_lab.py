"""Replay STAMP's forecast journal with a delayed-label River challenger."""
import hashlib
import heapq
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

JOURNAL = Path('data/forecast_journal.jsonl')
LATEST = Path('data/forecast_lab.json')
HISTORY = Path('data/forecast_lab_history.jsonl')
REPLAY_VERSION = 1


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def score(events, model_factory):
    forecasts, outcomes = {}, {}
    for event in events:
        if event.get("event") == "forecast" and isinstance(event.get("id"), str):
            forecasts.setdefault(event["id"], event)
        elif (event.get("event") == "outcome"
              and isinstance(event.get("forecast_id"), str)
              and event.get("status") in ("evaluated", "evaluated_historical")):
            outcomes.setdefault(event["forecast_id"], event)

    groups = defaultdict(list)
    for fid, forecast in forecasts.items():
        outcome = outcomes.get(fid)
        if not outcome:
            continue
        try:
            created = timestamp(forecast["created_at_utc"])
            due = timestamp(forecast["due_at_utc"])
            measured = timestamp(outcome["measurement_time_utc"])
            available = timestamp(outcome["evaluated_at_utc"])
            predicted = float(forecast["predicted_log_return"])
            actual = float(outcome["actual_log_return"])
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            continue
        market, horizon = forecast.get("market_id"), forecast.get("horizon")
        outcome_market = outcome.get("market_id")
        if market is None and outcome_market is None and outcome.get("price_source") in (
            "MEXC_15m_completed_candle", "MEXC_current_ticker",
        ):
            # Older STAMP forecasts predate market IDs. Keep their verified MEXC
            # outcomes separate from the later PumpSwap forecasts.
            market = outcome_market = "mexc:STAMPUSDT:legacy"
        if (not isinstance(market, str) or not market or not isinstance(horizon, str) or not horizon
                or outcome_market != market or created >= due or measured < created
                or available < measured or not all(map(math.isfinite, (predicted, actual)))):
            continue
        groups[market, horizon].append((created, fid, max(due, available), predicted, actual))

    results = []
    for (market, horizon), rows in sorted(groups.items()):
        pending = []
        model = model_factory()
        trained = samples = 0
        challenger_error = stamp_error = baseline_error = 0.0
        for created, fid, available, prediction, actual in sorted(rows):
            while pending and pending[0][0] < created:
                _, _, previous, observed = heapq.heappop(pending)
                model.learn_one({"stamp_log_return": previous}, observed)
                trained += 1
            if trained:
                challenger = model.predict_one({"stamp_log_return": prediction})
                challenger_error += abs(challenger - actual)
                stamp_error += abs(prediction - actual)
                baseline_error += abs(actual)
                samples += 1
            heapq.heappush(pending, (available, fid, prediction, actual))
        results.append({
            "market": market, "horizon": horizon, "samples": samples, "eligible": len(rows),
            "river_log_mae": challenger_error / samples if samples else None,
            "stamp_log_mae": stamp_error / samples if samples else None,
            "zero_log_mae": baseline_error / samples if samples else None,
        })
    return results


def run(journal, tracking_directory, revision):
    import mlflow
    from river import linear_model, preprocessing

    raw = journal.read_bytes()
    events = [json.loads(line) for line in raw.splitlines() if line.strip()]
    groups = score(events, lambda: preprocessing.StandardScaler() | linear_model.LinearRegression())
    report = {"revision": revision, "journal_sha256": hashlib.sha256(raw).hexdigest(), "groups": groups}
    tracking_directory.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri("sqlite:///" + str(tracking_directory / "forecast-lab.db"))
    experiment = mlflow.get_experiment_by_name("STAMP Forecast Lab")
    if experiment is None:
        mlflow.create_experiment("STAMP Forecast Lab", artifact_location=(tracking_directory / "artifacts").resolve().as_uri())
    mlflow.set_experiment("STAMP Forecast Lab")
    with mlflow.start_run(run_name="river-journal-replay") as active:
        report["mlflow_run_id"] = active.info.run_id
        mlflow.log_params({"revision": revision, "journal_sha256": report["journal_sha256"]})
        mlflow.log_metrics({"scored_predictions": sum(group["samples"] for group in groups)})
        for index, group in enumerate(groups):
            mlflow.log_metrics({
                f"group_{index}_{key}": value
                for key, value in group.items()
                if key in ("samples", "river_log_mae", "stamp_log_mae", "zero_log_mae") and value is not None
            })
        mlflow.log_dict(report, "forecast-lab.json")
    return report


def read_events(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def evidence_key(events):
    """Key the replay on settled evidence, independent of new pending forecasts."""
    forecasts = {}
    outcomes = {}
    for event in events:
        if event.get("event") == "forecast":
            forecasts.setdefault(event.get("id"), event)
        elif event.get("event") == "outcome" and event.get("status") in ("evaluated", "evaluated_historical"):
            outcomes.setdefault(event.get("forecast_id"), event)
    paired = [(forecasts[fid], outcomes[fid]) for fid in sorted(outcomes.keys() & forecasts.keys()) if fid]
    if not paired:
        return None
    payload = json.dumps([REPLAY_VERSION, paired], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def pending_replay():
    key = evidence_key(read_events(JOURNAL))
    latest = json.loads(LATEST.read_text()) if LATEST.exists() else {}
    return key if key != latest.get("evidence_key") else None


def run_automatic(tracking_directory, revision, workflow_run_id):
    key = pending_replay()
    if key is None:
        return
    history = read_events(HISTORY) if HISTORY.exists() else []
    report = next((record for record in reversed(history) if record.get("evidence_key") == key), None)
    if report is None:
        report = run(JOURNAL, tracking_directory, revision)
        report.update(
            evidence_key=key, mode="shadow", evaluated_at_utc=datetime.now(timezone.utc).isoformat(),
            workflow_run_id=workflow_run_id,
        )
        with HISTORY.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(report, allow_nan=False) + "\n")
    temp = LATEST.with_suffix(".tmp")
    temp.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(LATEST)


if __name__ == "__main__":
    import os
    import traceback
    import sys

    temp = Path(os.environ["RUNNER_TEMP"])
    if sys.argv[1:] == ["--needs-replay"]:
        print("true" if pending_replay() else "false")
        sys.exit(0)
    if sys.argv[1:] == ["--automatic"]:
        run_automatic(temp / "forecast-lab", os.environ["GITHUB_SHA"], os.environ["GITHUB_RUN_ID"])
        sys.exit(0)
    result = {"run_id": os.environ["GITHUB_RUN_ID"]}
    try:
        report = run(Path("data/forecast_journal.jsonl"), temp / "forecast-lab", os.environ["GITHUB_SHA"])
        result.update(state="completed", reply=(
            "تقييم River على سجل STAMP. المقارنة حسب السوق والأفق، والخطأ بمتوسط القيمة المطلقة للعائد اللوغاريتمي. "
            "النتائج بحثية. تسجيل MLflow داخل هذه المهمة.\n\n"
            + json.dumps(report, ensure_ascii=False, indent=2)
        ))
    except Exception as error:
        traceback.print_exc()
        result.update(state="failed", reply=f"تعذر تشغيل تقييم River وMLflow ({type(error).__name__}).")
    (temp / "stamp-agent-reply.json").write_text(json.dumps(result), encoding="utf-8")
