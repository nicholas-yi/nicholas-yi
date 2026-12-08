"""Draw a GitHub contribution history as an animated topographic map (SVG).

Each day's contribution count raises the ground at that day's square of the
contribution calendar (columns are weeks, rows are weekdays). The smoothed
terrain is traced with contour lines, the busiest day gets a spot height, the
busiest public repositories are lettered as place names, and an ASCII shower
(the glyph rain from nicholasyi.me) falls harder or softer with the last seven
days of activity, splashing ( ) ripples onto the most recent week.

    GITHUB_TOKEN=... python scripts/contour.py nicholas-yi --since 2023-01-01

The token only needs to read public data; the Actions GITHUB_TOKEN works.
Private repositories are never named. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import random
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

GRAPHQL_URL = "https://api.github.com/graphql"
USER_AGENT = "contour (github.com/nicholas-yi/nicholas-yi)"

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        weeks { contributionDays { date contributionCount } }
      }
      commitContributionsByRepository(maxRepositories: 25) {
        repository { name url isPrivate }
        contributions(first: 100) { nodes { occurredAt commitCount } }
      }
    }
  }
}
"""

THEMES = {
    "light": {
        "paper": "#f8f7f2",
        "ink": "#56634f",
        "muted": "#7d8576",
        "frame": "#cfc9b8",
        "contour": "#b39073",
        "index": "#8a6248",
        "tint": "#8a6248",
        "form": "#c9c1ad",
        "rain": "#3d7bab",
        "glyph": "#344840",
    },
    "dark": {
        "paper": "#24231f",
        "ink": "#c3c8b0",
        "muted": "#979b88",
        "frame": "#4a4840",
        "contour": "#94785f",
        "index": "#d2b18f",
        "tint": "#d2b18f",
        "form": "#45433b",
        "rain": "#7fb4dc",
        "glyph": "#b0b69d",
    },
}

MONO = "Consolas,ui-monospace,SFMono-Regular,Menlo,monospace"
RAIN_GLYPHS = ("|", ":", "'", ";", ".", "!", ",")
SHOWER = {"Mist": 0.25, "Drizzle": 0.5, "Rain": 0.85, "Storms": 1.3}
SERIF = "'Iowan Old Style','Palatino Linotype',Palatino,Georgia,serif"
SANS = "'Avenir Next','Segoe UI',system-ui,-apple-system,sans-serif"


# --------------------------------------------------------------------------- data


@dataclass
class Repo:
    name: str
    url: str
    days: dict[dt.date, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.days.values())


@dataclass
class History:
    login: str
    days: dict[dt.date, int]
    repos: list[Repo]


def merge_collection(collection: dict, days: dict, repos: dict[str, Repo]) -> None:
    """Fold one contributionsCollection payload into ``days`` and public ``repos``."""
    for week in collection["contributionCalendar"]["weeks"]:
        for day in week["contributionDays"]:
            days[dt.date.fromisoformat(day["date"])] = int(day["contributionCount"])
    for entry in collection.get("commitContributionsByRepository") or []:
        repo = entry["repository"]
        if repo.get("isPrivate", True):
            continue
        target = repos.setdefault(repo["name"], Repo(repo["name"], repo["url"]))
        for node in entry["contributions"]["nodes"]:
            date = dt.date.fromisoformat(node["occurredAt"][:10])
            target.days[date] = target.days.get(date, 0) + int(node["commitCount"])


def _post(url: str, body: bytes, headers: dict, timeout: float = 30):
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers or {}), error.read()


def graphql(query, variables, token, post=_post, sleep=time.sleep, now=time.time, attempts=4):
    body = json.dumps({"query": query, "variables": variables}).encode()
    headers = {
        "Authorization": f"bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }
    for attempt in range(attempts):
        last = attempt == attempts - 1
        try:
            status, response_headers, data = post(GRAPHQL_URL, body, headers)
        except OSError as error:
            if last:
                raise RuntimeError(f"Could not reach GitHub: {error}") from error
            sleep(2 ** (attempt + 1))
            continue
        response_headers = {k.lower(): v for k, v in response_headers.items()}
        if status == 200:
            payload = json.loads(data)
            if payload.get("errors"):
                raise RuntimeError(f"GitHub GraphQL error: {payload['errors'][0].get('message')}")
            return payload["data"]
        if status == 401:
            raise RuntimeError("GitHub rejected the token (401). Check GITHUB_TOKEN.")
        if status in (403, 429):
            if "retry-after" in response_headers:
                wait = float(response_headers["retry-after"])
            elif "x-ratelimit-reset" in response_headers:
                wait = max(0.0, float(response_headers["x-ratelimit-reset"]) - now())
            else:
                wait = 60.0
            if last or wait > 120:
                raise RuntimeError(f"GitHub rate limit reached; try again in {math.ceil(wait)} s.")
            sleep(wait)
        elif status >= 500:
            if last:
                break
            sleep(2 ** (attempt + 1))
        else:
            raise RuntimeError(f"GitHub API returned HTTP {status}.")
    raise RuntimeError("GitHub API is unavailable; try again later.")


def fetch_history(login: str, start: dt.date, end: dt.date, token: str, **kwargs) -> History:
    days: dict[dt.date, int] = {}
    repos: dict[str, Repo] = {}
    chunk_start = start
    while chunk_start <= end:
        # contributionsCollection spans at most one year.
        chunk_end = min(chunk_start + dt.timedelta(days=364), end)
        variables = {
            "login": login,
            "from": f"{chunk_start.isoformat()}T00:00:00Z",
            "to": f"{chunk_end.isoformat()}T23:59:59Z",
        }
        data = graphql(QUERY, variables, token, **kwargs)
        if not data.get("user"):
            raise RuntimeError(f"GitHub user {login!r} was not found.")
        merge_collection(data["user"]["contributionsCollection"], days, repos)
        chunk_start = chunk_end + dt.timedelta(days=1)
    return History(login, days, sorted(repos.values(), key=lambda r: -r.total))


def history_to_json(history: History) -> dict:
    return {
        "login": history.login,
        "days": {d.isoformat(): n for d, n in sorted(history.days.items()) if n},
        "repos": [
            {"name": r.name, "url": r.url, "days": {d.isoformat(): n for d, n in sorted(r.days.items())}}
            for r in history.repos
        ],
    }


def history_from_json(data: dict) -> History:
    def parse(days):
        return {dt.date.fromisoformat(d): int(n) for d, n in days.items()}

    repos = [Repo(r["name"], r["url"], parse(r["days"])) for r in data["repos"]]
    return History(data["login"], parse(data["days"]), repos)


# ------------------------------------------------------------------------ weather


def last_week_total(days: dict[dt.date, int], today: dt.date) -> int:
    return sum(days.get(today - dt.timedelta(days=i), 0) for i in range(7))


def weather(total: int) -> str:
    if total == 0:
        return "Mist"
    if total < 5:
        return "Drizzle"
    if total < 15:
        return "Rain"
    return "Storms"


# ------------------------------------------------------------------------ geometry


def week_start(day: dt.date) -> dt.date:
    """The Sunday on or before ``day`` (GitHub's calendar weeks start on Sunday)."""
    return day - dt.timedelta(days=(day.weekday() + 1) % 7)


def year_start(today: dt.date) -> dt.date:
    return week_start(today - dt.timedelta(days=364))


@dataclass(frozen=True)
class Frame:
    """One map strip: columns are weeks from ``origin`` (a Sunday), rows are weekdays."""

    origin: dt.date
    first: dt.date
    last: dt.date
    ncols: int
    map_y: float
    row_h: float
    map_x: float = 24
    map_w: float = 852
    step: float = 3

    @property
    def col_w(self) -> float:
        return self.map_w / self.ncols

    @property
    def map_h(self) -> float:
        return 7 * self.row_h

    @property
    def bottom(self) -> float:
        return self.map_y + self.map_h

    @property
    def sigma(self) -> tuple[float, float]:
        return max(self.col_w * 0.85, 9.0), self.row_h * 0.7

    def cell(self, day: dt.date) -> tuple[float, float]:
        offset = (day - self.origin).days
        return (
            self.map_x + (offset // 7 + 0.5) * self.col_w,
            self.map_y + (offset % 7 + 0.5) * self.row_h,
        )

    def contains(self, day: dt.date) -> bool:
        return self.first <= day <= self.last


def year_view(today: dt.date) -> list[Frame]:
    origin = year_start(today)
    return [Frame(origin, origin, today, (today - origin).days // 7 + 1, map_y=46, row_h=26)]


def atlas_view(since: dt.date, today: dt.date) -> list[Frame]:
    """One strip per calendar year, aligned so the same date sits in the same column."""
    frames = []
    for k, year in enumerate(range(since.year, today.year + 1)):
        first = max(dt.date(year, 1, 1), since)
        last = min(dt.date(year, 12, 31), today)
        frames.append(Frame(week_start(dt.date(year, 1, 1)), first, last, 54, map_y=62 + k * 124, row_h=14))
    return frames


@dataclass
class Grid:
    x0: float
    y0: float
    step: float
    values: list[list[float]]

    @property
    def peak(self) -> float:
        return max((max(row) for row in self.values), default=0.0)


def _warp(seed: str, amplitude: float):
    rng = random.Random(seed)
    waves = [
        (rng.uniform(0.012, 0.035), rng.uniform(0.012, 0.035), rng.uniform(0, math.tau), rng.uniform(0, math.tau))
        for _ in range(3)
    ]

    def shift(x: float, y: float) -> tuple[float, float]:
        dx = sum(math.sin(fx * y + p) for fx, fy, p, q in waves) / len(waves)
        dy = sum(math.sin(fy * x + q) for fx, fy, p, q in waves) / len(waves)
        return amplitude * dx, amplitude * dy

    return shift


def elevation(frame: Frame, points: list[tuple[float, float, float]], seed: str = "") -> Grid:
    """Sum one anisotropic Gaussian hill per point over a gently warped plane.

    The warp only bends hill outlines; each hill's summit keeps its height. The
    outer ring of samples stays at 0 so every contour closes.
    """
    sx, sy = frame.sigma
    pad = 3 * max(sx, sy) + 2 * frame.step
    x0, y0, s = frame.map_x - pad, frame.map_y - pad, frame.step
    nx = int((frame.map_w + 2 * pad) / s) + 1
    ny = int((frame.map_h + 2 * pad) / s) + 1
    values = [[0.0] * nx for _ in range(ny)]
    shift = _warp(seed, 0.3 * min(sx, sy)) if seed else (lambda x, y: (0.0, 0.0))
    reach_x, reach_y = 3 * sx + 6, 3 * sy + 6
    for cx, cy, height in points:
        i0, i1 = max(1, int((cx - reach_x - x0) / s)), min(nx - 2, int((cx + reach_x - x0) / s) + 1)
        j0, j1 = max(1, int((cy - reach_y - y0) / s)), min(ny - 2, int((cy + reach_y - y0) / s) + 1)
        for j in range(j0, j1 + 1):
            y = y0 + j * s
            row = values[j]
            for i in range(i0, i1 + 1):
                x = x0 + i * s
                dx, dy = shift(x, y)
                ux, uy = x + dx - cx, y + dy - cy
                row[i] += height * math.exp(-(ux * ux) / (2 * sx * sx) - (uy * uy) / (2 * sy * sy))
    return Grid(x0, y0, s, values)


def contour_levels(peak: float) -> list[tuple[float, bool]]:
    """Levels at ½, ~0.7, 1, ~1.4, 2 … (each two lines double); whole powers of two are bold."""
    levels = []
    k = 0
    while (level := 2 ** (k / 2 - 1)) < peak:
        levels.append((level, k % 2 == 0 and level >= 1))
        k += 1
    return levels


# Marching squares. Corners: 8 = top-left, 4 = top-right, 2 = bottom-right, 1 = bottom-left.
_SEGMENTS = {
    1: [("L", "B")], 2: [("B", "R")], 3: [("L", "R")], 4: [("T", "R")], 6: [("T", "B")],
    7: [("T", "L")], 8: [("T", "L")], 9: [("T", "B")], 11: [("T", "R")], 12: [("L", "R")],
    13: [("R", "B")], 14: [("B", "L")],
}


def contour_rings(grid: Grid, level: float) -> list[list[tuple[float, float]]]:
    """Closed iso-lines of ``grid`` at ``level``, in pixel coordinates."""
    v = grid.values
    ny, nx = len(v), len(v[0])
    links: dict[tuple, list[tuple]] = {}
    points: dict[tuple, tuple[float, float]] = {}

    def point(key):
        if key not in points:
            kind, i, j = key
            a = v[j][i]
            b = v[j][i + 1] if kind == "h" else v[j + 1][i]
            t = (level - a) / (b - a)
            points[key] = (i + t, j) if kind == "h" else (i, j + t)
        return key

    for j in range(ny - 1):
        top, bottom = v[j], v[j + 1]
        for i in range(nx - 1):
            tl, tr, br, bl = top[i], top[i + 1], bottom[i + 1], bottom[i]
            case = (tl >= level) * 8 | (tr >= level) * 4 | (br >= level) * 2 | (bl >= level)
            if case in (0, 15):
                continue
            edges = {"T": ("h", i, j), "B": ("h", i, j + 1), "L": ("v", i, j), "R": ("v", i + 1, j)}
            if case in (5, 10):
                centre_high = (tl + tr + br + bl) / 4 >= level
                if (case == 5) == centre_high:
                    pairs = [("T", "L"), ("B", "R")]
                else:
                    pairs = [("T", "R"), ("B", "L")]
            else:
                pairs = _SEGMENTS[case]
            for a, b in pairs:
                ka, kb = point(edges[a]), point(edges[b])
                links.setdefault(ka, []).append(kb)
                links.setdefault(kb, []).append(ka)

    rings, seen = [], set()
    for start in links:
        if start in seen:
            continue
        ring, previous, current = [], None, start
        while current not in seen:
            seen.add(current)
            ring.append(points[current])
            nxt = [k for k in links[current] if k != previous and k not in seen]
            if not nxt:
                break
            previous, current = current, nxt[0]
        if len(ring) >= 3:
            rings.append([(grid.x0 + i * grid.step, grid.y0 + j * grid.step) for i, j in ring])
    return rings


def chaikin(ring, iterations=2):
    for _ in range(iterations):
        smoothed = []
        for k, (x1, y1) in enumerate(ring):
            x2, y2 = ring[(k + 1) % len(ring)]
            smoothed += [(0.75 * x1 + 0.25 * x2, 0.75 * y1 + 0.25 * y2), (0.25 * x1 + 0.75 * x2, 0.25 * y1 + 0.75 * y2)]
        ring = smoothed
    return ring


def simplify(ring, tolerance=0.3):
    """Ramer-Douglas-Peucker on a closed ring."""
    if len(ring) < 8:
        return ring
    pts = ring + [ring[0]]
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    far = max(range(len(pts)), key=lambda k: (pts[k][0] - pts[0][0]) ** 2 + (pts[k][1] - pts[0][1]) ** 2)
    keep[far] = True
    stack = [(0, far), (far, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = pts[a], pts[b]
        length = math.hypot(bx - ax, by - ay) or 1e-9
        best, index = 0.0, -1
        for k in range(a + 1, b):
            d = abs((bx - ax) * (ay - pts[k][1]) - (ax - pts[k][0]) * (by - ay)) / length
            if d > best:
                best, index = d, k
        if best > tolerance:
            keep[index] = True
            stack += [(a, index), (index, b)]
    return [p for p, k in zip(pts[:-1], keep[:-1]) if k]


def ring_area(ring) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]))) / 2


def path_data(rings, min_area=5.0) -> str:
    parts = []
    for ring in rings:
        if ring_area(ring) < min_area:
            continue
        ring = simplify(chaikin(ring))
        parts.append("M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in ring) + "Z")
    return "".join(parts)


# ------------------------------------------------------------------------- render


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _date(day: dt.date) -> str:
    return f"{day.day} {day:%b %Y}"


def _list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float

    def overlaps(self, other: "Box", gap: float = 4) -> bool:
        return not (
            self.x + self.w + gap <= other.x or other.x + other.w + gap <= self.x
            or self.y + self.h + gap <= other.y or other.y + other.h + gap <= self.y
        )


def place_labels(frames: list[Frame], repos: list[Repo], taken: list[Box], limit: int = 4):
    """Letter the busiest public repos near their weighted centre, skipping any that won't fit."""
    placed = []
    for repo in repos:
        best_frame, best_days = None, {}
        for frame in frames:
            days = {d: n for d, n in repo.days.items() if frame.contains(d) and n > 0}
            if sum(days.values()) > sum(best_days.values()):
                best_frame, best_days = frame, days
        if not best_days:
            continue
        frame, total = best_frame, sum(best_days.values())
        cx = sum(frame.cell(d)[0] * n for d, n in best_days.items()) / total
        cy = sum(frame.cell(d)[1] * n for d, n in best_days.items()) / total
        w, h = len(repo.name) * 7.2 + 4, 14
        lift = frame.row_h * 0.9 + 6
        side = frame.sigma[0] * 1.6 + w / 2
        for dx, dy in ((-side, 0), (side, 0), (0, -lift), (0, lift), (-side, -lift), (-side, lift)):
            box = Box(cx + dx - w / 2, cy + dy - h / 2, w, h)
            inside = (
                box.x >= frame.map_x + 4 and box.x + box.w <= frame.map_x + frame.map_w - 4
                and box.y >= frame.map_y + 2 and box.y + box.h <= frame.bottom - 2
            )
            if inside and not any(box.overlaps(t) for t in taken):
                taken.append(box)
                placed.append((repo, box))
                break
        if len(placed) == limit:
            break
    return placed


def dry_spell(frame: Frame, days: dict[dt.date, int], today: dt.date) -> tuple[dt.date, dt.date] | None:
    """The longest run of days without contributions inside ``frame``, if it lasts eight weeks or more."""
    best, run_start = None, None
    day, last = frame.first, min(frame.last, today)
    while day <= last + dt.timedelta(days=1):
        quiet = day <= last and days.get(day, 0) == 0
        if quiet and run_start is None:
            run_start = day
        elif not quiet and run_start is not None:
            if best is None or (day - run_start) > (best[1] - best[0]):
                best = (run_start, day)
            run_start = None
        day += dt.timedelta(days=1)
    if best and (best[1] - best[0]).days >= 56:
        return best[0], best[1] - dt.timedelta(days=1)
    return None


def spell_text(start: dt.date, end: dt.date, unsurveyed: bool = False) -> str:
    name = "Unsurveyed" if unsurveyed else "Dry spell"
    length = (end - start).days + 1
    if length >= 360:
        whole_year = (start.month, start.day, end.month, end.day) == (1, 1, 12, 31)
        return ("Unsurveyed all year" if unsurveyed else "Dry all year") if whole_year else f"{name}, over a year"
    if length >= 90:
        return f"{name}, {round(length / 30.44)} months"
    return f"{name}, {length // 7} weeks"


def month_ticks(frame: Frame):
    ticks = []
    month = dt.date(frame.first.year, frame.first.month, 1)
    while month <= frame.last:
        if month > frame.origin:
            ticks.append((month, frame.map_x + ((month - frame.origin).days // 7) * frame.col_w))
        month = dt.date(month.year + (month.month == 12), month.month % 12 + 1, 1)
    return ticks


def ripples(frame: Frame, days: dict[dt.date, int], today: dt.date, seed: str):
    """(x, y, radius, delay) for raindrops landing on the last seven days."""
    rng = random.Random(seed)
    spread = max(frame.col_w, 10)
    drops = []
    for back in range(7):
        day = today - dt.timedelta(days=back)
        count = days.get(day, 0)
        if count <= 0 or not frame.contains(day):
            continue
        cx, cy = frame.cell(day)
        for _ in range(min(1 + count, 8)):
            drops.append((
                cx + rng.uniform(-spread, spread * 0.6),
                cy + rng.uniform(-frame.row_h, frame.row_h) * 0.8,
                rng.uniform(0.35, 0.6) * min(frame.row_h * 1.2, 18),
                rng.uniform(0, 2.6),
            ))
    return drops


def shower(frame: Frame, sky: str, seed: str):
    """(x, still_y, glyph, duration, delay) for glyph raindrops falling across ``frame``."""
    rng = random.Random(f"{seed}:{frame.first}")
    count = round(frame.map_w * frame.map_h / 2600 * SHOWER[sky])
    return [
        (
            frame.map_x + rng.uniform(4, frame.map_w - 4),
            frame.map_y + rng.uniform(10, frame.map_h - 4),
            RAIN_GLYPHS[k % len(RAIN_GLYPHS)],
            rng.uniform(1.1, 1.9),
            -rng.uniform(0, 2),
        )
        for k in range(count)
    ]


def render(
    history: History, frames: list[Frame], today: dt.date, theme: str, span_label: str, gap_note: str | None = None
) -> str:
    """Draw ``frames`` as one SVG. With ``gap_note``, quiet stretches are hatched as "Unsurveyed" and explained."""
    c = THEMES[theme]
    view_days = {d: n for d, n in history.days.items() if n > 0 and any(f.contains(d) for f in frames)}
    total = sum(view_days.values())
    week_total = last_week_total(history.days, today)
    sky = weather(week_total)
    seed = history.login

    grids = [
        elevation(f, [(*f.cell(d), float(n)) for d, n in view_days.items() if f.contains(d)], seed)
        for f in frames
    ]
    levels = contour_levels(max(g.peak for g in grids))
    busiest = max(view_days.items(), key=lambda kv: (kv[1], kv[0])) if view_days else None
    spells = [dry_spell(f, history.days, today) for f in frames]
    legend = bool(gap_note and any(spells))

    mx, mw = frames[0].map_x, frames[0].map_w
    W = 900
    last_bottom = frames[-1].bottom
    H = int(last_bottom + (74 if legend else 54))
    out = []
    add = out.append

    span_text = f"{_date(frames[0].first)} to {_date(today)}"
    summary = f"{_plural(total, 'contribution')} on {_plural(len(view_days), 'day')} from {span_text}."
    if busiest:
        summary += f" Busiest day: {_date(busiest[0])} with {busiest[1]}."
    summary += f" This week: {sky.lower()}, {_plural(week_total, 'contribution')} in the last 7 days."
    if legend:
        summary += f" Hatched, unsurveyed stretches: {gap_note}."
    layout = "one strip per year, " if len(frames) > 1 else ""

    add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'role="img" aria-labelledby="title desc">')
    add(f'<title id="title">{escape(history.login)} quadrangle: GitHub contributions as a topographic map</title>')
    add(f'<desc id="desc">Topographic map of {escape(history.login)}\'s GitHub contribution calendar, {layout}'
        f"with weeks running left to right and weekdays top to bottom. Higher ground means more contributions. "
        f"{escape(summary)}</desc>")
    add(f"""<style>
.c{{fill:none;stroke:{c['contour']};stroke-width:.6;stroke-linejoin:round;stroke-dasharray:1 1;animation:draw 1.3s cubic-bezier(.2,.7,.2,1) backwards}}
.c.i{{stroke:{c['index']};stroke-width:1.1}}
.t{{fill:{c['tint']};fill-opacity:.035;fill-rule:evenodd;animation:fade .9s ease-out backwards}}
.late{{animation:fade .6s ease-out 1.5s backwards}}
.rain{{opacity:{.42 if theme == 'light' else .4};animation:fade 1.2s ease-out .6s backwards}}
.d{{font:600 13px {MONO};fill:{c['glyph']};text-anchor:middle}}
.still{{display:none}}
.pl,.pr{{font:500 13px {MONO};fill:{c['rain']};text-anchor:middle;opacity:.6;animation:2.4s cubic-bezier(.2,.7,.2,1) infinite backwards}}
.pl{{animation-name:pl}}.pr{{animation-name:pr}}
.serif{{font-family:{SERIF}}}
.sans{{font-family:{SANS};font-variant-numeric:tabular-nums}}
.halo{{paint-order:stroke;stroke:{c['paper']};stroke-width:3.5px;stroke-linejoin:round}}
@keyframes draw{{from{{stroke-dashoffset:1}}}}
@keyframes fade{{from{{opacity:0}}}}
@keyframes pl{{0%{{transform:translate(4px,0);opacity:0}}15%{{opacity:.95}}100%{{transform:translate(-6px,0);opacity:0}}}}
@keyframes pr{{0%{{transform:translate(-4px,0);opacity:0}}15%{{opacity:.95}}100%{{transform:translate(6px,0);opacity:0}}}}
{''.join(f'@keyframes f{h}{{0%{{transform:translate(0,-{h + 22}px);opacity:0}}8%,85%{{opacity:1}}100%{{transform:translate(5px,0);opacity:0}}}}' for h in sorted({round(f.map_h) for f in frames}))}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}.still{{display:inline}}.fall{{display:none}}}}
</style>""")
    add(f'<rect width="{W}" height="{H}" fill="{c["paper"]}"/>')
    if legend:
        add(f'<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
            f'<path d="M0,0V6" stroke="{c["frame"]}" stroke-width="1.2"/></pattern></defs>')
    add(f'<text class="serif" x="{mx}" y="30" font-size="16" fill="{c["ink"]}">{escape(history.login)} quadrangle'
        f'<tspan class="sans" font-size="12" fill="{c["muted"]}" dx="12">{escape(span_label)}</tspan></text>')
    add(f'<text class="sans" x="{mx + mw}" y="30" font-size="12" text-anchor="end" fill="{c["muted"]}">'
        f'<tspan fill="{c["rain"] if week_total else c["ink"]}">{sky} this week</tspan>'
        f' ({_plural(week_total, "contribution")} in 7 days)</text>')

    for n, (frame, grid) in enumerate(zip(frames, grids)):
        my, mh = frame.map_y, frame.map_h
        if len(frames) > 1:
            add(f'<text class="serif" x="{mx}" y="{my - 7}" font-size="12.5" fill="{c["ink"]}">{frame.first.year}</text>')
        add(f'<clipPath id="m{n}"><rect x="{mx}" y="{my}" width="{mw}" height="{mh}"/></clipPath>')
        add(f'<g clip-path="url(#m{n})">')
        ticks = month_ticks(frame)
        if legend and spells[n]:
            x1 = frame.cell(spells[n][0])[0] - frame.col_w / 2
            x2 = frame.cell(spells[n][1])[0] + frame.col_w / 2
            if spells[n][0] == frame.first:
                x1 = mx
            if spells[n][1] in (frame.last, today):
                x2 = mx + mw
            add(f'<rect x="{x1:.1f}" y="{my}" width="{x2 - x1:.1f}" height="{mh}" fill="url(#hatch)"/>')
        crosses = "".join(f"M{x - 3:.1f},{my + mh / 2:.1f}h6M{x:.1f},{my + mh / 2 - 3:.1f}v6" for _, x in ticks)
        if crosses:
            add(f'<path d="{crosses}" stroke="{c["frame"]}"/>')
        rings = [(level, index, contour_rings(grid, level)) for level, index in levels]
        for k, (level, index, level_rings) in enumerate(rings):
            d = path_data(level_rings)
            if d:
                add(f'<path class="t" style="animation-delay:{0.5 + 0.08 * k:.2f}s" d="{d}"/>')
        for k, (level, index, level_rings) in enumerate(rings):
            for ring in level_rings:
                d = path_data([ring])
                if d:
                    add(f'<path class="{"c i" if index else "c"}" pathLength="1" '
                        f'style="animation-delay:{0.08 * k:.2f}s" d="{d}"/>')
        drops = shower(frame, sky, seed)
        add('<g class="rain"><g class="fall">')
        for x, _, glyph, duration, delay in drops:
            add(f'<text class="d" x="{x:.1f}" y="{frame.bottom - 3:.1f}" '
                f'style="animation:f{round(frame.map_h)} {duration:.2f}s linear {delay:.2f}s infinite">{escape(glyph)}</text>')
        add('</g><g class="still">')
        for x, y, glyph, _, _ in drops:
            add(f'<text class="d" x="{x:.1f}" y="{y:.1f}">{escape(glyph)}</text>')
        add("</g></g>")
        for x, y, r, delay in ripples(frame, history.days, today, seed):
            style = f'style="animation-delay:{1.6 + delay:.2f}s"'
            add(f'<text class="pl" x="{x - 4:.1f}" y="{y + 4:.1f}" {style}>(</text>'
                f'<text class="pr" x="{x + 4:.1f}" y="{y + 4:.1f}" {style}>)</text>')
        add("</g>")
        add(f'<rect x="{mx}" y="{my}" width="{mw}" height="{mh}" fill="none" stroke="{c["frame"]}"/>')
        ticks_d = "".join(f"M{x:.1f},{my}v4M{x:.1f},{my + mh}v-4" for _, x in ticks)
        if ticks_d:
            add(f'<path d="{ticks_d}" stroke="{c["frame"]}"/>')
        if frame is frames[-1]:
            last_label = -1e9
            full_year = Frame(frame.origin, dt.date(frame.first.year, 1, 1), dt.date(frame.first.year, 12, 31), frame.ncols, my, frame.row_h)
            for month, x in ticks if len(frames) == 1 else month_ticks(full_year):
                if month.month == 1 and len(frames) == 1:
                    label = f"{month:%b} {month.year}"
                else:
                    label = f"{month:%b}"
                if x - last_label < 34 or x > mx + mw - 24:
                    continue
                last_label = x
                add(f'<text class="sans" x="{x + 2:.1f}" y="{my + mh + 16}" font-size="11.5" fill="{c["muted"]}">{label}</text>')

    taken: list[Box] = []
    peak_frame = next((f for f in frames if busiest and f.contains(busiest[0])), None)
    if peak_frame:
        bx, by = peak_frame.cell(busiest[0])
        taken.append(Box(bx - 6, by - 7, 26, 14))
    for frame in frames:
        if frame.contains(today) and week_total:
            x, _ = frame.cell(today)
            taken.append(Box(x - 2.2 * max(frame.col_w, 10), frame.map_y, 3.2 * max(frame.col_w, 10), frame.map_h))
    spell_labels = []
    for frame, spell in zip(frames, spells):
        if spell:
            x1, x2 = frame.cell(spell[0])[0], frame.cell(spell[1])[0]
            text = spell_text(*spell, unsurveyed=legend)
            w = len(text) * 7.4
            if x2 - x1 > w:
                box = Box((x1 + x2) / 2 - w / 2, frame.map_y + frame.map_h / 2 - 7, w, 14)
                taken.append(box)
                spell_labels.append((text, box))
    labels = place_labels(frames, history.repos, taken)
    add('<g class="late">')
    if peak_frame:
        add(f'<path d="M{bx:.1f},{by - 4.5:.1f}l4.5,7.8h-9z" fill="{c["index"]}"/>')
        add(f'<text class="sans halo" x="{bx + 7:.1f}" y="{by + 3.5:.1f}" font-size="11.5" fill="{c["ink"]}">{busiest[1]}</text>')
    for text, box in spell_labels:
        add(f'<text class="serif halo" x="{box.x + box.w / 2:.1f}" y="{box.y + 11:.1f}" font-size="12" font-style="italic" '
            f'letter-spacing="1.6" text-anchor="middle" fill="{c["muted"]}">{text}</text>')
    for repo, box in labels:
        add(f'<text class="serif halo" x="{box.x + box.w / 2:.1f}" y="{box.y + 10:.1f}" font-size="13" '
            f'font-style="italic" letter-spacing=".3" text-anchor="middle" fill="{c["ink"]}">{escape(repo.name)}</text>')
    add("</g>")

    foot = last_bottom + 40
    bold = [f"{level:g}" for level, index in levels if index]
    if bold:
        add(f'<text class="sans" x="{mx}" y="{foot}" font-size="11.5" fill="{c["muted"]}">'
            f'Bold contours at {_list(bold)} a day</text>')
    if busiest:
        add(f'<text class="sans" x="{mx + mw / 2}" y="{foot}" font-size="11.5" text-anchor="middle" fill="{c["muted"]}">'
            f'<tspan fill="{c["index"]}">▲</tspan> Busiest day: {_plural(busiest[1], "contribution")} on {_date(busiest[0])}</text>')
    add(f'<text class="sans" x="{mx + mw}" y="{foot}" font-size="11.5" text-anchor="end" fill="{c["muted"]}">'
        f'Updated {_date(today)}</text>')
    if legend:
        add(f'<rect x="{mx}" y="{foot + 10}" width="16" height="11" fill="url(#hatch)" stroke="{c["frame"]}"/>')
        add(f'<text class="sans" x="{mx + 24}" y="{foot + 20}" font-size="11.5" fill="{c["muted"]}">'
            f'<tspan font-style="italic" fill="{c["ink"]}">Unsurveyed</tspan>: {escape(gap_note)}</text>')
    add("</svg>")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------- cli


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("login")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent / "assets")
    parser.add_argument("--since", type=dt.date.fromisoformat, help="also draw a one-strip-per-year atlas from this date")
    parser.add_argument("--today", type=dt.date.fromisoformat, help="defaults to today's UTC date")
    parser.add_argument("--from-json", type=Path, help="render a saved snapshot instead of calling GitHub")
    parser.add_argument("--save-json", type=Path, help="save the fetched public snapshot")
    parser.add_argument("--gap-note", help="hatch quiet stretches as unsurveyed and explain them with this note")
    args = parser.parse_args(argv)

    today = args.today or dt.datetime.now(dt.timezone.utc).date()
    views = [("year", year_view(today), "Last 12 months")]
    if args.since:
        views.append(("all", atlas_view(args.since, today), f"Since {args.since.year}"))
    if args.from_json:
        history = history_from_json(json.loads(args.from_json.read_text(encoding="utf-8")))
    else:
        token = os.environ.get("GITHUB_TOKEN", "").strip()
        if not token:
            print("Set GITHUB_TOKEN (read-only is enough); GitHub's GraphQL API needs a token.", file=sys.stderr)
            return 2
        start = min(frame.first for _, frames, _ in views for frame in frames)
        try:
            history = fetch_history(args.login, start, today, token)
        except RuntimeError as error:
            print(error, file=sys.stderr)
            return 1
    if args.save_json:
        args.save_json.write_text(json.dumps(history_to_json(history), indent=1) + "\n", encoding="utf-8")

    args.out.mkdir(parents=True, exist_ok=True)
    for name, frames, label in views:
        for theme in THEMES:
            path = args.out / f"contour-{name}-{theme}.svg"
            path.write_text(render(history, frames, today, theme, label, args.gap_note), encoding="utf-8")
            print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
