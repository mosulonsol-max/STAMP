"""Read-only global crypto indicators. Never label volume or market-cap change as cash inflows."""
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
import json
import math
import threading
import time
from urllib.request import Request,urlopen

_CACHE={"at":0,"value":None}
_LOCK=threading.Lock()
def _fetch(url):
 req=Request(url,headers={"Accept":"application/json","User-Agent":"STAMP-MarketFlow/1.0"})
 with urlopen(req,timeout=12) as res:
  raw=res.read(3500000)
  if len(raw)>=3500000:raise ValueError("oversized upstream payload")
  return json.loads(raw)
def market_flow_snapshot():
 now=time.time()
 with _LOCK:
  if _CACHE["value"] is not None and now-_CACHE["at"]<300:return _CACHE["value"]
 # CoinGecko market-wide spot indicators; DefiLlama circulating stablecoin supply history.
 with ThreadPoolExecutor(max_workers=2) as pool:
  global_future=pool.submit(_fetch,"https://api.coingecko.com/api/v3/global")
  chart_future=pool.submit(_fetch,"https://stablecoins.llama.fi/stablecoincharts/all")
  global_data=global_future.result().get("data",{})
  chart=chart_future.result()
 cap=global_data.get("total_market_cap",{}).get("usd")
 volume=global_data.get("total_volume",{}).get("usd")
 if not type(cap) in (int,float) or not type(volume) in (int,float) or not math.isfinite(cap) or not math.isfinite(volume) or cap<=0 or volume<0:raise ValueError("invalid global market values")
 provider_time=global_data.get("updated_at")
 market_observed=None
 if type(provider_time) in (int,float) and 0<provider_time<=now+300:
  market_observed=dt.datetime.fromtimestamp(provider_time,dt.timezone.utc).isoformat()
 points=[]
 for row in chart:
  try:
   if type(row["date"]) not in (int,str):raise ValueError("invalid integer input")
   ts=int(row["date"])
   totals=row["totalCirculatingUSD"]
   supply=sum(x for x in totals.values() if type(x) in (int,float) and math.isfinite(x) and x>0)
   if 0<ts<=now and math.isfinite(supply) and supply>0:points.append({"t":ts,"v":round(supply,2)})
  except (KeyError,ValueError,TypeError,AttributeError):continue
 points=sorted({p["t"]:p for p in points}.values(),key=lambda x:x["t"])
 if not points:raise ValueError("stablecoin supply history unavailable")
 points=points[-370:]
 result={"observed_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"market_observed_at_utc":market_observed,"market_cap_usd":cap,"volume_24h_usd":volume,"stablecoin_supply_usd":points[-1]["v"],"stablecoin_supply_observed_at_utc":dt.datetime.fromtimestamp(points[-1]["t"],dt.timezone.utc).isoformat(),"stablecoin_history":points,"sources":{"market":"CoinGecko","stablecoins":"DefiLlama"},"definitions":{"volume":"Gross traded value, not net inflow","stablecoin_delta":"Change in aggregate circulating USD supply; proxy only","market_cap":"Asset valuation, not available cash"}}
 with _LOCK:_CACHE.update(at=time.time(),value=result)
 return result

def exchange_depth_snapshot(pair):
 try:
  from src.venue_microstructure import book
 except ModuleNotFoundError:
  from venue_microstructure import book

 def measure(venue):
  try:
   depth=book(venue,pair)
   return {"venue":venue,"status":"ok","observed_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),
           **{key:depth[key] for key in ("bid_depth_usdt","ask_depth_usdt","spread_pct","levels")}}
  except (OSError, ValueError, TypeError, KeyError, IndexError):
   return {"venue":venue,"status":"unavailable"}

 # Show independent books, including for assets absent from MEXC. No cross-venue
 # depth sum is formed for symbols with unverified token identity.
 try:
  from src.multi_asset import VENUES, _CATALOG, _CATALOG_LOCK
 except ModuleNotFoundError:
  from multi_asset import VENUES, _CATALOG, _CATALOG_LOCK
 with _CATALOG_LOCK:catalog=_CATALOG["value"]
 available=set(catalog.get("venues",{}).get(pair,VENUES) if catalog else VENUES)
 venues=tuple(v for v in VENUES if v in available)
 if not venues:return {"symbol":pair,"venues":[]}
 with ThreadPoolExecutor(max_workers=len(venues)) as pool:
  return {"symbol":pair,"venues":list(pool.map(measure,venues))}
