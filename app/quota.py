"""Independent daily publication slots, opt-in; no catch-up duplicates."""
import datetime as dt
from fractions import Fraction
from zoneinfo import ZoneInfo
import re

QUOTA = re.compile(r"^(\d{4}-\d{2}-\d{2}):(long|short):(\d+)$")
LEGACY = re.compile(r"^(\d{4}-\d{2}-\d{2}):\d+$")

def slots(settings, now):
    zone = ZoneInfo(settings["timezone"])
    day = now.astimezone(zone).date()
    # Distribute over actual elapsed time (DST changes included).
    start = dt.datetime.combine(day, dt.time(settings["start_hour"]), zone).astimezone(dt.timezone.utc)
    end = dt.datetime.combine(day+dt.timedelta(days=1), dt.time(0), zone).astimezone(dt.timezone.utc)
    span = int((end-start).total_seconds())
    planned = sorted((Fraction(i, n), kind, i)
                     for kind, n in (("long",settings["long_frequency"]),("short",settings["short_frequency"]))
                     for i in range(n))
    if span <= 0:
        return []
    return [(f"{day}:{kind}:{i}",start+dt.timedelta(seconds=j*span//len(planned)))
            for j, (_,kind,i) in enumerate(planned)]

def local_slot(slot,campaign):
    return slot.removeprefix(campaign+":") if campaign!="default" else slot

def protected(slot, rows, settings, campaign):
    """Freeze dates with reservations made under a different schedule."""
    target = QUOTA.fullmatch(slot) or LEGACY.fullmatch(slot)
    if not target:
        return False
    for row in rows:
        if row.get("preview"):
            continue
        prior = local_slot(row["slot"],campaign)
        old = QUOTA.fullmatch(prior) or LEGACY.fullmatch(prior)
        if not old or old.group(1)!=target.group(1):
            continue
        if bool(QUOTA.fullmatch(prior)) != bool(QUOTA.fullmatch(slot)):
            return True
        if QUOTA.fullmatch(slot):
            frozen = row["settings"]
            if any(frozen.get(k)!=settings.get(k) for k in
                   ("long_frequency","short_frequency","start_hour","timezone")):
                return True
    return False
