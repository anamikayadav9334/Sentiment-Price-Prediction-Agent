"""Dated raw cache: data/raw/{YYYY-MM-DD}/{name}.jsonl."""

import json
from collections.abc import Iterable
from datetime import date
from pathlib import Path

from pydantic import BaseModel


def raw_path(data_dir: Path, run_date: date, name: str) -> Path:
    """Path of one cached raw file for a run date."""
    return data_dir / "raw" / run_date.isoformat() / f"{name}.jsonl"


def write_jsonl(path: Path, items: Iterable[BaseModel]) -> int:
    """Write models as JSON lines (atomic replace). Returns the row count."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".jsonl.tmp")
    n = 0
    with tmp.open("w", encoding="utf-8") as f:
        for item in items:
            f.write(item.model_dump_json() + "\n")
            n += 1
    tmp.replace(path)
    return n


def read_jsonl[M: BaseModel](path: Path, model: type[M]) -> list[M]:
    """Read JSON lines back into models."""
    with path.open(encoding="utf-8") as f:
        return [model.model_validate(json.loads(line)) for line in f if line.strip()]
