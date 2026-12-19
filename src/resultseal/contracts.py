"""Contract loading: declarative data only, strictly validated."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from resultseal.errors import ContractInvalidError, ParseFailedError
from resultseal.limits import Limits, walk_bounds
from resultseal.models import Contract
from resultseal.safeio import load_json, load_yaml, read_bounded

_JSON_SUFFIXES = {".json"}
_YAML_SUFFIXES = {".yaml", ".yml"}


def load_contract_file(path: Path, limits: Limits) -> Contract:
    """Load and validate a contract from ``.json`` or ``.yaml``."""
    suffix = path.suffix.lower()
    if suffix in _JSON_SUFFIXES:
        doc = _read(path, limits, loader=load_json)
    elif suffix in _YAML_SUFFIXES:
        doc = _read(path, limits, loader=load_yaml)
    else:
        raise ParseFailedError(
            "unsupported contract format", detail=f"extension {suffix!r}"
        )
    return load_contract_data(doc, limits)


def load_contract_data(doc: object, limits: Limits) -> Contract:
    if not isinstance(doc, dict):
        raise ContractInvalidError("contract must be an object")
    walk_bounds(doc, limits)
    return Contract.from_dict(doc)


def _read(
    path: Path, limits: Limits, loader: Callable[[bytes, Limits], object]
) -> object:
    try:
        data = read_bounded(path, limits)
    except OSError as exc:
        raise ParseFailedError(
            "contract file could not be read", detail=str(exc)[:120]
        ) from exc
    return loader(data, limits)
