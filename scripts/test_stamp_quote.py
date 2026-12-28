import unittest
from stamp_quote import extract,compare,POOL,MINT
class Quote(unittest.TestCase):
 def test_gecko(self):
  self.assertEqual(extract("geckoterminal",{"data":{"id":"solana_"+POOL,"relationships":{"base_token":{"data":{"id":"solana_"+MINT}}},"attributes":{"base_token_price_usd":"0.001"}}}),.001)
 def test_dex(self):
  self.assertEqual(extract("dexscreener",{"pairs":[{"chainId":"solana","pairAddress":POOL,"baseToken":{"address":MINT},"priceUsd":"0.001"}]}),.001)
 def test_wrong_mint(self):
  with self.assertRaises(ValueError):extract("dexscreener",{"pairs":[{"chainId":"solana","pairAddress":POOL,"baseToken":{"address":"wrong"},"priceUsd":"1"}]})
 def test_agree(self):self.assertEqual(compare({"geckoterminal":{"priceUSD":1},"dexscreener":{"priceUSD":1.02}})["state"],"sources_agree")
 def test_disagree(self):self.assertEqual(compare({"geckoterminal":{"priceUSD":1},"dexscreener":{"priceUSD":1.2}})["state"],"sources_disagree")
 def test_missing(self):self.assertEqual(compare({"geckoterminal":{"priceUSD":1}})["state"],"unavailable")
 def test_nan(self):self.assertEqual(compare({"geckoterminal":{"priceUSD":float('nan')},"dexscreener":{"priceUSD":1}})["state"],"unavailable")
if __name__=="__main__":unittest.main()
