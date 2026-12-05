"""Point-in-time STAMP target crossing research at hourly candle resolution."""
import math
import statistics

HOUR = 3_600_000
WINDOWS = (1, 2, 4, 7, 8)


def target_examples(bars, hours, ratio, inputs):
    """Use nonoverlapping outcome windows with complete hourly observations."""
    examples = []
    end = len(bars) - 1
    while end - hours >= 24:
        start = end - hours
        base = bars[start]
        if bars[end]["t"] - base["t"] != hours * HOUR:
            end -= 1
            continue
        limit = base["c"] * ratio
        hit = next((offset for offset, bar in enumerate(bars[start + 1:end + 1], 1)
                    if (bar["h"] >= limit if ratio > 1 else bar["l"] <= limit)), None)
        values, _ = inputs.values(bars, start)
        examples.append((values, hit))
        end = start
    return examples[::-1]


def feature_columns(examples, current):
    """Discover eligible numeric fields from the instrument's as-of input registry."""
    return [(group, field) for group, values in sorted(current.items())
            for field, value in sorted(values.items())
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            and sum(row.get(group, {}).get(field) is not None for row, _ in examples) >= 20]


def encode(values, columns):
    vector = []
    for group, field in columns:
        value = values.get(group, {}).get(field)
        valid = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        vector.extend((max(-1e6, min(1e6, value)) if valid else 0.0, int(valid)))
    return vector


def study(bars, target, hours, inputs, now_ms):
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    aligned = {bar["t"]: bar for bar in bars if bar["t"] > 0 and not bar["t"] % HOUR
               and bar["t"] + HOUR <= now_ms}
    bars = [aligned[t] for t in sorted(aligned)][-1200:]
    if len(bars) < 25:
        return {"status": "insufficient_history"}
    reference = bars[-1]
    close_ms = reference["t"] + HOUR
    if now_ms - close_ms > 2 * HOUR:
        return {"status": "stale_reference", "reference_ms": close_ms}
    ratio = target / reference["c"]
    if not math.isfinite(ratio) or not 0 < ratio <= 100 or ratio == 1:
        return {"status": "invalid_relative_target"}
    examples = target_examples(bars, hours, ratio, inputs)
    report = {"status": "insufficient_validation", "reference_ms": close_ms,
              "reference_price": reference["c"], "samples": len(examples), "hours": hours}
    if len(examples) < 80:
        return report
    split = len(examples) * 7 // 10
    train, test = examples[:split], examples[split:]
    hits = [hit for _, hit in train if hit is not None]
    if min(len(hits), len(train) - len(hits)) < 10:
        return report
    current, manifest = inputs.values(bars, len(bars) - 1)
    columns = feature_columns(train, current)
    candles = [field for field in columns if field[0] == "regime"]
    if not candles or len({group for group, _ in columns}) < 2:
        return {**report, "status": "insufficient_sources"}
    actual = [int(hit is not None) for _, hit in test]
    prior = len(hits) / len(train)

    def mse(probabilities):
        return statistics.mean((p - y) ** 2 for p, y in zip(probabilities, actual))

    def fit(fields):
        model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=300))
        model.fit([encode(values, fields) for values, _ in train],
                  [int(hit is not None) for _, hit in train])
        probabilities = model.predict_proba([encode(values, fields) for values, _ in test])[:, 1]
        return mse(probabilities), float(model.predict_proba([encode(current, fields)])[0, 1])

    baseline = mse([prior] * len(test))
    candles_error, _ = fit(candles)
    combined_error, probability = fit(columns)
    tested_groups = sorted({group for group, _ in columns})
    report.update(validation_samples=len(test), multisource_brier=combined_error,
                  candle_brier=candles_error, baseline_brier=baseline, groups=tested_groups, feature_count=len(columns),
                  sources={group: manifest[group].get("source") for group in tested_groups if group in manifest})
    if combined_error >= min(baseline, candles_error) * .95:
        return {**report, "status": "research_gate_not_met"}

    measured = [(values, hit) for values, hit in test if hit is not None]
    if len(measured) >= 8 and len(hits) >= 20 and hours > 1:
        model = make_pipeline(StandardScaler(), Ridge(alpha=20))
        model.fit([encode(values, columns) for values, hit in train if hit is not None], hits)
        estimates = model.predict([encode(values, columns) for values, _ in measured]).clip(1, hours)
        time_error = statistics.mean(abs(float(estimate) - hit) for estimate, (_, hit) in zip(estimates, measured))
        median = statistics.median(hits)
        base_error = statistics.mean(abs(median - hit) for _, hit in measured)
        report.update(timing_samples=len(measured), timing_mae_hours=time_error, median_mae_hours=base_error)
        if time_error < base_error * .95:
            report["conditional_hours"] = float(model.predict([encode(current, columns)]).clip(1, hours)[0])
    return {**report, "status": "experimental", "hit_probability": probability}
