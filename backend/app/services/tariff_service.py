from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

_FIXED_TZ_RE = re.compile(r"^(?:UTC|GMT)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE)


def _safe_tz(tz_name: str) -> tzinfo:
    raw = (tz_name or "UTC").strip()
    if raw.upper() in ("UTC", "GMT", "Z"):
        return timezone.utc
    m = _FIXED_TZ_RE.match(raw)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        return timezone(timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or "0")) * sign)
    try:
        return ZoneInfo(raw)
    except Exception:
        return timezone.utc


@dataclass
class TouPeriodBreakdown:
    name: str
    label: str
    kwh: float = 0.0
    cost: float = 0.0
    rate: float = 0.0


@dataclass
class TariffCalculationResult:
    total_kwh: float
    total_cost: float
    base_cost: float
    tier_surcharge: float
    currency_symbol: str
    mode: str
    tou_breakdown: list[TouPeriodBreakdown] = field(default_factory=list)
    tier_level: int = 1


def _parse_hhmm_minutes(hhmm: str) -> int:
    parts = hhmm.strip().split(":")
    h = int(parts[0]) % 24
    m = int(parts[1]) if len(parts) > 1 else 0
    return h * 60 + m


def match_tou_rule(local_dt: datetime, tou_rules: list[dict[str, Any]], flat_rate: float) -> tuple[str, str, float]:
    """Match a local datetime against TOU rules (supports midnight wrap-around e.g. 22:00-08:00)."""
    minute_of_day = local_dt.hour * 60 + local_dt.minute
    for rule in tou_rules or []:
        start_m = _parse_hhmm_minutes(str(rule.get("start", "00:00")))
        end_m = _parse_hhmm_minutes(str(rule.get("end", "24:00")))
        rate = float(rule.get("rate", flat_rate))
        name = str(rule.get("name") or "period")
        label = str(rule.get("label") or name)

        if start_m == end_m:
            return name, label, rate
        if start_m < end_m:
            if start_m <= minute_of_day < end_m:
                return name, label, rate
        else:
            # Overnight wrap-around, e.g. 22:00 -> 08:00
            if minute_of_day >= start_m or minute_of_day < end_m:
                return name, label, rate

    return "flat", "平时/标准", float(flat_rate)


def compute_tier_surcharge(
    kwh_in_period: float,
    prior_cumulative_kwh: float,
    tier_rules: dict[str, Any] | None,
) -> tuple[float, int]:
    """Calculate progressive tiered electricity surcharge given cumulative kWh before this period."""
    if not tier_rules or not isinstance(tier_rules.get("tiers"), list) or kwh_in_period <= 0:
        return 0.0, 1

    tiers = tier_rules["tiers"]
    remaining = max(0.0, kwh_in_period)
    cursor = max(0.0, prior_cumulative_kwh)
    surcharge = 0.0
    reached_level = 1

    for idx, tier in enumerate(tiers, start=1):
        upto = tier.get("upto_kwh")
        extra_rate = float(tier.get("extra_rate") or 0.0)
        if upto is None:
            surcharge += remaining * extra_rate
            if remaining > 0:
                reached_level = idx
            remaining = 0.0
            break

        upto_f = float(upto)
        if cursor >= upto_f:
            reached_level = idx + 1
            continue

        capacity = upto_f - cursor
        used = min(remaining, capacity)
        surcharge += used * extra_rate
        cursor += used
        remaining -= used
        if used > 0:
            reached_level = idx
        if remaining <= 1e-9:
            break

    return surcharge, min(reached_level, max(1, len(tiers)))


def calculate_tariff_cost(
    hourly_buckets: list[tuple[datetime, float]],
    mode: str,
    flat_rate: float,
    tou_rules: list[dict[str, Any]] | None,
    tier_rules: dict[str, Any] | None,
    currency_symbol: str = "¥",
    tz_name: str = "Asia/Shanghai",
    prior_cumulative_kwh: float = 0.0,
) -> TariffCalculationResult:
    """Compute detailed electricity cost from (timestamp, kwh) intervals."""
    tz = _safe_tz(tz_name)

    total_kwh = 0.0
    base_cost = 0.0
    breakdown_map: dict[str, TouPeriodBreakdown] = {}

    use_tou = mode in ("tou", "tou_tiered") and bool(tou_rules)
    use_tier = mode in ("tiered", "tou_tiered") and bool(tier_rules and tier_rules.get("tiers"))

    for ts, kwh in hourly_buckets:
        if kwh <= 0:
            continue
        total_kwh += kwh
        local_dt = ts.astimezone(tz)
        if use_tou:
            name, label, rate = match_tou_rule(local_dt, tou_rules or [], flat_rate)
        else:
            name, label, rate = "flat", "标准电价", float(flat_rate)

        c = kwh * rate
        base_cost += c
        if name not in breakdown_map:
            breakdown_map[name] = TouPeriodBreakdown(name=name, label=label, rate=rate)
        breakdown_map[name].kwh += kwh
        breakdown_map[name].cost += c

    tier_surcharge = 0.0
    tier_level = 1
    if use_tier:
        tier_surcharge, tier_level = compute_tier_surcharge(
            total_kwh, prior_cumulative_kwh, tier_rules
        )

    total_cost = base_cost + tier_surcharge
    breakdown_list = [
        TouPeriodBreakdown(
            name=b.name,
            label=b.label,
            kwh=round(b.kwh, 4),
            cost=round(b.cost, 4),
            rate=b.rate,
        )
        for b in breakdown_map.values()
    ]

    return TariffCalculationResult(
        total_kwh=round(total_kwh, 4),
        total_cost=round(total_cost, 4),
        base_cost=round(base_cost, 4),
        tier_surcharge=round(tier_surcharge, 4),
        currency_symbol=currency_symbol,
        mode=mode,
        tou_breakdown=breakdown_list,
        tier_level=tier_level,
    )
