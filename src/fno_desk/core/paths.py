"""Where things live on disk."""
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]      # src/fno_desk
ROOT = PACKAGE.parents[1]                          # project folder
WEB = PACKAGE / "web"                              # index.html, settings.html
DATA = ROOT / "data"                               # settings.json (created on first save)
