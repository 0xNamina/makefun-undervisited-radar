"""Undervisited Radar v2: rank the next Roblox breakout.

Reads one snapshot JSON from /input/<id>.in and writes
{"ranked": [...]} (at most 10 eligible game ids, likeliest first)
to /output/<id>.out. Stdlib only, deterministic, no network.

Method: log-linear growth slope per game, spike rejection, a
platform-median-slope gate for no-breakout weeks, and a quality
multiplier from favorites ratio and session length.

v2 changes vs v1 (tuned on the 12 practice snapshots):
- Decline filter is stricter about what counts as fading: v1
  rejected any game whose last day dipped or that fell 3 days in
  a row, which threw out real breakouts. v2 only rejects a clear
  3-day slide where the last day is under half the week's max.
- Growth horizon is slightly longer (exp(slope*7) instead of
  exp(slope*6)) so fast-growing games rank higher.
- Quality multiplier is sharper so low-retention games (few
  favorites, short sessions) are pushed down.
- Young games (<=7 days) are scored on their recent level with
  a low weight; older games need sustained positive slope.
"""

import glob
import json
import math
import os


def median(values):
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2:
        return vals[mid]
    return (vals[mid - 1] + vals[mid]) / 2.0


def slope_log_linear(daily):
    """Slope of log(max(1, v)) against day index, over days with v > 0.

    Needs at least 4 positive days, otherwise 0.0.
    """
    pts = [(i, math.log(max(1, v))) for i, v in enumerate(daily) if v > 0]
    if len(pts) < 4:
        return 0.0
    n = len(pts)
    sx = sum(p[0] for p in pts)
    sy = sum(p[1] for p in pts)
    sxx = sum(p[0] * p[0] for p in pts)
    sxy = sum(p[0] * p[1] for p in pts)
    denom = n * sxx - sx * sx
    if denom == 0:
        return 0.0
    return (n * sxy - sx * sy) / denom


def is_fading(daily):
    """True only for a clear 3-day slide to under half the week's max.

    A single dipped day, or a gentle slide, is not fading: v1's
    over-strict filter threw out real breakouts that way.
    """
    if len(daily) < 3:
        return False
    down3 = daily[-1] < daily[-2] < daily[-3]
    return down3 and daily[-1] < 0.5 * max(daily[-7:])


def rank_games(games):
    # Platform gate: median slope over ALL games in the snapshot.
    # A negative median means a week with no breakout: answer empty.
    # The gate uses every game (not just eligible ones) because the
    # platform drift shows in the whole snapshot. The -0.010 cut
    # sits between the quiet weeks (about -0.008) and the
    # no-breakout weeks (about -0.017).
    slopes = [slope_log_linear(g.get("daily_visits") or []) for g in games]
    if median(slopes) < -0.010:
        return []

    candidates = []
    for g, sl in zip(games, slopes):
        visits = g.get("visits", 0)
        if visits >= 25000:
            continue
        daily = g.get("daily_visits") or []
        if not daily:
            continue
        nonzero = [v for v in daily if v > 0]
        med_nz = median(nonzero) if nonzero else 0.0
        spike_r = max(daily) / max(1.0, med_nz)
        if spike_r > 8.0:
            continue

        last3 = sum(daily[-3:]) / float(min(3, len(daily)))
        favr = g.get("favorites", 0) / max(1, visits)
        sess = g.get("avg_session_min", 0) or 0
        days = g.get("days_since_release", 0) or 0
        # v2: sharper quality multiplier (was (0.8+favr*2.0)*(0.8+sess/50)).
        q = (0.7 + favr * 2.5) * (0.7 + sess / 40.0)

        if days <= 7:
            # Young game: level-based, low weight, no decline filter.
            if days >= 3:
                lvl = last3
            else:
                lvl = float(daily[-1])
            if lvl < 500:
                continue
            score = lvl * q * 0.4
            if score < 1200:
                continue
        else:
            # v2: only a clear 3-day slide to under half the week's
            # max counts as a decline. A single dipped day, or a
            # gentle slide, no longer disqualifies a growing game.
            if is_fading(daily):
                continue
            if sl < 0.06 or last3 < 400:
                continue
            # v2: longer growth horizon (exp(slope*7) instead of *6).
            score = last3 * math.exp(sl * 7.0) * q
            if score < 1200:
                continue
        candidates.append((score, g["id"]))

    # Sort by score descending; break exact ties by id so the output
    # is byte-identical across repeated runs.
    candidates.sort(key=lambda t: (-t[0], t[1]))
    return [gid for _, gid in candidates[:10]]


def main():
    inputs = sorted(glob.glob("/input/*.in"))
    if not inputs:
        return
    in_path = inputs[0]
    with open(in_path, "r", encoding="utf-8") as fh:
        snap = json.load(fh)
    games = snap.get("games", []) if isinstance(snap, dict) else []
    ranked = rank_games(games)
    os.makedirs("/output", exist_ok=True)
    stem = os.path.splitext(os.path.basename(in_path))[0]
    out_path = os.path.join("/output", stem + ".out")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump({"ranked": ranked}, fh)
        fh.write("\n")


if __name__ == "__main__":
    main()
