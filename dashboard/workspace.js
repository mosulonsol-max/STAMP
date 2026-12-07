"use strict";

const byId = id => document.getElementById(id);
const make = (tag, text, className) => {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (className) element.className = className;
  return element;
};
const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 12 });
const money = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const clock = new Intl.DateTimeFormat("ar-IQ", { dateStyle: "short", timeStyle: "short", timeZone: "Asia/Baghdad" });
const date = value => Number.isFinite(Date.parse(value)) ? clock.format(new Date(value)) : "—";
const value = x => x == null ? "—" : typeof x === "number" ? number.format(x) : typeof x === "boolean" ? x ? "نعم" : "لا" : String(x);
const offline = Boolean(byId("stamp-snapshot"));
let symbol = "STAMPUSDT";
let workspace, refreshController, chart, candles;
let chartMarket, overlays, stream, streamSymbol, forecastChart, forecastSeries, flowTimer;
const chartOptions = {autoSize:true,
  layout:{background:{color:"#ffffff"},textColor:"#516277"},
  grid:{vertLines:{color:"#ebeff4"},horzLines:{color:"#ebeff4"}},
  timeScale:{timeVisible:true}};

const intervals = { "15m":900000,"1h":3600000,"4h":14400000,"1d":86400000 };
const forms = new Set();
const supportedVenues = ["MEXC", "Binance", "OKX", "Bybit", "KuCoin", "Gate", "Bitget"];
const pairPattern = /^[A-Z0-9]{1,22}USDT$/;
const preferenceKey = "stamp.workspace.preferences.v1";
let listings = {};
let venue = "";
let preferences = {favorites:[], studies:{}};
try {
  const saved = JSON.parse(localStorage.getItem(preferenceKey));
  if (Array.isArray(saved?.favorites)) preferences.favorites = saved.favorites.filter(pair => pairPattern.test(pair));
  if (saved?.studies && typeof saved.studies === "object") preferences.studies = saved.studies;
  preferences.general = saved?.general;
} catch {
  // Workspace remains usable if browser storage is unavailable.
}

function savePreferences(message) {
  try {
    localStorage.setItem(preferenceKey, JSON.stringify(preferences));
    byId("preferences-status").textContent = message;
  } catch {
    byId("preferences-status").textContent = "حُفظ لهذه الجلسة. تخزين المتصفح غير متاح.";
  }
}

function renderPreferences() {
  const favorite = preferences.favorites.includes(symbol);
  byId("favorite").setAttribute("aria-pressed", String(favorite));
  byId("favorite").textContent = favorite ? "إزالة من المفضلة" : "أضف إلى المفضلة";
  byId("reset-market-study").hidden = !preferences.studies[symbol];
  byId("favorites").replaceChildren(...preferences.favorites.map(pair => {
    const button = make("button", pair);
    button.type = "button";
    button.dir = "ltr";
    button.addEventListener("click", () => {
      byId("symbol").value = pair;
      byId("market-form").requestSubmit();
    });
    return button;
  }));
}

function renderVenues(pair, preferred) {
  const control = byId("venue");
  const known = listings[pair];
  const choices = pair === "STAMPUSDT" ? [] : supportedVenues.filter(name =>
    !Array.isArray(known) || known.includes(name));
  control.replaceChildren(new Option(pair === "STAMPUSDT" ? "PumpSwap" : "تلقائي", ""),
    ...choices.map(name => new Option(name, name)));
  control.value = choices.includes(preferred) ? preferred : "";
  control.disabled = pair === "STAMPUSDT";
}

let assetList = ["STAMPUSDT", "BTCUSDT", "ETHUSDT", "SOLUSDT", "ZECUSDT"];
let assetPage = 0;
function renderAssets() {
  const phrase = byId("market-search").value.trim().toUpperCase().replace(/[ /-]/g, "");
  const matches = assetList.filter(pair => pair.includes(phrase));
  const size = 24;
  const pages = Math.max(1, Math.ceil(matches.length / size));
  assetPage = Math.max(0, Math.min(assetPage, pages - 1));
  byId("market-page").textContent = matches.length ? (assetPage + 1) + " / " + pages : "لا توجد نتائج";
  byId("market-prev").disabled = assetPage === 0;
  byId("market-next").disabled = assetPage + 1 >= pages;
  byId("market-list").replaceChildren(...matches.slice(assetPage * size, (assetPage + 1) * size).map(pair => {
    const button = make("button", pair.replace(/USDT$/, " / USDT"));
    button.type = "button";
    button.dir = "ltr";
    button.setAttribute("aria-pressed", String(pair === symbol));
    button.addEventListener("click", () => {
      byId("symbol").value = pair;
      byId("market-form").requestSubmit();
      byId("market-picker").open = false;
      byId("symbol").focus({preventScroll:true});
    });
    return button;
  }));
}
byId("market-search").addEventListener("input", () => { assetPage = 0; renderAssets(); });
byId("market-prev").addEventListener("click", () => { assetPage--; renderAssets(); });
byId("market-next").addEventListener("click", () => { assetPage++; renderAssets(); });

function applyStudy() {
  const study = preferences.studies[symbol] || preferences.general;
  byId("frame").value = Object.hasOwn(intervals, study?.frame) ? study.frame : "1h";
  for (const input of byId("layers").querySelectorAll("input")) {
    input.checked = Array.isArray(study?.layers) && study.layers.includes(input.value);
  }
}

function currentStudy() {
  return {frame:byId("frame").value,
    layers:[...byId("layers").querySelectorAll("input:checked")].map(input => input.value)};
}


async function request(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin", cache: "no-store", signal: AbortSignal.timeout(35000), ...options
  });
  if (response.status === 401) {
    location.assign("/login");
    throw new Error("انتهت الجلسة");
  }
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error || "تعذّر الحصول على البيانات (" + response.status + ")");
    error.status = response.status;
    error.code = result.code;
    throw error;
  }
  return result;
}

function table(headers, rows) {
  if (!rows.length) return make("p", "لا توجد نتائج مسجّلة.", "muted");
  const container = make("div", null, "scroll");
  const result = make("table");
  const title = result.createTHead().insertRow();
  for (const label of headers) {
    const cell = make("th", label);
    cell.scope = "col";
    title.append(cell);
  }
  const body = result.createTBody();
  for (const row of rows) {
    const line = body.insertRow();
    for (const item of row) {
      const cell = line.insertCell();
      if (item instanceof Node) cell.append(item);
      else cell.textContent = value(item);
    }
  }
  container.append(result);
  return container;
}

function details(label, payload) {
  const panel = make("details");
  panel.append(make("summary", label));
  if (payload == null) panel.append(make("p", "البيانات غير متاحة.", "muted"));
  else panel.append(make("pre", JSON.stringify(payload, null, 2)));
  return panel;
}

function qualitySummary(validation) {
  const panel = make("section", null, "panel");
  panel.append(make("h3", "قرارات النماذج وفحص الجودة"));
  const rows = validation?.assurance?.horizons || validation || {};
  const labels = {approved_research:"معتمد للأبحاث",failed_evidence:"لم يجتز الاختبار",
    insufficient_evidence:"الأدلة غير كافية",eligible_research:"مؤهل للأبحاث",research_only:"تجريبي"};
  const reasons = {invalid_forecast_timestamps:"توقيت التوقع غير صالح",incorrect_target_horizon:"أفق غير مطابق",
    invalid_forecast_values:"قيم التوقع ناقصة أو غير صالحة",inconsistent_forecast_values:"قيم التوقع غير متسقة",
    incorrect_forecast_horizon:"أفق غير مطابق",missing_matching_model_decision:"قرار النموذج غير مطابق",
    model_decision_stale:"قرار اعتماد قديم",model_input_stale:"مدخلات قديمة",forecast_target_elapsed:"انتهى أفق التوقع",
    insufficient_prospective_outcomes:"نتائج مستقبلية غير كافية",insufficient_forward_validation:"عينات الاختبار غير كافية",
    forward_error_not_better_than_baseline:"لم يتفوق على السعر الثابت في الاختبار",
    forward_direction_uncertain:"دقة الاتجاه غير مؤكدة",recent_prediction_error_not_better_than_baseline:"خطأ القياس الأخير لم يتفوق على السعر الثابت",
    recent_direction_uncertain:"دقة الاتجاه في النتائج الأخيرة غير مؤكدة",
    model_input_unavailable_or_stale:"مدخلات السوق قديمة أو غير متاحة",
    approval_evidence_inconsistent:"أدلة الاعتماد غير متسقة"};
  panel.append(table(["الأفق","الحالة","عينات الاختبار","نتائج مستقبلية مؤهلة","ملاحظات"],
    Object.entries(rows).filter(([,row])=>row && typeof row==="object").map(([horizon,row])=>[
      horizon, labels[row.predictive_validity || row.status] || "غير متاح", row.forward?.samples,
      row.prospective?.samples ?? row.observed_samples,
      [...new Set([...(row.issues || []),...(row.reason_codes || [])])].map(key=>reasons[key] || key).join("، ") || "—"
    ])));
  return panel;
}

function card(label, amount, note) {
  const result = make("article", null, "card");
  const quantity = make("strong", amount);
  quantity.dir = "auto";
  result.append(make("small", label), quantity);
  if (note) result.append(make("small", note));
  return result;
}

function completedCandles(market, step, now = Date.now()) {
  const byTime = new Map();
  for (const bar of market?.candles || []) {
    if (![bar.t, bar.o, bar.h, bar.l, bar.c].every(Number.isFinite) ||
        bar.t <= 0 || bar.t % step || bar.t + step > now ||
        bar.l <= 0 || bar.l > Math.min(bar.o, bar.c) || bar.h < Math.max(bar.o, bar.c)) continue;
    byTime.set(bar.t, bar);
  }
  return [...byTime.values()].sort((a,b) => a.t - b.t);
}

function targetStudy(bars, target, count, step) {
  const reference = bars.at(-1);
  if (!reference) return null;
  const ratio = target / reference.c;
  if (!Number.isFinite(ratio) || ratio <= 0 || ratio === 1) return null;
  const observations = [];
  let gaps = 0;
  for (let end = bars.length - 1; end >= count;) {
    const start = end - count;
    const base = bars[start];
    // Timestamps are unique and aligned, so a matching span proves continuity.
    if (bars[end].t - base.t !== count * step) {
      gaps++;
      end--;
      continue;
    }
    const limit = base.c * ratio;
    if (!Number.isFinite(limit) || limit <= 0) return null;
    let firstHit = null;
    for (let i = start + 1; i <= end; i++) {
      if (ratio > 1 ? bars[i].h >= limit : bars[i].l <= limit) {
        firstHit = i - start;
        break;
      }
    }
    observations.push(firstHit);
    end = start;
  }
  observations.reverse();
  return {reference, observations, gaps};
}

function medianHit(observations) {
  const hits = observations.filter(Number.isFinite).sort((a,b) => a-b);
  return hits.length >= 5 ? hits[Math.floor((hits.length - 1) / 2)] : null;
}

function renderTargetStudy() {
  const result = byId("target-result");
  const profile = byId("target-profile");
  profile.hidden = true;
  profile.replaceChildren();
  const step = intervals[workspace?.selectedFrame || byId("frame").value];
  const price = byId("target-price").valueAsNumber;
  if (!Number.isFinite(price) || price <= 0) {
    result.textContent = "أدخل سعر هدف موجبًا بوحدة السوق المختار.";
    return;
  }
  const count = Number(byId("target-window").value);
  const bars = completedCandles(workspace?.market, step);
  const study = targetStudy(bars, price, count, step);
  if (!study) {
    result.textContent = "يلزم إغلاق موثّق وهدف صالح يختلف عن سعر ذلك الإغلاق.";
    return;
  }
  const {reference, observations, gaps} = study;
  const samples = observations.length;
  const hitCount = observations.filter(Number.isFinite).length;
  const hours = n => value(n * step / 3600000) + " ساعة";
  const details = "مرجع " + value(reference.c) + " " + (workspace.market.currency || "") +
    " عند " + date(new Date(reference.t + step)) + " · نافذة " + hours(count) +
    " · عينات مكتملة " + samples + " · بدايات مستبعدة بسبب الفجوات " + gaps + ".";
  if (samples < 20) {
    result.textContent = "العينة أقل من 20 نافذة لعرض نسبة تاريخية. " + details;
    return;
  }
  const rate = (100 * hitCount / samples).toFixed(1);
  const median = medianHit(observations);
  const timing = median == null ? "حالات البلوغ قليلة لعرض وسيط زمني." :
    "في نصف حالات البلوغ على الأقل، تحقق الهدف خلال " + hours(median) +
    " بحسب أعلى أو أدنى الشمعة.";
  let evaluation = "";
  if (samples >= 40) {
    const split = Math.floor(samples / 2);
    const training = observations.slice(0, split);
    const holdout = observations.slice(split);
    const prior = training.filter(Number.isFinite).length / training.length;
    const brier = holdout.reduce((sum, hit) => sum + (prior - Number(hit !== null)) ** 2, 0) / holdout.length;
    evaluation = " اختبار على " + holdout.length + " نافذة لاحقة: خطأ الاحتمال (Brier) " + brier.toFixed(3) + ".";
    const estimated = medianHit(training);
    const measured = holdout.filter(Number.isFinite);
    if (estimated !== null && measured.length >= 5) {
      const error = measured.reduce((sum, hit) => sum + Math.abs(estimated - hit), 0) / measured.length;
      evaluation += " متوسط خطأ توقيت البلوغ " + (error * step / 3600000).toFixed(2) + " ساعة، بدقة الشمعة.";
    }
  }
  result.textContent = "نسبة البلوغ التاريخية " + rate + "% (" + hitCount + " من " + samples + "). " +
    timing + " " + details + evaluation;
  profile.append(make("h4", "البلوغ التراكمي حسب مدة الرصد"));
  for (let offset = 1; offset <= count; offset++) {
    const total = observations.filter(hit => hit !== null && hit <= offset).length;
    const rate = (100 * total / samples).toFixed(1) + "%";
    const row = make("div", null, "target-profile-row");
    const bar = make("meter");
    bar.max = samples;
    bar.value = total;
    bar.setAttribute("aria-label", hours(offset) + " · " + rate);
    row.append(make("span", hours(offset)), bar, make("strong", rate));
    profile.append(row);
  }
  profile.hidden = false;
}

function renderMarketReadout(market) {
  const step = intervals[byId("frame").value];
  const bars = completedCandles(market, step);
  const last = bars.at(-1);
  const panel = byId("market-analysis");
  panel.replaceChildren();
  if (last) {
    const history = bars.slice(-20);
    const continuous = history.length === 20 && last.t - history[0].t === 19 * step;
    const range = continuous ? history : [last];
    const low = Math.min(...range.map(bar => bar.l));
    const high = Math.max(...range.map(bar => bar.h));
    const position = high > low ? (last.c - low) / (high - low) : .5;
    const label = continuous ? "موقع الإغلاق ضمن آخر 20 شمعة" : "موقع الإغلاق ضمن آخر شمعة";
    const meter = make("meter");
    meter.min = 0;
    meter.max = 1;
    meter.value = position;
    meter.setAttribute("aria-label", label);
    const extremes = make("div", null, "range-labels");
    extremes.append(make("span", "أدنى " + value(low)), make("span", "أعلى " + value(high)));
    panel.append(make("p", label, "muted"), make("strong", "إغلاق " + value(last.c), "range-close"),
      meter, extremes, make("small", date(new Date(last.t + step)), "muted"));
  } else panel.append(make("p", "بانتظار شموع مكتملة من السوق المختار.", "muted"));
  const host = byId("market-projections");
  host.replaceChildren();
  const rows = Object.keys(intervals).filter(frame => market.research_forecasts?.[frame])
    .map(frame => [frame, market.research_forecasts[frame]]);
  for (const [frame, projection] of rows) {
    const item = make("div", null, "projection-row");
    const current = Number.isFinite(projection.predicted_price) &&
      Date.parse(projection.due_at_utc) > Date.now();
    const label = current ? value(Number(projection.predicted_price.toPrecision(7))) + " " + (market.currency || "") :
      projection.status === "stale_candles" ? "انتهى أجل الإسقاط" : "الشموع المتصلة غير كافية";
    const reference = projection.reference_price;
    const delta = current && Number.isFinite(reference) && reference > 0
      ? 100 * (projection.predicted_price / reference - 1) : null;
    if (delta !== null && Number.isFinite(delta)) {
      const direction = make("span", delta > 0 ? "↗" : delta < 0 ? "↘" : "→", "projection-direction");
      direction.dataset.direction = delta > 0 ? "up" : delta < 0 ? "down" : "flat";
      direction.setAttribute("aria-label", delta.toFixed(2) + "%");
      item.append(direction);
    }
    item.append(make("strong", frame),make("span", label),
      make("small", current ? "تجريبي · " + date(projection.due_at_utc) : "", "muted"));
    host.append(item);
  }
  if (!rows.length) host.append(make("p", "إسقاطات السوق غير متاحة حاليًا.", "muted"));
}

function describeLayers(enabled, result, latest) {
  const host = byId("layer-status");
  const messages = [];
  const history = key => result?.anchors?.[key] < latest
    ? " · نافذة تاريخية منتهية " + date(new Date(result.anchors[key] + intervals[byId("frame").value])) : "";
  for (const key of enabled) {
    let message;
    if (!result) message = "تعذّر الرسم: لا توجد بيانات صالحة أو مكتبة الرسم غير متاحة.";
    else if (key === "ichimoku") message = result.cloud ? "السحابة مرسومة" :
      result.lines ? "خطوط جزئية؛ السحابة تحتاج 52 شمعة متصلة" : "يلزم 9 شموع متصلة على الأقل";
    else if (key === "fibonacci") message = result.fibonacci ? "المستويات مرسومة بين قمة وقاع مؤكدين" : "لا توجد نقطتا انعطاف مؤكدتان في نافذة متصلة";
    else message = result.elliott.length ? "عدّ موجي مرسوم للتقييم" : ["1h","4h"].includes(byId("frame").value)
      ? "لا يوجد عدّ موجي يطابق الشروط" : "متاح في إطار الساعة أو الأربع ساعات";
    messages.push(make("span", ({ichimoku:"إيشيموكو",fibonacci:"فيبوناتشي",elliott:"إليوت"})[key] + " · " + message + history(key)));
  }
  host.replaceChildren(...messages);
}

function drawChart(market) {
  const host = byId("chart");
  const stepMs = intervals[byId("frame").value];
  const bars = completedCandles(market, stepMs);
  const points = bars.map(bar => ({time:bar.t / 1000, open:bar.o, high:bar.h, low:bar.l, close:bar.c}));
  const enabled = new Set([...byId("layers").querySelectorAll("input:checked")].map(input => input.value));
  let drawn;
  host.hidden = !points.length || !window.LightweightCharts;
  if (!host.hidden) {
    if (!chart) {
      chart = LightweightCharts.createChart(host, chartOptions);
      candles = chart.addSeries(LightweightCharts.CandlestickSeries, {
        upColor: "#238265", downColor: "#b85c4d", borderVisible: false, wickUpColor: "#238265", wickDownColor: "#b85c4d"
      });
    }
    const precision = points.at(-1).close < .01 ? 10 : points.at(-1).close < 1 ? 6 : 3;
    candles.applyOptions({priceFormat: {type: "price", precision, minMove: 10 ** -precision}});
    const step = intervals[byId("frame").value] / 1000;
    const timeline = [];
    for (const point of points) {
      const previous = timeline.at(-1);
      if (previous && point.time - previous.time > step) timeline.push({time:previous.time + step});
      timeline.push(point);
    }
    candles.setData(timeline);
    if (window.StampTechnical) {
      overlays ||= new StampTechnical.Layers(chart, candles, LightweightCharts);
      const frame = byId("frame").value;
      drawn = overlays.render(bars, intervals[frame], frame, enabled);
    }
    const key = [symbol, market.venue, byId("frame").value, ...enabled].join("|");
    if (chartMarket !== key) {
      chart.timeScale().fitContent();
      chartMarket = key;
    }
  } else if (candles) {
    candles.setData([]);
    overlays?.render([], intervals[byId("frame").value], byId("frame").value, new Set());
    chartMarket = undefined;
  }
  describeLayers(enabled, drawn, bars.at(-1)?.t);
  const gaps = points.slice(1).filter((point, index) =>
    point.time - points[index].time > intervals[byId("frame").value] / 1000).length;
  const expected = bars.length ? (bars.at(-1).t - bars[0].t) / stepMs + 1 : 0;
  byId("candle-coverage").textContent = expected
    ? bars.length + " شمعة مكتملة · " + (expected - bars.length) + " فترة بلا شمعة ضمن النطاق"
    : "لا توجد شموع مكتملة من المصدر المحدد.";
  const history = make("details");
  history.append(make("summary", "جدول آخر الشموع المكتملة" + (gaps ? " · فجوات مرصودة " + gaps : "")), table(["الوقت", "افتتاح", "أعلى", "أدنى", "إغلاق"],
    points.slice(-24).reverse().map(bar => [date(new Date(bar.time * 1000)), bar.open, bar.high, bar.low, bar.close])));
  byId("candle-table").replaceChildren(history);
}

function pulseFlow() {
  const board = document.querySelector(".engine-board");
  board.dataset.pulse = "true";
  clearTimeout(flowTimer);
  flowTimer = setTimeout(() => { board.dataset.pulse = "false"; }, 1250);
}

function drawForecasts(horizons, research, instrument) {
  const panel = byId("forecast-plot-panel");
  const rows = horizons.map(([, row]) => ({
    time: Math.floor(Date.parse(row.due_at_utc) / 1000),
    value: row.predicted_price,
    currency: row.currency
  })).filter(row => row.time > Date.now() / 1000 && Number.isFinite(row.value) &&
    row.value > 0 && row.currency === research?.currency);
  panel.hidden = !rows.length || !window.LightweightCharts;
  if (panel.hidden) {
    forecastSeries?.setData([]);
    return;
  }
  if (!forecastChart) {
    forecastChart = LightweightCharts.createChart(byId("forecast-plot"), chartOptions);
    forecastSeries = forecastChart.addSeries(LightweightCharts.LineSeries, {
      color: "#047c74", lineVisible:false, pointMarkersVisible:true,
      pointMarkersRadius:5, priceLineVisible:false
    });
  }
  byId("forecast-plot-source").textContent = [instrument.venue, research.currency].filter(Boolean).join(" · ");
  const precision = Math.max(...rows.map(row => row.value < .01 ? 12 : row.value < 1 ? 6 : 3));
  forecastSeries.applyOptions({priceFormat:{type:"price",precision,minMove:10 ** -precision}});
  forecastSeries.setData([...new Map(rows.map(row => [row.time, {time:row.time,value:row.value}])).values()]
    .sort((a, b) => a.time - b.time));
  forecastChart.timeScale().fitContent();
}

function modelInputs(report) {
  const panel = make("article", null, "panel");
  panel.append(make("h3", "المدخلات عند مرجع تقييم النموذج"));
  const labels = {regime:"الشموع والزخم",market:"العملات المرتبطة",ticker:"السعر والحجم",
    orderbook:"دفتر الأوامر",trades:"صفقات البيع والشراء",dex:"السيولة والقيمة السوقية",pool_liquidity:"احتياطي سيولة المجمّع",
    onchain:"السلسلة والمحافظ",news:"الأخبار",project:"نشاط المشروع",macro:"السوق العام",
    derivatives:"المشتقات",feedback:"نتائج سابقة"};
  const selected = new Set(report.selected_groups || []);
  const state = report.inference_status === "stale_or_disconnected_latest_window"
    ? "أحدث نافذة شموع قديمة أو غير متصلة" : "";
  panel.append(make("p", [report.engine, report.horizon, date(report.reference_utc), state].filter(Boolean).join(" · "), "muted"));
  panel.append(table(["المجموعة", "المتغيرات المتاحة", "حالة المجموعة", "آخر رصد", "المصدر"],
    Object.entries(report.groups).map(([group, row]) => [
      labels[group] || group,
      value(row.available_features) + " / " + value(row.total_features),
      !row.available_features ? row.reason === "stale" ? "قراءة قديمة" : "غير متاح" :
        selected.has(group) ? "متاح للنموذج المختار" : "متاح خارج النموذج المختار",
      date(row.observed_utc), row.source || "—"
    ])));
  return panel;
}

function renderSignal(market, research, instrument) {
  const signal = byId("signal-body");
  signal.replaceChildren();
  const now = Date.now();
  const valid = row => Number.isFinite(row.predicted_price) && row.predicted_price > 0 &&
    Date.parse(row.due_at_utc) > now;
  const ordered = [
    ...Object.entries(market.research_forecasts || {}).map(([frame, row]) =>
      ({frame, row, source:market.venue, currency:market.currency, archived:false})),
    ...Object.entries(research?.forecasts || {}).map(([frame, row]) =>
      ({frame, row, source:instrument.venue, currency:row.currency, archived:true}))
  ].filter(item => valid(item.row)).sort((a,b) => Date.parse(a.row.due_at_utc) - Date.parse(b.row.due_at_utc));
  const active = ordered[0];
  byId("signal-source").textContent = active?.source || "";
  if (active) {
    const {row, frame, currency, archived} = active;
    const classLabel = row.forecast_class === "pool_quote_no_change_baseline" ? "مرجع ثبات السعر" :
      row.forecast_class === "approved_internal_model" ? "معتمد للأبحاث عند الإصدار" :
      archived ? "توقع بحثي مسجّل" : "إسقاط تجريبي";
    const target = make("strong", value(Number(row.predicted_price.toPrecision(7))) + " " + (currency || ""), "signal-price");
    target.dir = "ltr";
    signal.append(make("span", classLabel, "signal-kind"), target,
      make("p", frame + " · موعد القياس " + date(row.due_at_utc)));
  } else {
    signal.append(make("p", "لا يوجد إسقاط ساري الأفق لهذا السوق.", "muted"));
  }
  const results = byId("measured-result");
  results.replaceChildren();
  const latest = (research?.comparison || []).filter(row => Number.isFinite(row.actual_price) && row.actual_price > 0 &&
    Number.isFinite(row.predicted_price) && row.predicted_price > 0 && Number.isFinite(Date.parse(row.measurement_time_utc)))
    .sort((a,b) => Date.parse(b.measurement_time_utc) - Date.parse(a.measurement_time_utc))[0];
  if (!latest) {
    results.append(make("p", "لا توجد نتيجة قياس موثّقة في السجل المتاح.", "muted"));
    return;
  }
  const signedError = 100 * (latest.predicted_price / latest.actual_price - 1);
  const pair = make("dl", null, "measured-pair");
  for (const [label, price] of [["السعر المتوقع",latest.predicted_price],["السعر المقاس",latest.actual_price]]) {
    pair.append(make("dt", label), make("dd", value(Number(price.toPrecision(7))) + " " + (latest.currency || research.currency || "")));
  }
  results.append(make("p", latest.horizon + " · " + date(latest.measurement_time_utc), "muted"),
    pair, make("p", "فرق آخر قياس " + (signedError > 0 ? "+" : "") + signedError.toFixed(2) + "%", "measured-error"));
}

function statusCard(name, state, label, reason) {
  const card = make("article", null, "session-card");
  card.dataset.state = state;
  card.append(make("h3", name), make("strong", label), make("p", reason, "muted"));
  return card;
}

function renderComponents(result) {
  const market = result.market || {};
  const project = result.project || {};
  const marketState = market.status === "snapshot" ? "open" : market.candles?.length ? "break" : "unknown";
  const researchState = result.research_status === "available" ? "open" : result.research ? "break" : "unknown";
  const stages = (project.stages || []).filter(row => !["success","completed","ok"].includes(row.status));
  const entries = [statusCard("بيانات السوق", marketState,
    marketState === "open" ? "وصلت لقطة" : marketState === "break" ? "أرشيف" : "غير متاح",
    [market.venue, market.candle_source, market.observed_utc && date(market.observed_utc)].filter(Boolean).join(" · ") || "لم يصل مصدر صالح."),
  statusCard("سجل التوقعات", researchState, researchState === "open" ? "متصل" : researchState === "break" ? "من الأرشيف" : "غير متاح",
    result.research_status === "worker_unavailable" ? "تعذّر الاتصال بعامل الأبحاث" :
    result.research_status === "no_forecasts" ? "لا توجد توقعات مسجلة لهذا السوق" :
    result.research ? "آخر سجل " + date(result.research.recorded_at_utc) : "لم يُحمّل سجل قياس."),
  statusCard("دورة البحث", project.passed === true ? "open" : "unknown",
    project.passed === true ? "مكتملة" : project.passed === false ? "متعثرة" : "غير معروفة",
    stages.map(row => row.stage + " · " + row.status).slice(0,4).join("، ") ||
      (project.recorded_at_utc ? date(project.recorded_at_utc) : "لا يوجد سجل مراحل متاح."))];
  const forecast = project.forecast_activity;
  if (forecast?.status) {
    const labels = {only_pool_quote_baseline_available:"المتاح مرجع ثبات السعر فقط",
      market_snapshot_stale:"آخر رصد للسوق قديم",forecast_not_issued_recently:"آخر إصدار توقع قديم",
      no_forecasts:"لا توجد توقعات صادرة"};
    const reasons = Array.isArray(forecast.reasons) ? forecast.reasons.map(reason => labels[reason] || reason) : [];
    entries.push(statusCard("إصدار توقعات STAMP", ["healthy","ok"].includes(forecast.status) ? "open" : "break",
      ["healthy","ok"].includes(forecast.status) ? "تعمل الدورة" : "محدود",
      reasons.join("، ") || "آخر فحص " + date(forecast.checked_at_utc)));
  }
  for (const [name, row] of Object.entries(result.evidence?.source_health || {})) {
    entries.push(statusCard(name, row.status === "ok" ? "open" : "unknown",
      row.status === "ok" ? "وصلت بيانات" : "غير متاح",
      [row.error, row.observed_utc && date(row.observed_utc)].filter(Boolean).join(" · ") || "لم يسجل المصدر وقت الرصد."));
  }
  byId("component-status").replaceChildren(...entries);
}

async function refreshWorld() {
  const button = byId("world-refresh");
  const status = byId("world-status");
  if (button.disabled) return;
  button.disabled = true;
  try {
    const report = await request("/api/world-sessions?calendar=1");
    const labels = {open:"مفتوحة",closed:"مغلقة",break:"استراحة",unknown:"غير متاح"};
    byId("world-sessions").replaceChildren(...report.sessions.map(row => statusCard(
      row.name, row.status, labels[row.status] || labels.unknown,
      row.next_change_utc ? "التغيير التالي " + date(row.next_change_utc) : "لا يوجد موعد موثّق"
    )), statusCard("الأسواق المشفّرة", "open", "جلسة مستمرة", "التداول مجدول على مدار الساعة؛ حالة المصادر في قسم التشغيل."));
    status.textContent = "تقويم جلسات البورصات · آخر تحديث " + date(report.generated_utc);
  } catch {
    status.textContent = "تعذّر تحميل تقويم الجلسات؛ تحقق من قسم الحالة.";
  } finally {
    button.disabled = false;
  }
}
async function refreshGlobalFlow() {
  const host = byId("global-flow");
  try {
    const data = await request("/api/market-flow");
    const metrics = [["القيمة السوقية للعملات المشفّرة", data.market_cap_usd, data.sources?.market, data.market_observed_at_utc],
      ["حجم التداول العالمي خلال 24 ساعة", data.volume_24h_usd, data.sources?.market, data.market_observed_at_utc],
      ["معروض العملات المستقرة", data.stablecoin_supply_usd, data.sources?.stablecoins, data.stablecoin_supply_observed_at_utc]];
    const compact = new Intl.NumberFormat("en-US", {notation:"compact", maximumFractionDigits:2});
    const shown = metrics.filter(([,amount]) => Number.isFinite(amount)).map(([label, amount, source, observed]) => card(label,
      compact.format(amount) + " USD", [source, observed && date(observed)].filter(Boolean).join(" · ")));
    host.replaceChildren(...(shown.length ? shown : [make("p", "لا توجد قراءة عالمية صالحة.", "muted")]));
  } catch {
    if (!host.childElementCount) host.append(make("p", "تعذّر تحميل ملخص العملات المشفّرة العالمي.", "muted"));
  }
}
byId("world-refresh").addEventListener("click", () => { refreshWorld(); refreshGlobalFlow(); });

function render(result) {
  const {instrument = {}, market = {}, research, project = {}, evidence, validation} = result;
  const currency = market.currency || instrument.price_currency || "";
  const status = market.status === "snapshot" ? "لقطة السوق" : market.status === "archived" ? "بيانات مؤرشفة" : "السوق غير متاح";
  byId("headline").textContent = symbol === "STAMPUSDT" ? "STAMP" : symbol.replace(/USDT$/, " / USDT");
  byId("instrument").textContent = [market.venue || instrument.venue, instrument.pool_quote ? "المجمّع مقابل " + instrument.pool_quote : null,
    instrument.price_currency].filter(Boolean).join(" · ");
  byId("chart-source").textContent = [market.venue, currency, status, market.candle_source === "archive" ? "شموع مؤرشفة" : market.candle_source].filter(Boolean).join(" · ");
  const metrics = [
    card("السعر المرجعي", market.price == null ? "—" : value(market.price) + " " + currency, date(market.observed_utc)),
  ];
  if (Number.isFinite(market.change_pct)) metrics.push(card("تغير 24 ساعة",
    (market.change_pct > 0 ? "+" : "") + market.change_pct.toFixed(2) + "%"));
  if (Number.isFinite(market.liquidity)) metrics.push(card("سيولة المجمّع", money.format(market.liquidity) + " " + currency));
  byId("metrics").replaceChildren(...metrics);
  drawChart(market);
  renderMarketReadout(market);
  renderSignal(market, research, instrument);
  renderComponents(result);
  if (byId("target-price").value) renderTargetStudy();
  const researchLabels = {archived:"سجل مؤرشف",available:"سجل عامل الأبحاث",no_forecasts:"لم تصدر توقعات لهذا السوق",
    archive_unavailable:"الأرشيف غير متاح",worker_unavailable:"تعذّر الاتصال بعامل الأبحاث"};
  byId("research-source").textContent = [researchLabels[result.research_status] || (research ? "سجل التوقعات" : "سجل البحث غير متاح"),
    research && instrument.venue, research?.currency, research && date(research.recorded_at_utc)].filter(Boolean).join(" · ");
  const horizons = Object.entries(research?.forecasts || {});
  drawForecasts(horizons, research, instrument);
  byId("flow-engine").textContent = project.passed === true ? "دورة مكتملة" : project.passed === false ? "دورة متعثرة" : "حالة الدورة غير متاحة";
  byId("flow-market").textContent = [market.venue, status].filter(Boolean).join(" · ");
  byId("flow-research").textContent = research ? value(research.issued) + " توقعًا مسجلًا" : "السجل غير متاح";
  byId("flow-lab").textContent = project.laboratory?.evaluated == null ? "القياس غير متاح" : value(project.laboratory.evaluated) + " تجربة مقيّمة";
  byId("flow-liquidity").textContent = market.liquidity == null ? "السيولة غير متاحة" : money.format(market.liquidity) + " " + currency;
  document.querySelector(".engine-board").dataset.active = String(market.status === "snapshot");
  byId("targets").replaceChildren(...(horizons.length ? horizons.map(([horizon, row]) => card(
    horizon + (Date.parse(row.due_at_utc) < Date.now() ? " · انتهى الأفق" : ""), value(row.predicted_price) + " " + row.currency,
    "موعد قياس السعر " + date(row.due_at_utc) + (row.forecast_class === "pool_quote_no_change_baseline" ? " · مرجع ثبات السعر عند غياب شموع حديثة" : row.forecast_class === "approved_internal_model" ? " · معتمد للأبحاث عند الإصدار" : " · بحثي")
  )) : [make("p", "لا توجد توقعات صادرة في السجل المتاح.", "muted")]));
  byId("research-counts").textContent = research ? "صادرة " + value(research.issued) + " · مقاسة " + value(research.measured) : "";
  byId("comparison").replaceChildren(table(["الأفق", "وقت الإصدار / المرجع", "موعد القياس", "التوقع", "السعر المقاس", "الفرق", "وقت القياس", "حالة القياس"],
    (research?.comparison || []).map(row => {
      const unit = row.currency || research.currency;
      const error = row.actual_price > 0 ? ((row.predicted_price / row.actual_price - 1) * 100).toFixed(2) + "%" : "—";
      return [row.horizon, date(row.created_utc), date(row.due_utc), value(row.predicted_price) + " " + unit,
        row.actual_price == null ? "—" : value(row.actual_price) + " " + unit, error, date(row.measurement_time_utc),
        row.actual_price != null ? "تم القياس" : row.status === "missing_timely_observation" ? "لا توجد قراءة ضمن المهلة" :
        Date.parse(row.due_utc) <= Date.now() ? "انتهى الأفق والقياس غير متاح" : "بانتظار القياس"];
    })));
  byId("validation").replaceChildren(qualitySummary(validation));
  byId("evidence-cards").replaceChildren();
  if (evidence?.model_inputs) byId("evidence-cards").append(modelInputs(evidence.model_inputs));
  for (const fact of evidence?.market_brief?.facts || []) {
    byId("evidence-cards").append(make("p", fact.ar + " · " + date(fact.observed_utc)));
  }
  for (const [key, label] of Object.entries({source_health:"صحة المصادر", technical:"المؤشرات الفنية", onchain:"أدلة السلسلة",
    market_context:"ارتباطات السوق", liquidity:"السيولة", news:"أخبار الأرشيف", dex:"المجمّعات", operations:"أحداث السوق",
    used:"المدخلات المستخدمة في التوقع", observed_only:"مدخلات السياق"})) {
    if (evidence?.[key]) byId("evidence-cards").append(details(label, evidence[key]));
  }
  if (!byId("evidence-cards").childElementCount) byId("evidence-cards").append(make("p", "أدلة السوق غير متاحة.", "muted"));
  byId("cycle").textContent = (project.passed === true ? "الدورة مكتملة" : project.passed === false ? "الدورة تعثرت" : "حالة الدورة غير متاحة") + " · " + date(project.recorded_at_utc);
  byId("stages").replaceChildren(table(["المرحلة", "الحالة", "انتهت", "الملفات المتبادلة"],
    (project.stages || []).map(row => [row.stage, row.status, date(row.finished_utc),
      (row.handoffs || []).map(edge => edge.from + " → " + edge.to + " · " + edge.artifact).join(" / ") || "—"])));
  if (/^\d+$/.test(String(project.run))) {
    const link = make("a", "فتح سجل الدورة");
    link.href = "https://github.com/mosulonsol-max/STAMP/actions/runs/" + project.run;
    byId("stages").append(link);
  }
  const lab = project.laboratory || {};
  byId("lab").replaceChildren(make("p", "مقترحات " + value(lab.proposals) + " · تجارب مقيّمة " + value(lab.evaluated)),
    table(["الأفق", "النموذج", "القرار", "العيّنات"], (lab.decisions || []).map(row =>
      [row.horizon, row.family, row.decision, row.evaluation_samples])));
}

function field(label, key, options, initial) {
  const wrap = make("label", label);
  const input = make(options ? "select" : "input");
  input.name = key;
  if (options) {
    for (const option of options) input.append(new Option(option, option));
  }
  input.required = true;
  if (initial) input.value = initial;
  wrap.append(input);
  return wrap;
}

function tool(host, label, endpoint, fields = [], presentation) {
  const panel = make("article", null, "panel");
  const form = make("form", null, "person-form");
  form.append(...fields, make("button", "عرض"));
  const result = make("div");
  result.setAttribute("role", "status");
  panel.append(make("h3", label), form, result);
  byId(host).append(panel);
  forms.add(result);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const selected = symbol;
  const selectedVenue = venue;
    const inputs = Object.fromEntries(new FormData(form));
    const button = form.querySelector("button");
    button.disabled = true;
    result.textContent = "جارٍ التحميل…";
    try {
      const data = await request(endpoint(selected, inputs));
      if (selected === symbol) result.replaceChildren(presentation ? presentation(data, inputs) : details("عرض تفاصيل المصدر", data));
      if (selected === symbol && !presentation) result.querySelector("details").open = true;
    } catch (error) {
      if (selected === symbol) result.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
}

const query = (path, params) => path + "?" + new URLSearchParams(params);
const pairTool = (host, label, path, presentation) => tool(host, label, pair => query(path, {symbol: pair}), [], presentation);
const sessions = ["XNYS", "XLON", "XETR", "XTKS", "XHKG", "XSHG", "XASX"];
const networks = ["solana", "eth", "bsc", "base", "polygon_pos", "arbitrum"];
const links = [
  ["context-tools", "أحداث التداول والسيولة", "/api/market-events"],
  ["context-tools", "أسعار المنصات", "/api/assets/venues"],
  ["operations-tools", "تشخيص مصادر السوق", "/api/assets/diagnostics"],
  ["market-tools", "تدفقات الأصل", "/api/market-flow"],
  ["market-tools", "العمق والسيولة على السلسلة", "/api/market-flow/depth"],
];

if (!offline) {
  for (const [host,label,path] of links) pairTool(host,label,path);
  pairTool("context-tools", "الأخبار", "/api/research/news", data =>
    table(["العنوان","المصادر","وقت الرصد","التأكيد"], (data.stories || []).map(story =>
      [story.title,(story.domains || []).join(", "),date(story.seen_at_utc),story.corroborated ? "متعدد المصادر" : "مصدر واحد"])));
  tool("market-tools", "سجل الصفقات", pair => query("/api/trade-tape", {symbol:pair}),
    [field("الجانب","side",["all","buy","sell"]),field("الفترة بالدقائق","minutes",["15","60","240"],"60")],
    (data, filters) => {
      const cutoff = Date.now() - Number(filters.minutes) * 60000;
      const trades = (data.trades || []).filter(row => row.time_ms >= cutoff &&
        (filters.side === "all" || row.side === filters.side));
      return table(["الوقت","المصدر","الجانب","السعر","الكمية","القيمة"],
        trades.slice(0,100).map(row => [date(new Date(row.time_ms)),row.source,row.side,
          value(row.price) + " " + row.quote,row.quantity,value(row.notional) + " " + row.quote]));
    });
  tool("context-tools", "مؤشر الخوف والطمع", () => "/api/market/fear-greed");
  tool("market-tools", "السيولة العالمية", () => "/api/market-flow", [], data =>
    table(["القيمة السوقية USD", "التداول خلال 24 ساعة USD", "معروض العملات المستقرة USD"],
      [[data.market_cap_usd,data.volume_24h_usd,data.stablecoin_supply_usd]]));
  tool("market-tools", "خريطة العملات", () => "/api/market-map", [], data => {
    const rows = Object.entries(data.assets || {}).slice(0, 100).map(([pair, asset]) => {
      const button = make("button", pair);
      button.type = "button";
      button.addEventListener("click", () => {
        byId("symbol").value = pair;
        byId("market-form").requestSubmit();
        byId("overview").scrollIntoView();
      });
      return [button, asset.market_cap_usd, date(asset.valuation_at)];
    });
    return table(["الزوج", "القيمة السوقية USD", "رصد التقييم"], rows);
  });
  tool("market-tools", "عمق منصة محددة", (pair, inputs) => query("/api/assets/microstructure", {symbol:pair,...inputs}),
    [field("المنصة","venue",["MEXC","Binance","OKX","Bybit","KuCoin","Gate","Bitget"])]);
  tool("market-tools", "مقارنة أصلين", (primary, {secondary}) => query("/api/assets/compare", {primary,secondary:secondary.trim().toUpperCase()}),
    [field("الأصل المقارن","secondary",null,"BTCUSDT")]);
  tool("market-tools", "مجمّعات DEX", (_, inputs) => query("/api/dex-markets", inputs),
    [field("الشبكة","network",networks),field("القائمة","feed",["pumpswap","pump","trending","new"])]);
  tool("market-tools", "مبادلات عقد DEX", (_, inputs) => query("/api/dex-token-trades", inputs),
    [field("الشبكة","network",networks),field("العقد العام","contract")]);
  tool("market-tools", "جلسات البورصات", () => "/api/world-sessions");
  tool("market-tools", "ترتيب تنفيذات الجلسة", (_, inputs) => query("/api/world-rankings", inputs),
    [field("البورصة","exchange",sessions)]);
  tool("market-tools", "محفظة سولانا للقراءة", (_, {address}) => query("/api/wallet/observe", {address:address.trim()}),
    [field("العنوان العام","address")], data => {
      const result = make("div");
      result.append(make("p", "SOL " + data.sol + " · STAMP " + data.stamp + " · " + date(data.observed_at_utc)),
        table(["العقد","الرصيد"], (data.tokens || []).map(token => [token.mint,token.amount])));
      return result;
    });
  tool("operations-tools", "حالة عامل الأبحاث", () => "/api/worker-status");
  tool("operations-tools", "حالة المسار المباشرة", () => "/api/pipeline/live");
  tool("operations-tools", "الأحداث بين المراحل", () => "/api/pipeline/events");
}

function syncStream(market) {
  const next = window.StampMarket && symbol !== "STAMPUSDT" && market?.venue === "MEXC" ? symbol : null;
  if (streamSymbol === next) return;
  stream?.stop();
  streamSymbol = next;
  if (!next) return;
  stream = new StampMarket.Stream({symbol:next, onData(update) {
    if (symbol !== next || streamSymbol !== next || !update.quote || !Number.isFinite(update.quote.price)) return;
    const first = byId("metrics").firstElementChild;
    pulseFlow();
    first?.replaceWith(card("سعر MEXC المباشر", value(update.quote.price) + " USDT", date(update.quote.provider_at_utc)));
  }});
  stream.start();
}

async function refresh() {
  refreshController?.abort();
  const controller = new AbortController();
  refreshController = controller;
  const selected = symbol;
  const selectedVenue = venue;
  const frame = byId("frame").value;
  const status = byId("status");
  status.textContent = workspace?.symbol === selected ? "تُعرض آخر قراءة متاحة أثناء التحديث…" : "جارٍ تحميل " + selected + "…";
  status.dataset.error = "false";
  try {
    const result = await request(query("/api/workspace", {symbol:selected,frame,venue:selectedVenue}), {signal:AbortSignal.any([controller.signal,AbortSignal.timeout(35000)])});
    if (refreshController !== controller || result.symbol !== selected) return;
    workspace = {...result, selectedFrame:frame, selectedVenue};
    render(result);
    syncStream(result.market);
    if (result.market.status === "snapshot") pulseFlow();
    const warnings = [];
    if (result.research_status === "worker_unavailable") warnings.push("سجل القياس غير متاح حاليًا");
    else if (!result.research) warnings.push("سجل التوقعات غير متاح");
    if (result.market.status !== "snapshot") warnings.push(result.market.candles?.length ? "يعرض الرسم آخر أرشيف متاح" : "مصدر السوق غير متاح");
    status.textContent = warnings.join(" · ");
    status.dataset.error = String(Boolean(warnings.length));
  } catch (error) {
    if (refreshController !== controller || error.name === "AbortError") return;
    status.textContent = "تعذّر التحديث." + (workspace?.symbol === selected ? " تُعرض آخر قراءة ناجحة." : "");
    status.dataset.error = "true";
  }
}

let targetRequest;
async function refreshTargetModel() {
  targetRequest?.abort();
  const output = byId("target-model");
  output.textContent = "";
  const price = byId("target-price").valueAsNumber;
  if (!Number.isFinite(price) || price <= 0 || offline) return;
  if (symbol !== "STAMPUSDT" || byId("frame").value !== "1h") {
    output.textContent = "النموذج متعدد المصادر متاح لأفق الشموع الساعية في سوق STAMP.";
    return;
  }
  const controller = new AbortController();
  targetRequest = controller;
  output.textContent = "جارٍ اختبار النموذج متعدد المصادر…";
  try {
    const report = await request(query("/api/research/target", {
      symbol, price, hours:byId("target-window").value
    }), {signal:AbortSignal.any([controller.signal,AbortSignal.timeout(35000)])});
    if (controller.signal.aborted) return;
    const labels = {insufficient_history:"السجل الساعي غير كافٍ",
      stale_reference:"مرجع السوق قديم", invalid_relative_target:"الهدف غير صالح بالنسبة إلى المرجع",
      insufficient_validation:"الحالات المؤهلة للاختبار غير كافية", insufficient_sources:"المصادر المتزامنة غير كافية",
      research_gate_not_met:"النموذج لم يتفوق على مرجعي الشموع والنسبة التاريخية في الاختبار"};
    const audit = report.validation_samples
      ? " · اختبار " + report.validation_samples + " نافذة · Brier: " + report.multisource_brier.toFixed(3)
        + " · الشموع " + report.candle_brier.toFixed(3) + " · النسبة التاريخية " + report.baseline_brier.toFixed(3)
        + " · متغيرات مؤهلة " + report.feature_count
      : "";
    if (report.status !== "experimental") {
      output.textContent = (labels[report.status] || "النموذج غير متاح") + audit + ".";
      return;
    }
    output.textContent = "احتمال نموذجي تجريبي " + (100 * report.hit_probability).toFixed(1) + "%" +
      " · نافذة " + report.hours + " ساعة · مرجع " + date(new Date(report.reference_ms)) + audit +
      (report.conditional_hours == null ? " · لم يُعتمد تقدير مستقل للتوقيت." :
        " · إذا بلغ الهدف، الزمن المقدّر " + report.conditional_hours.toFixed(1) + " ساعة.");
  } catch {
    if (!controller.signal.aborted) output.textContent = "تعذّر تحميل نتيجة النموذج متعدد المصادر.";
  }
}

byId("target-form").addEventListener("submit", event => {
  event.preventDefault();
  renderTargetStudy();
  refreshTargetModel();
});
byId("target-window").addEventListener("change", () => {
  if (byId("target-price").value) {
    renderTargetStudy();
    refreshTargetModel();
  }
});
byId("target-price").addEventListener("input", () => {
  targetRequest?.abort();
  byId("target-model").textContent = "";
  byId("target-profile").hidden = true;
  byId("target-result").textContent = "";
});

byId("market-form").addEventListener("submit", event => {
  event.preventDefault();
  const entered = byId("symbol").value.trim().toUpperCase().replace(/[ /-]/g, "");
  const candidate = entered.endsWith("USDT") ? entered : entered + "USDT";
  if (!pairPattern.test(candidate)) {
    byId("status").textContent = "أدخل رمزًا مثل BTCUSDT أو STAMPUSDT.";
    return;
  }
  const changed = candidate !== symbol;
  if (changed || venue !== byId("venue").value) {
    byId("target-price").value = "";
    byId("target-result").textContent = "";
    byId("target-profile").hidden = true;
  }
  if (changed) {
    symbol = candidate;
    applyStudy();
    renderPreferences();
    renderAssets();
    renderVenues(symbol, "");
  }
  const nextVenue = byId("venue").value;
  if (changed || venue !== nextVenue || (workspace && workspace.selectedFrame !== byId("frame").value)) {
    venue = nextVenue;
    targetRequest?.abort();
    byId("target-model").textContent = "";
    workspace = null;
    syncStream();
    render({});
    for (const result of forms) result.replaceChildren();
  }
  byId("symbol").value = symbol;
  refresh();
});
byId("agent").addEventListener("change", event => {
  byId("attachment").disabled = byId("include-market").disabled = event.target.value !== "qwen";
  renderConversation();
});
byId("layers").addEventListener("change", () => { if (workspace?.market) drawChart(workspace.market); });
for (const id of ["frame","venue"]) byId(id).addEventListener("change", () => byId("market-form").requestSubmit());
byId("favorite").addEventListener("click", () => {
  preferences.favorites = preferences.favorites.includes(symbol)
    ? preferences.favorites.filter(pair => pair !== symbol) : [...preferences.favorites, symbol];
  renderPreferences();
  savePreferences("");
});
byId("save-study").addEventListener("click", () => {
  preferences.general = currentStudy();
  savePreferences("حُفظت الدراسة العامة للأسواق التي ليس لها تخصيص.");
});
byId("save-market-study").addEventListener("click", () => {
  preferences.studies[symbol] = currentStudy();
  renderPreferences();
  savePreferences("حُفظ تخصيص " + symbol);
});
byId("reset-market-study").addEventListener("click", () => {
  delete preferences.studies[symbol];
  applyStudy();
  renderPreferences();
  savePreferences("أصبح السوق يستخدم الدراسة العامة.");
  if (workspace?.market && workspace.selectedFrame === byId("frame").value) drawChart(workspace.market);
  byId("market-form").requestSubmit();
});
byId("logout").addEventListener("click", async () => {
  await fetch("/logout", {method:"POST",credentials:"same-origin"});
  location.assign("/");
});
const conversations = new Map();
function renderConversation(pending) {
  const thread = byId("chat-thread");
  const agent = byId("agent").value;
  const messages = [...(conversations.get(agent) || []), ...(pending ? [pending] : [])];
  thread.replaceChildren(...messages.map(message => {
    const bubble = make("article", null, "chat-bubble");
    bubble.dataset.role = message.role;
    const content = make("p", message.text);
    content.dir = "auto";
    bubble.append(make("strong", message.role === "user" ? "أنت" : agent === "qwen" ? "Qwen" : agent), content);
    return bubble;
  }));
  if (!messages.length) thread.append(make("p", "ابدأ بسؤال عن السوق أو عن حالة المشروع.", "muted"));
  thread.scrollTop = thread.scrollHeight;
}
for (const [id, prompt] of [["ask-market", "اشرح حركة السوق والتوقع المتاح، واذكر ما يستند إليه."],
  ["ask-health", "اشرح الأجزاء العاملة والمتوقفة وأسبابها من الحالة المرفقة."]]) {
  byId(id).addEventListener("click", () => {
    byId("agent").value = "qwen";
    byId("agent").dispatchEvent(new Event("change"));
    byId("include-market").checked = true;
    byId("prompt").value = prompt;
    byId("prompt").focus();
  });
}
byId("clear-chat").addEventListener("click", () => {
  conversations.delete(byId("agent").value);
  renderConversation();
  byId("agent-result").textContent = "";
  byId("agent-status").textContent = "مُسحت المحادثة الحالية.";
});
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (Recognition) {
  const dictate = byId("dictate");
  dictate.hidden = false;
  dictate.addEventListener("click", () => {
    const listener = new Recognition();
    listener.lang = "ar-IQ";
    listener.onresult = event => { byId("prompt").value = event.results[0][0].transcript.slice(0, 4000); };
    listener.onerror = () => { byId("agent-status").textContent = "تعذّر الإملاء الصوتي."; };
    listener.start();
  });
}
if (window.speechSynthesis) {
  byId("speak").hidden = false;
  byId("speak").addEventListener("click", () => {
    const answer = byId("agent-result").textContent;
    if (!answer) return;
    const message = new SpeechSynthesisUtterance(answer);
    message.lang = "ar-IQ";
    speechSynthesis.cancel();
    speechSynthesis.speak(message);
  });
}

byId("agent-form").addEventListener("submit", async event => {
  event.preventDefault();
  const status = byId("agent-status");
  const result = byId("agent-result");
  const button = event.currentTarget.querySelector("button[type=submit]");
  button.disabled = true;
  const chatControls = ["agent","clear-chat","ask-market","ask-health"].map(byId);
  for (const control of chatControls) control.disabled = true;
  status.textContent = "جارٍ إرسال المهمة…";
  result.textContent = "";
  byId("agent-run").hidden = true;
  try {
    const agent = byId("agent").value;
    const message = {role:"user",text:byId("prompt").value.trim()};
    if (!message.text) throw new Error("أدخل نص المهمة.");
    const history = (conversations.get(agent) || []).slice(-8).concat(message);
    renderConversation(message);
    const job = {agent,history};
    if (job.agent === "qwen") {
      job.context = {};
      if (byId("include-market").checked && workspace) job.context.market = JSON.stringify({
        symbol, timeframe:byId("frame").value, venue:workspace.market?.venue,
        quote:workspace.market?.price, observed_at_utc:workspace.market?.observed_utc,
        market_status:workspace.market?.status, research_status:workspace.research_status,
        forecast:workspace.market?.research_forecasts?.[byId("frame").value],
        cycle_passed:workspace.project?.passed,
        failed_stages:workspace.project?.stages?.filter(row => row.status === "failure").slice(0,4)
          .map(row => String(row.stage).slice(0,70))
      });
      const attachment = byId("attachment").files[0];
      if (attachment) {
        if (attachment.size > 14000) throw new Error("المرفق النصي أكبر من الحد المتاح.");
        job.context.file = (await attachment.text()).slice(0, 3500);
      }
    }
    let response = await request("/api/coding-agents/jobs", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(job)});
    const id = response.id;
    const run = byId("agent-run");
    run.hidden = !/^[1-9]\d{0,19}$/.test(id || "");
    if (!run.hidden) run.href = "https://github.com/mosulonsol-max/STAMP/actions/runs/" + id;
    const terminal = new Set(["failed","completed","cancelled","error","succeeded"]);
    const phases = {queued:"في قائمة الانتظار",preparing:"تهيئة بيئة التشغيل",
      loading_model:"تحميل النموذج المحلي",opening_request:"فتح الطلب",
      interpreting:"Qwen يعالج الطلب",preparing_agent:"تهيئة أداة البرمجة",
      editing:"تنفيذ المهمة",returning:"جارٍ إرجاع النتيجة"};
    const deadline = Date.now() + 26 * 60 * 1000;
    while (id && !response.reply && !terminal.has(response.state) && Date.now() < deadline) {
      status.textContent = phases[response.phase || response.state] || "تم إرسال المهمة. جارٍ انتظار التنفيذ…";
      await new Promise(resolve => setTimeout(resolve, 10000));
      try {
        response = await request("/api/coding-agents/jobs/" + encodeURIComponent(id),
          {headers:{"X-Stamp-Job-Detail":"1"}});
      } catch (error) {
        if (error.code !== "github_run_not_visible" && error.status !== 503) throw error;
      }
    }
    if (id && !response.reply && !terminal.has(response.state)) {
      status.textContent = "انتهت مدة الانتظار في الصفحة. تحقق من سجل المهمة.";
      return;
    }
    const failed = ["failed","cancelled","error"].includes(response.state);
    status.textContent = failed ? "تعثرت المهمة · " + (response.reply || response.error || "") : "اكتملت المهمة.";
    if (typeof response.reply === "string" && response.reply.trim() && !failed) {
      conversations.set(agent,history.concat({role:"assistant",text:response.reply.slice(0,6000)}));
      byId("prompt").value = "";
      renderConversation();
    }
    result.textContent = typeof response.reply === "string" ? response.reply : JSON.stringify(response.reply || response.error || response, null, 2);
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
    for (const control of chatControls) control.disabled = false;
  }
});

async function refreshAutomation() {
  const status = byId("automation-status");
  const steps = {"plan":"اقتراح Qwen", "validate":"اختبار التعديل",
    "publish":"طلب الدمج", "verify_production":"التحقق من الإنتاج"};
  const labels = {success:"اكتمل",failure:"تعثر",skipped:"تُخطّي",in_progress:"جارٍ التنفيذ",
    queued:"في الانتظار",cancelled:"أُلغي"};
  let report;
  try {
    report = await request("/api/coding-agents/automation");
  } catch {
    status.textContent = "سجل الدورة غير متاح حاليًا.";
  }
  if (report) {
    if (/^[1-9]\d{0,19}$/.test(report.id || "")) {
      byId("automation-run").href = "https://github.com/mosulonsol-max/STAMP/actions/runs/" + report.id;
    }
    status.textContent = report.updated_at ? "آخر تحديث " + date(report.updated_at) : "لا توجد دورة مسجلة بعد.";
  }
  byId("automation-stages").replaceChildren(...Object.entries(steps).map(([key, label]) => {
    const stage = make("li");
    const state = report?.stages?.[key];
    if (state) stage.dataset.state = state;
    stage.append(make("strong", label), make("small", labels[state] || "لا توجد حالة", "muted"));
    return stage;
  }));
}

if (offline) {
  const snapshot = JSON.parse(byId("stamp-snapshot").content.textContent);
  workspace = {...snapshot, selectedFrame:byId("frame").value};
  render(snapshot);
  byId("status").textContent = "نسخة مؤرشفة للعمل دون اتصال";
  for (const id of ["market-form","workspace-preferences","logout","agents","tools"]) byId(id).hidden = true;
} else {
  applyStudy();
  renderVenues(symbol, venue);
  renderPreferences();
  const initial = byId("stamp-initial");
  if (initial && byId("frame").value === "1h") {
    workspace = {...JSON.parse(initial.content.textContent), selectedFrame:byId("frame").value};
    render(workspace);
  }
  refresh();
  refreshAutomation();
  refreshWorld();
  refreshGlobalFlow();
  renderConversation();
  request("/api/coding-agents/capabilities").then(data => {
    byId("chat-service").textContent = data.agents?.qwen ? "Qwen مهيأ لاستقبال الطلبات" : "Qwen غير متاح";
  }).catch(() => { byId("chat-service").textContent = "تعذّر التحقق من اتصال Qwen"; });
  renderAssets();
  const links = byId("symbols");
  request("/api/assets/universe").then(data => {
    listings = data.venues || {};
    assetList = [...new Set([...assetList, ...(data.pairs || []).filter(pair => pairPattern.test(pair))])];
    renderAssets();
    byId("catalog-status").textContent = assetList.length + " زوجًا في الفهرس";
    renderVenues(symbol, venue);
    if (byId("venue").value !== venue) byId("market-form").requestSubmit();
    const existing = new Set([...links.options].map(option => option.value));
    for (const pair of data.pairs || []) if (!existing.has(pair)) links.append(new Option(pair, pair));
  }).catch(() => { byId("catalog-status").textContent = "الفهرس غير متاح؛ تظهر الأزواج الأساسية."; });
  setInterval(() => { if (!document.hidden) { refresh(); refreshWorld(); } }, 60000);
}
