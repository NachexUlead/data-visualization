from contextlib import contextmanager
from io import BytesIO

from .storage import source_file


@contextmanager
def open_source(c, entry):
    if entry.get("source_type") == "drive_public":
        from .drive import read_image
        data, mime, sha = read_image(c, entry)
        with BytesIO(data) as buffer:
            yield buffer, sha
    else:
        yield source_file(c, entry), entry["sha256"]
