"""Read only STAMP same-pool quote comparison; not an executable price."""
import argparse,datetime as dt,json,math,os,pathlib,urllib.request
POOL="Bgf45Fjqeobgd5viMX8P8AfhiydRewEFKPd7nmcFNQRb"
MINT="EKtmPPLaCbEEKiwoHHtV7TsRsmPXs5CMGtQtZFSiinsc"
URLS={"geckoterminal":"https://api.geckoterminal.com/api/v2/networks/solana/pools/"+POOL,"dexscreener":"https://api.dexscreener.com/latest/dex/pairs/solana/"+POOL}
def extract(source,payload):
 if source=="geckoterminal":
  d=payload["data"]
  if d["id"]!="solana_"+POOL or d["relationships"]["base_token"]["data"]["id"]!="solana_"+MINT:raise ValueError("pool identity")
  price=float(d["attributes"]["base_token_price_usd"])
 elif source=="dexscreener":
  matches=[d for d in payload["pairs"] if d.get("chainId")=="solana" and d.get("pairAddress")==POOL and d.get("baseToken",{}).get("address")==MINT]
  if len(matches)!=1:raise ValueError("pool identity")
  price=float(matches[0]["priceUsd"])
 else:raise ValueError("source")
 if not math.isfinite(price) or price<=0:raise ValueError("price")
 return price
def compare(rows):
 a=rows.get("geckoterminal",{}).get("priceUSD");b=rows.get("dexscreener",{}).get("priceUSD")
 if not all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in (a,b)):return {"state":"unavailable","deviationPct":None}
 spread=100*abs(a-b)/((a+b)/2)
 return {"state":"sources_agree" if spread<=5 else "sources_disagree","deviationPct":round(spread,4)}
def collect():
 rows={}
 for key,url in URLS.items():
  try:
   req=urllib.request.Request(url,headers={"User-Agent":"TELORITH-STAMP-quote/1","Accept":"application/json"})
   with urllib.request.urlopen(req,timeout=10) as r:raw=r.read(1000001)
   if len(raw)>1000000:raise ValueError("size")
   rows[key]={"priceUSD":extract(key,json.loads(raw)),"retrievedUTC":dt.datetime.now(dt.timezone.utc).isoformat()}
  except Exception as e:rows[key]={"error":type(e).__name__}
 return {"schema":1,"project":"STAMP","at":int(dt.datetime.now(dt.timezone.utc).timestamp()),"pool":POOL,"mint":MINT,"sources":rows,**compare(rows),"note":"Indicative provider snapshots, retrieval timestamp only; not guaranteed executable price or trading signal."}
def main():
 p=argparse.ArgumentParser();p.add_argument("--out",type=pathlib.Path,required=True);path=p.parse_args().out
 data=collect();tmp=path.with_suffix(".tmp");tmp.write_text(json.dumps(data,sort_keys=True,indent=2)+"\n");os.replace(tmp,path);print(json.dumps({"state":data["state"],"deviationPct":data["deviationPct"]}))
if __name__=="__main__":main()
