#!/usr/bin/env python3
"""STAMP hourly data acquisition and evidence-gated analysis. Public endpoints; no trading."""
import json, time, datetime, pathlib, os
import requests
from concurrent.futures import ThreadPoolExecutor
from market_features import technical
import stamp_pool
from candlestick_features import analyze as candle_patterns
ROOT=pathlib.Path(__file__).resolve().parents[1]
CONTRACT="EKtmPPLaCbEEKiwoHHtV7TsRsmPXs5CMGtQtZFSiinsc"
NOW=datetime.datetime.now(datetime.timezone.utc).isoformat()
S=requests.Session(); S.headers.update({"User-Agent":"STAMP-private-monitor/0.1","Accept":"application/json"})
def get(url,params=None):
    try:
        r=S.get(url,params=params,timeout=18); r.raise_for_status(); return r.json(),None
    except Exception as e: return None,str(e)[:240]
def record(source,url,data,error=None):
    return {"source":source,"url":url,"retrieved_at_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"data":data,"error":error}
def dex():
    url="https://api.dexscreener.com/token-pairs/v1/solana/"+CONTRACT
    d,e=get(url)
    if isinstance(d,list):
        d=[{"chainId":p.get("chainId"),"dexId":p.get("dexId"),"pairAddress":p.get("pairAddress"),
        "baseToken":p.get("baseToken"),"quoteToken":p.get("quoteToken"),"priceUsd":p.get("priceUsd"),
        "liquidity":p.get("liquidity"),"volume":p.get("volume"),"txns":p.get("txns"),
        "priceChange":p.get("priceChange"),"fdv":p.get("fdv"),"marketCap":p.get("marketCap"),"pairCreatedAt":p.get("pairCreatedAt")}
        for p in d if p.get("baseToken",{}).get("address")==CONTRACT or p.get("quoteToken",{}).get("address")==CONTRACT]
    return record("DexScreener",url,d,e)
def project():
    u="https://api.github.com/repos/BasedDEV101/ZcashMEME/commits"
    d,e=get(u,{"per_page":5})
    if isinstance(d,list): d=[{"sha":x.get("sha"),"date":x.get("commit",{}).get("committer",{}).get("date"),"message":x.get("commit",{}).get("message"),"url":x.get("html_url")} for x in d]
    return record("GitHub",u,d,e)
def macro():
    u="https://api.coingecko.com/api/v3/coins/markets"
    d,e=get(u,{"vs_currency":"usd","ids":"bitcoin,ethereum,solana,zcash","price_change_percentage":"1h,24h"})
    if isinstance(d,list):d=[{"id":x.get("id"),"price":x.get("current_price"),"change_24h":x.get("price_change_percentage_24h"),"last_updated":x.get("last_updated")} for x in d]
    return record("CoinGecko",u,d,e)
def candles(item,interval_ms):
    d=item.get("data"); nowms=int(time.time()*1000)
    if not isinstance(d,list):return []
    out=[]
    for c in d:
        try:
            t=int(c[0]); close_t=int(c[6]) if len(c)>6 and str(c[6]).isdigit() else t+interval_ms
            if max(close_t,t+interval_ms)>nowms:continue
            out.append({"t":t,"o":float(c[1]),"h":float(c[2]),"l":float(c[3]),"c":float(c[4]),"v":float(c[5])})
        except (TypeError,ValueError,IndexError):continue
    return sorted(out,key=lambda x:x["t"])
def ema(values,n):
    if len(values)<n:return None
    v=sum(values[:n])/n; alpha=2/(n+1)
    for x in values[n:]:v=alpha*x+(1-alpha)*v
    return v
def rsi(values,n=14):
    if len(values)<n+1:return None
    dif=[values[i]-values[i-1] for i in range(1,len(values))]
    gains=[max(0,x) for x in dif]; losses=[max(0,-x) for x in dif]
    ag=sum(gains[:n])/n; al=sum(losses[:n])/n
    for g,l in zip(gains[n:],losses[n:]):ag=(ag*(n-1)+g)/n;al=(al*(n-1)+l)/n
    return 100 if al==0 else 100-100/(1+ag/al)
def atr(cs,n=14):
    if len(cs)<n+1:return None
    tr=[max(cs[i]["h"]-cs[i]["l"],abs(cs[i]["h"]-cs[i-1]["c"]),abs(cs[i]["l"]-cs[i-1]["c"])) for i in range(1,len(cs))]
    return sum(tr[-n:])/n
def metrics(cs):
    if len(cs)<35:return {"quality":"insufficient_completed_candles","count":len(cs)}
    c=[x["c"] for x in cs]; v=[x["v"] for x in cs]
    e12=ema(c,12);e26=ema(c,26)
    prev12=ema(c[:-1],12);prev26=ema(c[:-1],26)
    return {"quality":"indicators_only_not_calibrated_forecast","count":len(cs),"last_closed_open_time_ms":cs[-1]["t"],
      "last_close":c[-1],"ema6":ema(c,6),"ema12":e12,"ema20":ema(c,20),
      "rsi14":rsi(c),"macd_line":e12-e26 if e12 and e26 else None,
      "macd_line_previous":prev12-prev26 if prev12 and prev26 else None,
      "atr14":atr(cs),"volume_last_vs_prev20":v[-1]/(sum(v[-21:-1])/20) if sum(v[-21:-1])>0 else None,
      "highest_high_prev20":max(x["h"] for x in cs[-21:-1]),"lowest_low_prev20":min(x["l"] for x in cs[-21:-1])}
def latest_15m(path):
    try:
        return json.loads(path.read_text())["raw"]["pumpswap"]["klines_15m"]
    except (OSError, ValueError, KeyError, TypeError):
        return None

def main():
    global NOW
    NOW=datetime.datetime.now(datetime.timezone.utc).isoformat()
    latest_path=ROOT/"data"/"latest.json"
    previous=latest_15m(latest_path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        # Other providers may run in parallel; GeckoTerminal requests must
        # share a rate coordinator and the previously failed frame goes first.
        overview,project_info,macro_info=[pool.submit(fn) for fn in (dex,project,macro)]
        first=stamp_pool.candle_record("15m",retry=True)
        now_ms=int(time.time()*1000)
        market={"klines_15m":stamp_pool.cached_15m(first,previous,now_ms),
                "ticker":stamp_pool.ticker(retry=True),
                "trades":stamp_pool.recent_trades(retry=True)}
        for tf in ("1h","4h","1d"):
            market["klines_"+tf]=stamp_pool.candle_record(tf,retry=True)
        now_ms=int(time.time()*1000)
        for target,source in (("1h","15m"),("4h","1h"),("1d","4h")):
            if market["klines_"+source].get("cached") or market["klines_"+source].get("error"):
                continue
            market["klines_"+target]=stamp_pool.recover_closed_candles(
                market["klines_"+target],market["klines_"+source],target,source,now_ms)
        data={"contract":CONTRACT,"market":stamp_pool.MARKET,"pumpswap":market,
              "dex":overview.result(),"project":project_info.result(),"macro":macro_info.result()}
    NOW=datetime.datetime.now(datetime.timezone.utc).isoformat()
    data["collected_at_utc"]=NOW
    series={tf:candles(market["klines_"+tf],step) for tf,(_,_,step,_) in stamp_pool.FRAMES.items()}
    indicators={tf:metrics(rows) for tf,rows in series.items()}
    advanced={tf:technical(rows) for tf,rows in series.items()}
    candle_analysis={tf:candle_patterns(rows) for tf,rows in series.items()}
    executed_trades=stamp_pool.trade_summary(market["trades"]["data"])
    ml={"status":"awaiting_archived_research"}
    ob={"quality":"not_applicable","market_type":"AMM"}
    book_features={"status":"not_applicable","market_type":"AMM"}
    flags=[]
    if market["klines_15m"].get("cached"):
        flags.append("cached_15m_candles_live_retrieval_failed")
    for tf,m in indicators.items():
        if m.get("count",0)<35:flags.append("insufficient_"+tf+"_candles")
        elif (m.get("volume_last_vs_prev20") or 0)>1.5 and m["last_close"]>m["highest_high_prev20"]:flags.append("confirmed_closed_candle_breakout_"+tf)
        elif (m.get("volume_last_vs_prev20") or 0)>1.5 and m["last_close"]<m["lowest_low_prev20"]:flags.append("confirmed_closed_candle_breakdown_"+tf)
    analysis={"computed_at_utc":NOW,"order_book":ob,"order_book_features":book_features,"recent_executed_trades":executed_trades,"advanced_indicators":advanced,"candlestick_analysis":candle_analysis,"indicators":indicators,"flags":flags,"ml_experimental":ml,
      "forecast_1h":"لا توجد بيانات كافية لتوقع موثوق",
      "forecast_4h":"لا توجد بيانات كافية لتوقع موثوق",
      "forecast_24h":"لا توجد بيانات كافية لتوقع موثوق",
      "forecast_7d":"لا توجد بيانات كافية لتوقع موثوق",
      "reason":"No validated walk-forward calibrated predictive model; indicators are descriptive, not price forecasts.",
      "limitations":["PumpSwap liquidity is a pool reserve valuation","Empty trading intervals are left as gaps","GeckoTerminal and CoinGecko may rate-limit"]}
    errors={k:v["error"] for k,v in market.items() if v["error"]}
    critical=[]
    if not market["ticker"]["data"]:critical.append("ticker")
    reference=series["1h"][-1]["t"]+3600000 if series["1h"] else None
    if reference is None or time.time()*1000-reference>10800000:
        flags.append("missing_or_stale_hourly_candles")
    print(json.dumps({"timestamp":NOW,"flags":flags,"errors":errors,"critical":critical},ensure_ascii=False))
    if critical:
        raise SystemExit("Critical market data unavailable: "+", ".join(critical))
    (ROOT/"data").mkdir(exist_ok=True)
    temporary=latest_path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"raw":data,"analysis":analysis},ensure_ascii=False,indent=2)+"\n")
    os.replace(temporary,latest_path)
    with (ROOT/"data"/"observations.jsonl").open("a") as f:
        f.write(json.dumps({"at":NOW,"market":stamp_pool.MARKET,"pumpswap_ticker":market["ticker"],"dex":data["dex"],"project":data["project"],"macro":data["macro"],"indicators":indicators,"advanced_indicators":advanced,"candlestick_analysis":candle_analysis,"order_book_features":book_features,"recent_executed_trades":executed_trades,"flags":flags},ensure_ascii=False)+"\n")
if __name__=="__main__":main()

