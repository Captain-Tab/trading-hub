"""按请求声明的休市和提前收盘日推导 Nasdaq 应有的日线。"""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
MAX_SESSIONS = 2520


def close_at(day, early=False):
    local = datetime.combine(date.fromisoformat(day), time(13 if early else 16), NEW_YORK)
    return local.astimezone(timezone.utc).isoformat()


def sessions(request, cutoff, known=None):
    holidays = set(request.get("holidays", []))
    early = set(request.get("earlyCloses", []))
    day = (known or cutoff).astimezone(NEW_YORK).date()
    step = timedelta(days=1 if known else -1)
    while day <= cutoff.date():
        key = day.isoformat()
        if day.weekday() < 5 and key not in holidays:
            close = datetime.fromisoformat(close_at(key, key in early))
            if close < cutoff and (known is None or known < close):
                yield key, close
        day += step
