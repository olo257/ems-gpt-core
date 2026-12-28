"""Load site-specific read-only telemetry mappings from local HA media."""
from __future__ import annotations

import json
import re
from pathlib import Path

ENTITY_KEYS = frozenset({
    'battery_direct',
    'dhw',
    'dhw_power',
    'ev_power',
    'grid',
    'hp_compressor_current',
    'hp_compressor_freq',
    'hp_cool_consumption',
    'hp_cool_energy_consumed',
    'hp_cool_energy_generated',
    'hp_cool_production',
    'hp_dhw_energy_consumed',
    'hp_dhw_energy_generated',
    'hp_dhw_production',
    'hp_flow',
    'hp_heat_consumption',
    'hp_heat_energy_consumed',
    'hp_heat_energy_generated',
    'hp_heat_production',
    'hp_inlet',
    'hp_operations_counter',
    'hp_operations_hours',
    'hp_outlet',
    'load',
    'pv',
    'pv1',
    'pv2',
    'pv_cwu_state',
    'soc',
})
PV_KEYS = frozenset({"today", "tomorrow"})
_ENTITY_ID = re.compile(r"[a-z][a-z0-9_]*\.[a-z0-9_]+")
MAX_BYTES = 65536


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _entity(value):
    if not isinstance(value, str) or not _ENTITY_ID.fullmatch(value):
        raise ValueError("invalid entity identifier")
    return value


def load_entity_mapping(path: Path, garden_entity: str):
    """Fail closed before creating runtime/database clients; never log raw IDs."""
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("file length")
        data = json.loads(raw, object_pairs_hook=_unique_pairs)
        if not isinstance(data, dict) or set(data) != {"schema_version", "entities", "pv_forecast_entities"}:
            raise ValueError("mapping schema")
        if type(data["schema_version"]) is not int or data["schema_version"] != 1:
            raise ValueError("mapping version")
        entities = data["entities"]
        pv = data["pv_forecast_entities"]
        if not isinstance(entities, dict) or set(entities) != ENTITY_KEYS:
            raise ValueError("telemetry keys")
        if not isinstance(pv, dict) or set(pv) != PV_KEYS:
            raise ValueError("PV keys")
        result = {key: _entity(value) for key, value in entities.items()}
        result["outside_temperature"] = _entity(garden_entity)
        forecast = {}
        for key, values in pv.items():
            if not isinstance(values, list) or len(values) != 2:
                raise ValueError("PV forecast pair")
            forecast[key] = tuple(_entity(value) for value in values)
        return result, forecast
    except (OSError, ValueError, TypeError, RecursionError):
        raise RuntimeError("ENTITY_MAP_REQUIRED: provide a valid local entity-map.json before startup") from None
