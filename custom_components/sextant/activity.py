"""Cat activity points for the leaderboard (sensor.sextant_cat_activity).

A point is a minute a collar's Shake slot was heard; a minute of its Fall slot (fast) is FAST_WEIGHT
points. Kept in hourly buckets for KEEP_S, so the day and the week are sums of buckets.
"""

import math

FAST_WEIGHT = 4      # David, 2026-12-01: fast counts four times regular moving
BUCKET_S = 3600
KEEP_S = 7 * 86400
MAX_STEP_S = 30.0    # a gap between framed cycles counts this much at most: a collar out of earshot earns nothing
DAY_S, WEEK_S = 86400, 7 * 86400


def add(store, entity, prev_t, now, shake, fall):
    """Credit the time since the last framed cycle (prev_t) at this cycle's weight."""
    weight = FAST_WEIGHT if fall else 1 if shake else 0
    if prev_t is None or not weight:
        return
    dt = min(max(0.0, now - prev_t), MAX_STEP_S)
    if dt <= 0:
        return
    buckets = store.setdefault(entity, {})
    key = str(int(now // BUCKET_S * BUCKET_S))
    buckets[key] = buckets.get(key, 0.0) + weight * dt / 60.0
    for old in [k for k in buckets if float(k) < now - KEEP_S - BUCKET_S]:
        del buckets[old]


def points(store, entity, now, span):
    """Points over the last ``span`` seconds.

    shortcut: whole hourly buckets, so the oldest hour of the window is dropped (up to an hour short);
    use smaller buckets if a close race ever needs it."""
    return sum(v for k, v in (store.get(entity) or {}).items() if float(k) > now - span)


def board(store, names, now, span):
    """[{"entity", "name", "points", "raw"}], most points first (by raw, unrounded), for the given things ({slug: name})."""
    raw = sorted(((points(store, e, now, span), n, e) for e, n in names.items()), key=lambda r: (-r[0], r[1]))
    return [{"entity": e, "name": n, "points": round(p, 1), "raw": p} for p, n, e in raw]


def restore(data):
    """The saved buckets, dropping anything malformed."""
    out = {}
    for entity, buckets in (data or {}).items() if isinstance(data, dict) else ():
        kept = {}
        for k, v in buckets.items() if isinstance(buckets, dict) else ():
            try:
                k, v = str(int(float(k))), float(v)
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(v) and v > 0:
                kept[k] = v
        if kept:
            out[str(entity)] = kept
    return out
