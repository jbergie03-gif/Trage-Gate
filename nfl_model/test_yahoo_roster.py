"""Unit tests for yahoo_roster.py and weekly_brief.roster_section."""
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

# weekly_brief imports fantasyguru_pull only for OUT/PACIFIC; stub it when
# playwright is not installed in the test environment.
if "fantasyguru_pull" not in sys.modules:
    try:
        import fantasyguru_pull  # noqa: F401
    except ImportError:
        stub = types.ModuleType("fantasyguru_pull")
        stub.OUT = os.path.expanduser("~/fgdata")
        stub.PACIFIC = ZoneInfo("America/Los_Angeles")
        sys.modules["fantasyguru_pull"] = stub

import weekly_brief
import yahoo_roster

SAMPLE_HTML = """<!DOCTYPE html>
<html>
<head><title>Yahoo H2H-Pts 1457907 - Sunday Kickoff Jon | Fantasy Football | Yahoo! Sports</title></head>
<body>
<table id="statTable0" class="ysf-rosterswapper">
  <thead>
    <tr><th></th><th></th><th colspan="2"></th><th></th><th>Fantasy</th><th>Trends</th></tr>
    <tr><th>Pos</th><th>Offense</th><th colspan="2">Action</th><th>Bye</th><th>Fan Pts</th><th>Proj Pts</th><th>% Start</th><th>% Ros</th></tr>
  </thead>
  <tbody>
    <tr>
      <td><span class="pos-label">QB</span></td>
      <td>
        <div class="ysf-player-name">
          <a class="Nowrap name" title="Cam Ward">Cam Ward</a>
          <span class="D-b"><span class="Fz-xxs">Ten - QB</span></span>
        </div>
        <div class="ysf-player-detail"><span class="ysf-game-status">Sun 1:00 pm   vs Was \ue232</span></div>
      </td>
      <td>+</td><td>*</td><td>9</td><td>–</td><td>16.79</td><td>33%</td><td>51%</td>
    </tr>
    <tr>
      <td><span class="pos-label">RB</span></td>
      <td>
        <div class="ysf-player-name">
          <a class="Nowrap name" title="Saquon Barkley">Saquon Barkley</a>
          <span class="ysf-player-status"><span>Q</span></span>
          <span class="D-b"><span class="Fz-xxs">Phi - RB</span></span>
        </div>
        <div class="ysf-player-detail"><span class="ysf-game-status">Sun 4:05 pm @ Ari \ue231</span></div>
      </td>
      <td>+</td><td>*</td><td>10</td><td>–</td><td>10.11</td><td>64%</td><td>99%</td>
    </tr>
    <tr>
      <td><span class="pos-label">IR</span></td>
      <td>
        <div class="ysf-player-name">
          <a class="Nowrap name" title="(Empty)">(Empty)</a>
        </div>
      </td>
      <td></td><td></td><td></td><td></td><td></td><td></td><td></td>
    </tr>
  </tbody>
</table>
<table id="statTable2" class="ysf-rosterswapper">
  <thead>
    <tr><th>Pos</th><th>Defense/Special Teams</th><th colspan="2">Action</th><th>Bye</th><th>Fan Pts</th><th>Proj Pts</th><th>% Start</th><th>% Ros</th></tr>
  </thead>
  <tbody>
    <tr>
      <td><span class="pos-label">DEF</span></td>
      <td>
        <div class="ysf-player-name">
          <a class="Nowrap name" title="Buccaneers">Buccaneers</a>
          <span class="D-b"><span class="Fz-xxs">TB - DEF</span></span>
        </div>
        <div class="ysf-player-detail"><span class="ysf-game-status">Sun 1:00 pm vs LAC \ue230</span></div>
      </td>
      <td>+</td><td>*</td><td>10</td><td>–</td><td>7.86</td><td>48%</td><td>53%</td>
    </tr>
  </tbody>
</table>
</body>
</html>
"""


class TestYahooRoster(unittest.TestCase):
    def test_parse_roster_html(self):
        data = yahoo_roster.parse_roster_html(
            SAMPLE_HTML, url=yahoo_roster.DEFAULT_URL, fetched_at="2026-12-02 11:30 PT"
        )
        self.assertEqual(data["team_name"], "Yahoo H2H-Pts 1457907 - Sunday Kickoff Jon")
        self.assertEqual(len(data["players"]), 3)
        qb, rb, defense = data["players"]
        self.assertEqual(qb["slot"], "QB")
        self.assertEqual(qb["name"], "Cam Ward")
        self.assertEqual(qb["nfl_team"], "TEN")
        self.assertEqual(qb["pos"], "QB")
        self.assertEqual(qb["status"], "")
        self.assertEqual(qb["bye"], "9")
        self.assertEqual(qb["matchup"], "Sun 1:00 pm vs Was")
        self.assertEqual(qb["proj_pts"], "16.79")
        self.assertEqual(qb["pct_start"], "33%")
        self.assertEqual(rb["status"], "Q")
        self.assertEqual(defense["slot"], "DEF")
        self.assertEqual(defense["nfl_team"], "TB")

    def test_private_league_raises(self):
        html = "<html><head><title>Yahoo Fantasy</title></head><body>This league is not viewable by the public.</body></html>"
        with self.assertRaises(yahoo_roster.YahooRosterError) as ctx:
            yahoo_roster.parse_roster_html(html)
        self.assertIn("private", str(ctx.exception).lower())

    def test_format_markdown(self):
        data = yahoo_roster.parse_roster_html(
            SAMPLE_HTML, fetched_at="2026-12-02 11:30 PT"
        )
        md = yahoo_roster.format_markdown(data)
        self.assertIn("Matchup (ET)", md)
        self.assertIn("| QB | Cam Ward | QB | TEN | – | 9 | Sun 1:00 pm vs Was | 16.79 | 33% |", md)
        self.assertIn("| RB | Saquon Barkley | RB | PHI | Q |", md)

    def test_weekly_brief_roster_section_live_and_cache(self):
        data = yahoo_roster.parse_roster_html(
            SAMPLE_HTML, fetched_at="2026-12-02 11:30 PT"
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = os.path.join(tmp, "roster.json")
            with mock.patch.object(weekly_brief, "YAHOO_CACHE", cache_path), \
                 mock.patch.object(yahoo_roster, "fetch_roster", return_value=data):
                lines, names = weekly_brief.roster_section(
                    yahoo_roster.DEFAULT_URL, None, pull=True
                )
                self.assertEqual(names, ["Cam Ward", "Saquon Barkley", "Buccaneers"])
                self.assertTrue(os.path.exists(cache_path))
                self.assertIn("Sunday Kickoff Jon", lines[0])

                # --no-pull reads from cache for the same URL
                lines2, names2 = weekly_brief.roster_section(
                    yahoo_roster.DEFAULT_URL, None, pull=False
                )
                self.assertEqual(names2, names)
                self.assertEqual(lines2, lines)

                # --no-pull does not reuse cache for a different team URL
                other_url = yahoo_roster.team_url("1457907", "1")
                lines3, names3 = weekly_brief.roster_section(
                    other_url, None, pull=False
                )
                self.assertEqual(names3, [])
                self.assertTrue(any("not " + other_url in l for l in lines3))

    def test_weekly_brief_roster_section_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            md_path = os.path.join(tmp, "yahoo-fantasy-team.md")
            with open(md_path, "w") as fh:
                fh.write("| Slot | Player | Team |\n|---|---|\n| QB | Cam Ward | TEN |\n")
            with mock.patch.object(
                yahoo_roster, "fetch_roster",
                side_effect=yahoo_roster.YahooRosterError("HTTP 503"),
            ):
                lines, names = weekly_brief.roster_section(
                    yahoo_roster.DEFAULT_URL, md_path, pull=True
                )
                self.assertEqual(names, ["Cam Ward"])
                self.assertTrue(any("Live Yahoo pull failed" in l for l in lines))
                self.assertTrue(any("Falling back to" in l for l in lines))

    def test_resolve_url_precedence(self):
        env = "https://football.fantasysports.yahoo.com/f1/999/9"
        self.assertEqual(yahoo_roster.resolve_url(env_url=env), env)
        self.assertEqual(
            yahoo_roster.resolve_url(team="1", env_url=env),
            "https://football.fantasysports.yahoo.com/f1/1457907/1",
        )
        self.assertEqual(
            yahoo_roster.resolve_url(league="222", env_url=env),
            "https://football.fantasysports.yahoo.com/f1/222/4",
        )
        self.assertEqual(
            yahoo_roster.resolve_url(url="https://example.com/t", team="1", env_url=env),
            "https://example.com/t",
        )
        self.assertEqual(yahoo_roster.resolve_url(), yahoo_roster.DEFAULT_URL)


if __name__ == "__main__":
    unittest.main()
