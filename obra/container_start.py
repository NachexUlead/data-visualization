"""Initialize the bundled Drive catalog and start the container's server."""
import os
import sys
from pathlib import Path

from .drive import index_references
from .storage import read_json, settings


def seed_drive_catalog(config_path, manifest_path):
    try:
        config = settings(config_path)
    except ValueError:
        # Keep configuration errors visible through the API as before.
        return
    if config["source_type"] != "drive_public" or (config["out"] / "inventory.json").exists():
        return
    manifest = read_json(manifest_path)
    if manifest["folder_id"] == config["drive_folder_id"]:
        index_references(config, manifest)


if __name__ == "__main__":
    seed_drive_catalog(os.environ["OBRA_CONFIG"], Path("/app/drive-proeri.json"))
    os.execv(sys.executable, [sys.executable, "-m", "uvicorn", "obra.api:app", "--host", "0.0.0.0", "--port", "8000"])
