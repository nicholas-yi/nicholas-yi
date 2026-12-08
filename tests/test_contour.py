import datetime as dt
import json
import math
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import contour  # noqa: E402

D = dt.date
SVG = "{http://www.w3.org/2000/svg}"
TODAY = D(2026, 12, 6)


def collection(days, repos=()):
    return {
        "contributionCalendar": {
            "weeks": [{"contributionDays": [{"date": d, "contributionCount": n} for d, n in days.items()]}]
        },
        "commitContributionsByRepository": [
            {
                "repository": {"name": name, "url": f"https://github.com/x/{name}", "isPrivate": private},
                "contributions": {"nodes": [{"occurredAt": f"{d}T12:00:00Z", "commitCount": n} for d, n in rdays.items()]},
            }
            for name, private, rdays in repos
        ],
    }


def history(days, repos=()):
    return contour.History(
        "octo",
        {D.fromisoformat(d): n for d, n in days.items()},
        [contour.Repo(name, "", {D.fromisoformat(d): n for d, n in rdays.items()}) for name, rdays in repos],
    )


def busy_history():
    return history(
        {"2026-11-13": 11, "2026-11-14": 3, "2026-12-01": 2, "2026-10-02": 1, "2024-12-10": 4},
        [("FlowProof", {"2026-11-13": 9}), ("Updated-RRT", {"2024-12-10": 4})],
    )


class DataTests(unittest.TestCase):
    def test_merge_skips_private_repos_and_sums_commits(self):
        days, repos = {}, {}
        contour.merge_collection(
            collection(
                {"2026-11-01": 3, "2026-11-02": 0},
                [("public", False, {"2026-11-01": 2}), ("secret", True, {"2026-11-01": 1})],
            ),
            days,
            repos,
        )
        contour.merge_collection(collection({}, [("public", False, {"2026-11-01": 1})]), days, repos)
        self.assertEqual(days, {D(2026, 11, 1): 3, D(2026, 11, 2): 0})
        self.assertEqual(list(repos), ["public"])
        self.assertEqual(repos["public"].days, {D(2026, 11, 1): 3})

    def test_fetch_splits_range_into_year_chunks(self):
        calls = []

        def post(url, body, headers):
            variables = json.loads(body)["variables"]
            calls.append((variables["from"], variables["to"]))
            return 200, {}, json.dumps({"data": {"user": {"contributionsCollection": collection({})}}}).encode()

        contour.fetch_history("octo", D(2023, 1, 1), TODAY, "t", post=post)
        self.assertEqual(calls[0][0], "2023-01-01T00:00:00Z")
        self.assertEqual(calls[-1][1], "2026-12-06T23:59:59Z")
        for start, end in calls:
            span = dt.datetime.fromisoformat(end[:-1]) - dt.datetime.fromisoformat(start[:-1])
            self.assertLess(span, dt.timedelta(days=365))
        for (_, end), (start, _) in zip(calls, calls[1:]):
            self.assertEqual(D.fromisoformat(end[:10]) + dt.timedelta(days=1), D.fromisoformat(start[:10]))

    def test_missing_user_is_reported(self):
        def post(url, body, headers):
            return 200, {}, b'{"data": {"user": null}}'

        with self.assertRaisesRegex(RuntimeError, "not found"):
            contour.fetch_history("ghost", D(2026, 1, 1), TODAY, "t", post=post)

    def test_snapshot_round_trip(self):
        h = busy_history()
        again = contour.history_from_json(json.loads(json.dumps(contour.history_to_json(h))))
        self.assertEqual(again.days, h.days)
        self.assertEqual([r.days for r in again.repos], [r.days for r in h.repos])


class GraphqlTests(unittest.TestCase):
    def call(self, responses):
        sleeps = []
        responses = list(responses)

        def post(url, body, headers):
            self.assertEqual(headers["Authorization"], "bearer secret")
            return responses.pop(0)

        result = contour.graphql("q", {}, "secret", post=post, sleep=sleeps.append, now=lambda: 1000.0)
        return result, sleeps

    def test_retries_server_errors_with_backoff(self):
        result, sleeps = self.call([(502, {}, b""), (200, {}, b'{"data": {"user": null}}')])
        self.assertEqual(result, {"user": None})
        self.assertEqual(sleeps, [2])

    def test_waits_for_short_rate_limit_and_gives_up_on_long_one(self):
        _, sleeps = self.call([(403, {"Retry-After": "30"}, b""), (200, {}, b'{"data": {}}')])
        self.assertEqual(sleeps, [30.0])
        with self.assertRaisesRegex(RuntimeError, "rate limit"):
            self.call([(429, {"X-RateLimit-Reset": "4600"}, b"")])

    def test_reports_bad_token_and_graphql_errors(self):
        with self.assertRaisesRegex(RuntimeError, "401"):
            self.call([(401, {}, b"")])
        with self.assertRaisesRegex(RuntimeError, "Could not resolve"):
            self.call([(200, {}, b'{"errors": [{"message": "Could not resolve to a User"}]}')])


class GeometryTests(unittest.TestCase):
    def setUp(self):
        (self.frame,) = contour.year_view(TODAY)

    def test_year_view_matches_github_calendar(self):
        self.assertEqual(self.frame.origin.weekday(), 6)
        self.assertEqual(self.frame.ncols, 53)
        x, y = self.frame.cell(TODAY)
        self.assertLess(x, self.frame.map_x + self.frame.map_w)
        self.assertLess(y, self.frame.bottom)

    def test_atlas_has_one_aligned_strip_per_year(self):
        frames = contour.atlas_view(D(2023, 1, 1), TODAY)
        self.assertEqual([f.first.year for f in frames], [2023, 2024, 2025, 2026])
        self.assertEqual(frames[-1].last, TODAY)
        self.assertTrue(all(a.bottom < b.map_y for a, b in zip(frames, frames[1:])))
        self.assertFalse(frames[1].contains(D(2023, 12, 31)))

    def test_single_hill_gives_one_closed_ring_per_level(self):
        cx, cy = self.frame.cell(D(2026, 6, 10))
        grid = contour.elevation(self.frame, [(cx, cy, 4.0)])
        self.assertAlmostEqual(grid.peak, 4.0, delta=0.1)
        self.assertEqual(grid.values[0], [0.0] * len(grid.values[0]))
        for level in (0.5, 1, 2, 3.5):
            rings = contour.contour_rings(grid, level)
            self.assertEqual(len(rings), 1)
            xs = [x for x, _ in rings[0]]
            self.assertLess(min(xs), cx)
            self.assertGreater(max(xs), cx)
        self.assertEqual(contour.contour_rings(grid, 5), [])

    def test_two_hills_join_low_and_separate_high(self):
        a, b = self.frame.cell(D(2026, 6, 10)), self.frame.cell(D(2026, 7, 1))
        grid = contour.elevation(self.frame, [(*a, 4.0), (*b, 4.0)])
        self.assertEqual(len(contour.contour_rings(grid, 0.5)), 1)
        self.assertEqual(len(contour.contour_rings(grid, 3.5)), 2)

    def test_warp_bends_outlines_but_keeps_summits(self):
        cx, cy = self.frame.cell(D(2026, 6, 10))
        plain = contour.elevation(self.frame, [(cx, cy, 6.0)])
        warped = contour.elevation(self.frame, [(cx, cy, 6.0)], seed="octo")
        self.assertAlmostEqual(warped.peak, plain.peak, delta=0.3)
        self.assertNotEqual(warped.values, plain.values)

    def test_contour_levels_double_every_two_lines(self):
        levels = contour.contour_levels(11)
        self.assertEqual([round(v, 2) for v, _ in levels], [0.5, 0.71, 1, 1.41, 2, 2.83, 4, 5.66, 8])
        self.assertEqual([v for v, bold in levels if bold], [1, 2, 4, 8])
        self.assertEqual(contour.contour_levels(0), [])

    def test_simplify_keeps_a_subset_of_points(self):
        ring = [(10 + 5 * math.cos(t / 20), 10 + 5 * math.sin(t / 20)) for t in range(126)]
        small = contour.simplify(ring, 0.3)
        self.assertLess(len(small), len(ring))
        self.assertTrue(set(small) <= set(ring))


class WeatherTests(unittest.TestCase):
    def test_weather_thresholds(self):
        self.assertEqual(
            [contour.weather(n) for n in (0, 1, 4, 5, 14, 15)],
            ["Mist", "Drizzle", "Drizzle", "Rain", "Rain", "Storms"],
        )

    def test_last_week_counts_today_and_six_days_before(self):
        days = {TODAY: 1, D(2026, 11, 30): 2, D(2026, 11, 29): 4}
        self.assertEqual(contour.last_week_total(days, TODAY), 3)

    def test_dry_spell_needs_eight_weeks(self):
        (frame,) = contour.year_view(TODAY)
        days = {frame.first: 1, frame.first + dt.timedelta(days=55): 1, D(2026, 10, 1): 1}
        spell = contour.dry_spell(frame, days, TODAY)
        self.assertEqual(spell, (frame.first + dt.timedelta(days=56), D(2026, 9, 30)))
        steady = {frame.first + dt.timedelta(days=k): 1 for k in range(0, 400, 50)}
        self.assertIsNone(contour.dry_spell(frame, steady, TODAY))

    def test_spell_text(self):
        self.assertEqual(contour.spell_text(D(2025, 1, 1), D(2025, 12, 31)), "Dry all year")
        self.assertEqual(contour.spell_text(D(2026, 1, 1), D(2026, 9, 30)), "Dry spell, 9 months")
        self.assertEqual(contour.spell_text(D(2026, 1, 1), D(2026, 3, 1)), "Dry spell, 8 weeks")
        self.assertEqual(contour.spell_text(D(2025, 1, 1), D(2025, 12, 31), unsurveyed=True), "Unsurveyed all year")
        self.assertEqual(contour.spell_text(D(2026, 1, 1), D(2026, 9, 30), unsurveyed=True), "Unsurveyed, 9 months")


class RenderTests(unittest.TestCase):
    def render(self, h, frames=None, theme="light"):
        return contour.render(h, frames or contour.year_view(TODAY), TODAY, theme, "Last 12 months")

    def test_svg_is_well_formed_and_described(self):
        svg = self.render(busy_history())
        root = ET.fromstring(svg)
        self.assertEqual(root.get("role"), "img")
        desc = root.find(f"{SVG}desc").text
        self.assertIn("17 contributions on 4 days", desc)
        self.assertIn("Busiest day: 13 Nov 2026 with 11", desc)
        self.assertIn("This week: drizzle, 2 contributions", desc)
        self.assertIn("prefers-reduced-motion:reduce", svg)
        self.assertIn("FlowProof", svg)
        self.assertNotIn("Updated-RRT", svg)
        self.assertIn("Bold contours at 1, 2, 4 and 8 a day", svg)

    def test_rain_only_falls_on_the_last_seven_days(self):
        h = busy_history()
        (frame,) = contour.year_view(TODAY)
        drops = contour.ripples(frame, h.days, TODAY, "s")
        self.assertEqual(len(drops), 3)
        x, _ = frame.cell(D(2026, 12, 1))
        self.assertTrue(all(abs(d[0] - x) <= max(frame.col_w, 10) for d in drops))
        h.days.pop(D(2026, 12, 1))
        svg = self.render(h)
        self.assertNotIn('class="pl"', svg)
        self.assertIn("Mist this week", svg)

    def test_shower_strength_follows_the_weather(self):
        (frame,) = contour.year_view(TODAY)
        counts = [len(contour.shower(frame, sky, "s")) for sky in ("Mist", "Drizzle", "Rain", "Storms")]
        self.assertEqual(counts, sorted(counts))
        self.assertGreater(counts[0], 0)
        drops = contour.shower(frame, "Rain", "s")
        self.assertTrue({glyph for _, _, glyph, _, _ in drops} <= set(contour.RAIN_GLYPHS))
        self.assertTrue(all(frame.map_x <= x <= frame.map_x + frame.map_w for x, *_ in drops))

    def test_reduced_motion_swaps_falling_rain_for_a_still_scatter(self):
        svg = self.render(busy_history())
        self.assertIn(".still{display:inline}.fall{display:none}", svg)
        root = ET.fromstring(svg)
        still = [g for g in root.iter(f"{SVG}g") if g.get("class") == "still"]
        fall = [g for g in root.iter(f"{SVG}g") if g.get("class") == "fall"]
        self.assertEqual(len(still[0]), len(fall[0]))

    def test_atlas_letters_older_repos_and_dry_years(self):
        svg = self.render(busy_history(), contour.atlas_view(D(2023, 1, 1), TODAY))
        ET.fromstring(svg)
        self.assertIn("Updated-RRT", svg)
        self.assertIn("Dry all year", svg)
        for year in ("2023", "2024", "2025", "2026"):
            self.assertIn(f">{year}</text>", svg)

    def test_labels_avoid_each_other_and_stay_on_the_map(self):
        (frame,) = contour.year_view(TODAY)
        repos = [contour.Repo(f"repo-{k}", "", {D(2026, 11, 10 + k): 3}) for k in range(6)]
        boxes = [box for _, box in contour.place_labels([frame], repos, [])]
        self.assertTrue(boxes)
        for k, a in enumerate(boxes):
            self.assertGreaterEqual(a.x, frame.map_x)
            self.assertLessEqual(a.x + a.w, frame.map_x + frame.map_w)
            self.assertFalse(any(a.overlaps(b) for b in boxes[k + 1:]))

    def test_empty_history_renders_a_quiet_map(self):
        svg = self.render(history({}))
        root = ET.fromstring(svg)
        self.assertNotIn('class="c', svg)
        self.assertNotIn("Busiest", svg)
        self.assertIn("Dry spell", svg)
        self.assertIn("0 contributions on 0 days", root.find(f"{SVG}desc").text)

    def test_gap_note_hatches_quiet_stretches_and_explains_them(self):
        note = "my coding then lived on a CMU school account (since lost)"
        frames = contour.atlas_view(D(2023, 1, 1), TODAY)
        svg = contour.render(busy_history(), frames, TODAY, "light", "Since 2023", note)
        root = ET.fromstring(svg)
        self.assertIn("Unsurveyed all year", svg)
        self.assertNotIn("Dry", svg)
        self.assertIn(f"</tspan>: {note}</text>", svg)
        self.assertIn(f"unsurveyed stretches: {note}.", root.find(f"{SVG}desc").text)
        hatched = [r for r in root.iter(f"{SVG}rect") if r.get("fill") == "url(#hatch)"]
        self.assertEqual(len(hatched), 4 + 1)
        full_year = hatched[2]
        self.assertEqual(float(full_year.get("x")), frames[2].map_x)
        self.assertEqual(float(full_year.get("width")), frames[2].map_w)
        plain = ET.fromstring(self.render(busy_history(), frames))
        self.assertEqual(int(root.get("height")), int(plain.get("height")) + 20)

    def test_without_a_gap_note_quiet_stretches_stay_dry_spells(self):
        svg = self.render(busy_history())
        self.assertIn("Dry spell", svg)
        self.assertNotIn("hatch", svg)

    def test_output_is_deterministic_and_themed(self):
        h = busy_history()
        self.assertEqual(self.render(h), self.render(h))
        self.assertIn(contour.THEMES["light"]["paper"], self.render(h, theme="light"))
        self.assertIn(contour.THEMES["dark"]["paper"], self.render(h, theme="dark"))


class CliTests(unittest.TestCase):
    def test_requires_a_token_to_fetch(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": ""}):
            self.assertEqual(contour.main(["octo", "--out", "unused"]), 2)

    def test_renders_both_views_from_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp, "s.json")
            snapshot.write_text(json.dumps(contour.history_to_json(busy_history())))
            with mock.patch("sys.stdout"):
                code = contour.main(["octo", "--since", "2023-01-01", "--today", "2026-12-06",
                                     "--from-json", str(snapshot), "--out", tmp])
            self.assertEqual(code, 0)
            names = sorted(p.name for p in Path(tmp).glob("*.svg"))
            self.assertEqual(names, [f"contour-{v}-{t}.svg" for v in ("all", "year") for t in ("dark", "light")])


if __name__ == "__main__":
    unittest.main()
