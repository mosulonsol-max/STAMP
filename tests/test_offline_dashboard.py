"""Offline dashboard generation and XSS-safe JSON embedding."""
import json,pathlib,sys,tempfile,unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
import build_offline_dashboard as offline
class OfflineTests(unittest.TestCase):
 def test_single_file_contains_safe_embedded_snapshot(self):
  with tempfile.TemporaryDirectory() as d:
   root=pathlib.Path(d);(root/"dashboard").mkdir()
   (root/"dashboard"/"vendor").mkdir()
   (root/"dashboard"/"vendor"/"lightweight-charts-5.0.9.js").write_text((ROOT/"dashboard"/"vendor"/"lightweight-charts-5.0.9.js").read_text())
   for name in ("workspace.html","workspace.css","workspace.js","technical-overlays.js","market-stream.js"):
    (root/"dashboard"/name).write_text((ROOT/"dashboard"/name).read_text())
   with patch.object(offline,"build",return_value={"market":{},"news":{"title":"</script><script>alert(1)</script>"}}):
    result=offline.generate(root)
   text=result.read_text()
   self.assertIn('id="stamp-snapshot"',text)
   self.assertIn('id="market-form"',text)
   self.assertNotIn('</script><script>alert(1)</script>',text)
   self.assertNotIn('src="/assets/workspace.js',text)
   self.assertNotIn('href="/assets/workspace.css',text)
   self.assertNotIn('src="/assets/chart.js',text)
