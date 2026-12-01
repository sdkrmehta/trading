from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

_MONTH_NAMES = {
    "JAN": 1,
    "FEB": 2,
    "MAR": 3,
    "APR": 4,
    "MAY": 5,
    "JUN": 6,
    "JUL": 7,
    "AUG": 8,
    "SEP": 9,
    "OCT": 10,
    "NOV": 11,
    "DEC": 12,
}

_DOW_NAMES = {
    "SUN": 0,
    "MON": 1,
    "TUE": 2,
    "WED": 3,
    "THU": 4,
    "FRI": 5,
    "SAT": 6,
}


def _parse_atom(token: str, minimum: int, maximum: int, names: dict[str, int] | None) -> int:
    cleaned = token.strip().upper()
    if names and cleaned in names:
        return names[cleaned]
    try:
        value = int(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid cron token: {token!r}") from exc
    if value < minimum or value > maximum:
        raise ValueError(f"Cron value {value} out of range [{minimum}, {maximum}]")
    return value


def _parse_field(
    field: str,
    minimum: int,
    maximum: int,
    *,
    names: dict[str, int] | None = None,
    wrap_seven_to_zero: bool = False,
) -> tuple[frozenset[int], bool]:
    raw = field.strip()
    if not raw:
        raise ValueError("Empty cron field")

    is_wildcard = raw == "*"
    values: set[int] = set()

    for part in raw.split(","):
        item = part.strip()
        if not item:
            raise ValueError(f"Invalid empty list item in cron field {field!r}")
        if "/" in item:
            base, step_str = item.split("/", 1)
            try:
                step = int(step_str)
            except ValueError as exc:
                raise ValueError(f"Invalid cron step: {step_str!r}") from exc
            if step <= 0:
                raise ValueError(f"Cron step must be positive: {step}")
        else:
            base, step = item, 1

        if base == "*":
            start, end = minimum, maximum
        elif "-" in base:
            start_s, end_s = base.split("-", 1)
            start = _parse_atom(start_s, minimum, maximum, names)
            end = _parse_atom(end_s, minimum, maximum, names)
            if start > end:
                raise ValueError(f"Cron range start {start} exceeds end {end} in {field!r}")
        else:
            single = _parse_atom(base, minimum, maximum, names)
            if "/" in item:
                start, end = single, maximum
            else:
                start, end = single, single

        for val in range(start, end + 1, step):
            values.add(0 if (wrap_seven_to_zero and val == 7) else val)

    return frozenset(values), is_wildcard


def _is_valid_local_wall_time(local_naive: datetime, tz: ZoneInfo) -> datetime | None:
    """Convert naive wall time in tz to UTC, rejecting nonexistent DST gap times."""
    aware = local_naive.replace(tzinfo=tz)
    utc_dt = aware.astimezone(UTC)
    round_trip = utc_dt.astimezone(tz)
    if (
        round_trip.year != local_naive.year
        or round_trip.month != local_naive.month
        or round_trip.day != local_naive.day
        or round_trip.hour != local_naive.hour
        or round_trip.minute != local_naive.minute
    ):
        return None
    return utc_dt


@dataclass(frozen=True, slots=True)
class CronSchedule:
    """Standard 5-field POSIX cron schedule evaluator (minute hour dom month dow)."""

    expression: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days_of_month: frozenset[int]
    months: frozenset[int]
    days_of_week: frozenset[int]
    dom_wildcard: bool
    dow_wildcard: bool

    @classmethod
    def parse(cls, expression: str) -> CronSchedule:
        parts = expression.strip().split()
        if len(parts) != 5:
            raise ValueError(
                "Cron expression must have exactly 5 fields: 'minute hour day month weekday'"
            )
        minutes, _ = _parse_field(parts[0], 0, 59)
        hours, _ = _parse_field(parts[1], 0, 23)
        dom, dom_wild = _parse_field(parts[2], 1, 31)
        months, _ = _parse_field(parts[3], 1, 12, names=_MONTH_NAMES)
        dow, dow_wild = _parse_field(parts[4], 0, 7, names=_DOW_NAMES, wrap_seven_to_zero=True)
        return cls(
            expression=" ".join(parts),
            minutes=minutes,
            hours=hours,
            days_of_month=dom,
            months=months,
            days_of_week=dow,
            dom_wildcard=dom_wild,
            dow_wildcard=dow_wild,
        )

    def _matches_day(self, local_date: datetime) -> bool:
        if local_date.month not in self.months:
            return False
        dom_match = local_date.day in self.days_of_month
        cron_dow = (local_date.weekday() + 1) % 7
        dow_match = cron_dow in self.days_of_week
        if not self.dom_wildcard and not self.dow_wildcard:
            return dom_match or dow_match
        return dom_match and dow_match

    def latest_occurrence(
        self,
        at_utc: datetime,
        tz_name: str = "UTC",
        *,
        max_lookback_days: int = 366,
    ) -> datetime | None:
        """Return the most recent scheduled occurrence <= at_utc in UTC."""
        tz = ZoneInfo(tz_name)
        ref_utc = at_utc if at_utc.tzinfo is not None else at_utc.replace(tzinfo=UTC)
        local_ref = ref_utc.astimezone(tz).replace(second=0, microsecond=0)
        start_day = local_ref.replace(hour=0, minute=0)

        sorted_hours = sorted(self.hours, reverse=True)
        sorted_minutes = sorted(self.minutes, reverse=True)

        for day_offset in range(max_lookback_days + 1):
            day_dt = start_day - timedelta(days=day_offset)
            if not self._matches_day(day_dt):
                continue
            for hour in sorted_hours:
                if day_offset == 0 and hour > local_ref.hour:
                    continue
                for minute in sorted_minutes:
                    if day_offset == 0 and hour == local_ref.hour and minute > local_ref.minute:
                        continue
                    naive = datetime(day_dt.year, day_dt.month, day_dt.day, hour, minute)
                    candidate_utc = _is_valid_local_wall_time(naive, tz)
                    if candidate_utc is not None and candidate_utc <= ref_utc:
                        return candidate_utc
        return None

    def next_occurrence(
        self,
        after_utc: datetime,
        tz_name: str = "UTC",
        *,
        max_lookahead_days: int = 366,
    ) -> datetime | None:
        """Return the earliest scheduled occurrence strictly > after_utc in UTC."""
        tz = ZoneInfo(tz_name)
        ref_utc = after_utc if after_utc.tzinfo is not None else after_utc.replace(tzinfo=UTC)
        local_ref = ref_utc.astimezone(tz).replace(second=0, microsecond=0)
        start_day = local_ref.replace(hour=0, minute=0)

        sorted_hours = sorted(self.hours)
        sorted_minutes = sorted(self.minutes)

        for day_offset in range(max_lookahead_days + 1):
            day_dt = start_day + timedelta(days=day_offset)
            if not self._matches_day(day_dt):
                continue
            for hour in sorted_hours:
                if day_offset == 0 and hour < local_ref.hour:
                    continue
                for minute in sorted_minutes:
                    if day_offset == 0 and hour == local_ref.hour and minute <= local_ref.minute:
                        continue
                    naive = datetime(day_dt.year, day_dt.month, day_dt.day, hour, minute)
                    candidate_utc = _is_valid_local_wall_time(naive, tz)
                    if candidate_utc is not None and candidate_utc > ref_utc:
                        return candidate_utc
        return None
