# Contour

`contour.py` draws my GitHub contribution calendar as a topographic map for the
profile README. It's regenerated every day by
[`.github/workflows/contour.yml`](../.github/workflows/contour.yml).

## How to read it

- **Grid:** columns are weeks and rows are weekdays, laid out like GitHub's calendar.
- **Hills:** each day's contributions raise a smooth hill. Contour lines double every
  two lines (½, ~0.7, 1, ~1.4, 2, …); bold lines mark 1, 2, 4, 8 and so on.
- **Spot height (▲):** the busiest day.
- **Italic names:** public repositories, lettered near where their commits fall.
  Private repositories are never named.
- **Rain:** the ASCII glyph shower from nicholasyi.me (`| : ' ; . ! ,`) falls over
  the map, harder or softer with the last seven days: mist for none, drizzle for
  1–4, rain for 5–14 and storms for 15 or more. `( )` ripples splash where those
  seven days sit on the map.
- **Dry spells:** stretches of eight weeks or more with no contributions. With
  `--gap-note`, they're hatched and lettered "Unsurveyed" instead, and the note
  appears in a legend. The profile uses this because my coding in those stretches
  lived on a CMU school account I've since lost access to.

The day counts come from GitHub's contribution calendar, so they match the green
squares on the profile, including private contributions when the profile shows
them. A gentle seeded warp bends the outlines; summit heights aren't changed.

## Run it

Python 3.10 or later; no dependencies. GitHub's GraphQL API needs a token, but a
read-only one is enough (the Action uses its built-in `GITHUB_TOKEN`).

```sh
GITHUB_TOKEN=$(gh auth token) python scripts/contour.py nicholas-yi --since 2023-01-01
python -m unittest discover -s tests
```

This writes `assets/contour-year-{light,dark}.svg` (last 12 months) and, with
`--since`, `assets/contour-all-{light,dark}.svg` (one strip per year). Use
`--save-json` and `--from-json` to snapshot the fetched public data and redraw
it offline, and `--today` to pin the date.

The SVGs animate on their own: contours draw in once, and the shower loops.
GitHub shows README images without hover or scripts, so nothing is interactive.
With reduced motion turned on, they show the finished map with a still scatter
of rain.

The Action makes one GraphQL request per year of history, retries server errors
with backoff and waits out short rate limits. If it fails, it changes nothing
and the next day's run tries again. Its commits are made by `github-actions[bot]`,
so they don't count as my contributions.
