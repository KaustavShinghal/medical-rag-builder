"""Deterministic, bounded analyses over source-linked observation evidence."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore
from typing import Annotated, Literal, Mapping

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from medrag.config import private_path
from medrag.measurements import sleep_index_phase
from medrag.ocr_search import CONFIRMED_VERIFICATIONS
from medrag.private_io import write_private


ANALYSIS_VERSION = "3"
CONVERSION_VERSION = "mass-and-molar-concentration-v2"
MAX_ROWS = 500
MAX_JOB_BYTES = 2_000_000
WORKER_TIMEOUT = 30
WORKER_MEMORY_BYTES = 1_073_741_824
OPERATORS = {None, "", "=", "=="}
_ANALYSIS_SLOTS = BoundedSemaphore(2)


def _calendar_date(value):
    if type(value) is date or (
        isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value)
    ):
        return value
    raise ValueError("Use a calendar date with explicit year, month and day")


CalendarDate = Annotated[date, BeforeValidator(_calendar_date)]


class Period(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    start: CalendarDate
    end: CalendarDate

    @model_validator(mode="after")
    def ordered(self):
        if self.start > self.end:
            raise ValueError("Period start must be on or before its end")
        return self



# Each factor maps to grams or moles per liter for its own dimension.
_UNITS = {
    "g/L": ("mass_concentration", Decimal("1")),
    "g/dL": ("mass_concentration", Decimal("10")),
    "mg/L": ("mass_concentration", Decimal("0.001")),
    "mg/dL": ("mass_concentration", Decimal("0.01")),
    "ug/L": ("mass_concentration", Decimal("0.000001")),
    "ug/dL": ("mass_concentration", Decimal("0.00001")),
    "ng/L": ("mass_concentration", Decimal("0.000000001")),
    "ng/mL": ("mass_concentration", Decimal("0.000001")),
    "pg/mL": ("mass_concentration", Decimal("0.000000001")),
    "mol/L": ("molar_concentration", Decimal("1")),
    "mmol/L": ("molar_concentration", Decimal("0.001")),
    "umol/L": ("molar_concentration", Decimal("0.000001")),
    "nmol/L": ("molar_concentration", Decimal("0.000000001")),
    "pmol/L": ("molar_concentration", Decimal("0.000000000001")),
}

_GENERAL_LIMITATIONS = [
    "Results depend on the date role, selected evidence, source coverage and extraction verification.",
    "Summaries describe observations in scope. They do not establish causation or treatment efficacy.",
]


_PRINTED_UNITS = {"g/dl": "g/dL", "mg/dl": "mg/dL", "mg/l": "mg/L",
                  "ug/dl": "ug/dL", "ng/ml": "ng/mL", "pg/ml": "pg/mL"}


def _unit(text: str) -> str:
    spelling = text.strip().replace("µ", "u").replace("μ", "u")
    return _PRINTED_UNITS.get(spelling, spelling)


def _convert(value: Decimal, source: str, target: str) -> Decimal:
    if source == target:
        return value
    source_entry = _UNITS.get(source)
    target_entry = _UNITS.get(target)
    if not source_entry or not target_entry or source_entry[0] != target_entry[0]:
        raise ValueError("Incompatible or unregistered unit conversion")
    return value * source_entry[1] / target_entry[1]


def _decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value)
    if len(text) > 100:
        return None
    try:
        parsed = Decimal(text)
    except InvalidOperation:
        return None
    if not parsed.is_finite() or abs(parsed.adjusted()) > 100 or len(parsed.as_tuple().digits) > 40:
        return None
    return parsed


def _date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _interval(item: dict, role: str) -> tuple[date, date] | None:
    candidates = set()
    for entry in item.get("dates", []):
        if entry.get("role") != role:
            continue
        start, end = _date(entry.get("start_date")), _date(entry.get("end_date"))
        if not start or not end or start > end:
            return None
        candidates.add((start, end))
    return next(iter(candidates)) if len(candidates) == 1 else None


def _summary(values) -> dict:
    ordered = sorted(values)
    size = len(ordered)
    if not size:
        return {"count": 0, "min": None, "max": None, "median": None, "mean": None}
    midpoint = size // 2
    median = ordered[midpoint] if size % 2 else (ordered[midpoint - 1] + ordered[midpoint]) / 2
    return {
        "count": size, "min": ordered[0], "max": ordered[-1], "median": median,
        "mean": sum(ordered) / size,
    }


