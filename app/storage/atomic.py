import json
import os
from pathlib import Path
from typing import Any


def read_json(path: Path) -> Any | None:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return None


def write_json(path: Path, data: Any) -> None:
    # Write to a sibling temp file and rename: os.replace is atomic, so a crash
    # mid-write leaves the previous version intact rather than a truncated file.
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
