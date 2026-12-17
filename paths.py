import os
from pathlib import Path

DATA = Path(os.environ.get("ASSET_TRACKER_DATA", Path.home() / ".local" / "share" / "asset-tracker"))
CONFIG = Path(os.environ.get("ASSET_TRACKER_CONFIG", Path.home() / ".config" / "asset-tracker"))
DB = Path(os.environ.get("ASSET_TRACKER_DB", DATA / "assets.db"))
INBOX = Path(os.environ.get("ASSET_TRACKER_INBOX", DATA / "inbox"))
SECRETS = Path(os.environ.get("ASSET_TRACKER_SECRETS", CONFIG / "secrets.env"))
