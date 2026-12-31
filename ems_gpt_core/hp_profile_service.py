"""Seasonal heat-pump settings shared by planning and execution."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta
import json
import math

SEASON_KEY = "hp_heating_season"
SEASONS = {"shoulder": "Wiosna / jesień", "winter": "Zima", "summer": "Lato"}
HEAT_MODES = ("Heat+DHW", "Heat only", "Auto(Heat)+DHW", "Auto(Heat)")
DHW_MODE = "DHW only"
COOL_MODE = "Cool+DHW"
DEFAULT_MODE = HEAT_MODES[0]
LEGACY_FIELDS = {
    "temperature_c": "night_heating_threshold_c",
    "hours": "hp_min_heating_hours",
    "min_run_hours": "hp_min_cycle_hours",
    "min_break_hours": "hp_min_cycle_break_hours",
    "max_break_hours": "hp_max_cycle_break_hours",
}
DEFAULTS = {
    "shoulder": (True, "07:00-19:00", "07:00-20:00", 10, DEFAULT_MODE),
    "winter": (False, "00:00-24:00", "", 24, DEFAULT_MODE),
    "summer": (False, "", "", 0, DHW_MODE),
}
COMMON_DEFAULTS = {
    "temperature_c": 10.0, "temperature_from": "19:00",
    "temperature_to": "06:00", "temperature_samples": 3,
    "min_run_hours": 2.0, "min_break_hours": 1.0, "max_break_hours": 3.0,
}


def _minutes(value: str, *, allow_end_of_day: bool = False) -> int:
    if value == "24:00" and allow_end_of_day:
        return 1440
    try:
        clock = time.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"Nieprawidłowa godzina {value!r}. Użyj HH:MM.") from exc
    if len(value) != 5 or clock.minute % 15 or clock.tzinfo:
        raise ValueError(f"Godzina {value!r} musi wypadać na granicy kwadransa.")
    return clock.hour * 60 + clock.minute


def parse_windows(value: str) -> tuple[tuple[int, int], ...]:
    windows = []
    for interval in value.split(",") if value.strip() else ():
        parts = interval.strip().split("-")
        if len(parts) != 2:
            raise ValueError("Podaj okna w formacie HH:MM-HH:MM, oddzielone przecinkami.")
        start, end = _minutes(parts[0]), _minutes(parts[1], allow_end_of_day=True)
        if start == end:
            raise ValueError("Okno musi mieć dodatnią długość. Cała doba to 00:00-24:00.")
        if end < start:
            windows.append((start, 1440))
            if end:
                windows.append((0, end))
        else:
            windows.append((start, end))
    merged = []
    for start, end in sorted(windows):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return tuple(merged)


def hp_value(options: dict, season: str, field: str):
    enabled, windows, extended, hours, mode = DEFAULTS[season]
    defaults = {**COMMON_DEFAULTS, "temperature_enabled": enabled,
                "windows": windows, "extended_windows": extended, "hours": hours, "mode": mode}
    value = 26.0 if season == "summer" and field == "temperature_c" else defaults[field]
    if season == "shoulder" and field in LEGACY_FIELDS:
        value = options.get(LEGACY_FIELDS[field], value)
        if field.endswith("hours"):
            value = math.ceil(float(value) * 4 - 1e-9) / 4
        if field == "max_break_hours":
            value = max(value, hp_value(options, season, "min_break_hours"))
    return options.get(f"hp_{season}_{field}", value)


@dataclass(frozen=True)
class HeatingProfile:
    season: str
    mode: str
    temperature_enabled: bool
    temperature_c: float
    temperature_from: int
    temperature_to: int
    temperature_samples: int
    windows: tuple[tuple[int, int], ...]
    extended_windows: tuple[tuple[int, int], ...]
    hours: float
    min_run_hours: float
    min_break_hours: float
    max_break_hours: float

    @property
    def is_cooling(self) -> bool:
        return self.mode == COOL_MODE

    @property
    def is_continuous_heating(self) -> bool:
        """The configured comfort window covers the entire day, not compressor duty."""
        return (self.mode in HEAT_MODES and self.hours == 24
                and self.windows == ((0, 1440),))

    @property
    def workday_anchor(self) -> int:
        windows = self.extended_windows or self.windows
        if len(windows) > 1 and windows[0][0] == 0 and windows[-1][1] == 1440:
            # Keep a window across midnight in a single optimization day.
            return windows[0][1]
        return 0

    def workday(self, slot_start: datetime):
        return (slot_start - timedelta(minutes=self.workday_anchor)).date()

    def temperature_bounds(self, day):
        midnight = datetime.combine(day, time())
        start = self.temperature_from - (1440 if self.temperature_from > self.temperature_to else 0)
        return (midnight + timedelta(minutes=start),
                midnight + timedelta(minutes=self.temperature_to))

    def key(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))


def heating_profile(options: dict, season: str | None = None) -> HeatingProfile:
    season = season or options.get(SEASON_KEY, "shoulder")
    if season not in SEASONS:
        raise ValueError("Nieznany profil pompy ciepła.")
    value = {field: hp_value(options, season, field) for field in HeatingProfile.__annotations__
             if field != "season"}
    for field in ("temperature_from", "temperature_to"):
        value[field] = _minutes(str(value[field]))
    if value["temperature_from"] == value["temperature_to"]:
        raise ValueError("Okno oceny temperatury musi mieć dodatnią długość.")
    for field in ("windows", "extended_windows"):
        value[field] = parse_windows(str(value[field]))
    for field in ("temperature_c", "hours", "min_run_hours", "min_break_hours", "max_break_hours"):
        value[field] = float(value[field])
    value["temperature_samples"] = int(value["temperature_samples"])
    return HeatingProfile(season=season, **value)


def validate_heating_profile(options: dict, season: str) -> None:
    profile = heating_profile(options, season)
    if profile.max_break_hours < profile.min_break_hours:
        raise ValueError(f"{SEASONS[season]}: maksymalna przerwa jest krótsza od minimalnej.")
    for value in (profile.hours, profile.min_run_hours, profile.min_break_hours, profile.max_break_hours):
        if not (value * 4).is_integer():
            raise ValueError(f"{SEASONS[season]}: czas pracy i przerw ustawiaj co 15 minut.")
    if profile.is_cooling and (season != "summer" or not profile.hours):
        raise ValueError("Cool+DHW wymaga profilu Lato i dodatniej liczby godzin chłodzenia.")
    if (profile.mode != DHW_MODE and profile.hours
            and not (profile.windows or profile.extended_windows)):
        raise ValueError(f"{SEASONS[season]}: ustaw co najmniej jedno okno pracy.")
    if profile.extended_windows and any(
        not any(a <= start and end <= b for a, b in profile.extended_windows)
        for start, end in profile.windows
    ):
        raise ValueError(f"{SEASONS[season]}: okna rozszerzone muszą obejmować okna podstawowe.")


def hp_settings() -> dict:
    settings = {SEASON_KEY: {"type": "select", "options": list(SEASONS),
                             "option_labels": SEASONS, "label": "Aktywny profil",
                             "group": "Pompa ciepła — wybór sezonu"}}
    fields = {
        "mode": ("Tryb HP w oknie pracy", {"type": "select", "options": [*HEAT_MODES, DHW_MODE]}),
        "temperature_enabled": ("Uzależnij ogrzewanie od temperatury", {"type": "boolean"}),
        "temperature_c": ("Temperatura załączenia [°C, poniżej]", {"type": "number", "min": -40, "max": 35}),
        "temperature_from": ("Ocena temperatury od", {"type": "time"}),
        "temperature_to": ("Ocena temperatury do", {"type": "time"}),
        "temperature_samples": ("Minimalna liczba odczytów", {"type": "number", "min": 1, "max": 96, "step": 1}),
        "windows": ("Okna pracy HH:MM-HH:MM, po przecinku", {"type": "text"}),
        "extended_windows": ("Okna w razie niedoboru godzin (opcjonalnie)", {"type": "text"}),
        "hours": ("Minimalne grzanie na dobę [h]", {"type": "number", "min": 0, "max": 24, "step": 0.25}),
        "min_run_hours": ("Minimalny ciągły cykl [h]", {"type": "number", "min": 0.25, "max": 24, "step": 0.25}),
        "min_break_hours": ("Minimalna przerwa [h]", {"type": "number", "min": 0, "max": 24, "step": 0.25}),
        "max_break_hours": ("Maksymalna przerwa w dostępnym oknie [h]", {"type": "number", "min": 0.25, "max": 24, "step": 0.25}),
    }
    for season, label in SEASONS.items():
        for field, (caption, spec) in fields.items():
            if season == "summer":
                if field == "mode":
                    spec = {**spec, "options": [DHW_MODE, COOL_MODE]}
                elif field == "temperature_c":
                    caption = "Temperatura załączenia chłodzenia [°C, powyżej]"
                elif field == "temperature_enabled":
                    caption = "Uzależnij chłodzenie od temperatury"
                elif field == "hours":
                    caption = "Minimalne chłodzenie na dobę [h]"
            settings[f"hp_{season}_{field}"] = {**spec, "label": caption,
                                               "group": f"Pompa ciepła — {label}",
                                               "hp_profile_field": (season, field)}
    return settings


def hp_schedule_details(row: dict) -> dict:
    try:
        details = json.loads(row.get("reason_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return details if isinstance(details, dict) else {}


def temperature_counts(cur, profile: HeatingProfile, days, now, publication=None) -> dict:
    """Use identical measured-temperature qualification in planning and replans."""
    result = {}
    operator = ">" if profile.is_cooling else "<"
    for day in days:
        lower, upper = profile.temperature_bounds(day)
        cur.execute(f"""SELECT COUNT(*) qualifying_now,
          SUM(CASE WHEN COALESCE(actual_temperature_recorded_at,actual_recorded_at)<=%s THEN 1 ELSE 0 END) qualifying_at_publication
          FROM ems_gpt_slots WHERE slot_start>=%s AND slot_start<%s AND slot_start<=%s
            AND actual_temperature_c{operator}%s""",
          (publication or now, lower, upper, now, profile.temperature_c))
        result[day] = cur.fetchone() or {}
    return result
