"""Bundle the same workspace and archived research for offline use."""
import json
from pathlib import Path

from private_dashboard import build, workspace_archive

ROOT = Path(__file__).resolve().parents[1]


def generate(root=ROOT):
    dashboard = root / "dashboard"
    page = (dashboard / "workspace.html").read_text(encoding="utf-8")
    archive = workspace_archive(build(include_quote=False))
    payload = json.dumps(archive, allow_nan=False, separators=(",", ":"))
    payload = payload.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    page = page.replace("</body>", '<template id="stamp-snapshot">' + payload + "</template></body>")
    page = page.replace('<link rel="stylesheet" href="/assets/workspace.css">',
                        "<style>" + (dashboard / "workspace.css").read_text(encoding="utf-8") + "</style>")
    for url, file in (("chart.js", "vendor/lightweight-charts-5.0.9.js"), ("technical-overlays.js", "technical-overlays.js"), ("market-stream.js", "market-stream.js"), ("workspace.js", "workspace.js")):
        script = (dashboard / file).read_text(encoding="utf-8")
        # Run after the template and the rest of the DOM are present.
        page = page.replace(f'<script src="/assets/{url}" defer></script>', "")
        page = page.replace("</body>", "<script>" + script + "</script></body>")
    destination = dashboard / "private-offline.html"
    destination.write_text(page, encoding="utf-8")
    return destination


if __name__ == "__main__":
    print(generate())
