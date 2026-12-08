"""Registry of existing works for the temporal selector."""
import os
import re
from pathlib import Path

from .storage import read_json, settings

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")


class Obras:
    def __init__(self, base):
        self.base = Path(base)

    @classmethod
    def from_env(cls):
        base = os.environ.get("OBRA_OBRAS_DIR")
        if base:
            return cls(base)
        try:
            return cls(settings(os.environ.get("OBRA_CONFIG", "config.local.json"))["out"] / "obras")
        except ValueError:
            return cls(Path("data") / "obras")

    def config_path(self, slug):
        if not isinstance(slug, str) or not SLUG.fullmatch(slug):
            raise KeyError(slug)
        folder = self.base / slug
        config = folder / "config.json"
        if not (folder / "obra.json").is_file() or not config.is_file():
            raise KeyError(slug)
        return config

    def list(self):
        items = []
        if self.base.is_dir():
            for folder in sorted(self.base.iterdir()):
                try:
                    config = self.config_path(folder.name)
                    record = read_json(config.parent / "obra.json")
                    items.append({"slug": folder.name, "nombre": record.get("nombre") or folder.name,
                                  "url": f"/obras/{folder.name}/", "created": record.get("creada") or ""})
                except (KeyError, OSError, ValueError):
                    continue
        items.sort(key=lambda record: record["created"], reverse=True)
        for item in items:
            item.pop("created")
        return items
