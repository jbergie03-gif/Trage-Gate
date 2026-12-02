"""Pull a public Yahoo Fantasy Football team roster without login or API keys.

Jonathan's Yahoo league (1457907, team 4, "Sunday Kickoff Jon") has
"Make League Publicly Viewable: Yes", so the team page HTML carries the full
live roster (starters, bench, IR, status badges, bye weeks, matchups, and
Yahoo projected points / % started) on a plain HTTPS GET.

    python3 yahoo_roster.py                       # print Markdown table
    python3 yahoo_roster.py --json                # print JSON
    python3 yahoo_roster.py --out ~/fgdata/yahoo/roster.json --json
    python3 yahoo_roster.py --league 1457907 --team 4

If a league is ever switched to private, Yahoo returns a login wall or a
"not viewable by the public" notice instead of the roster tables; this script
raises YahooRosterError so callers can fall back cleanly.
"""
import argparse
import datetime
import json
import os
import re
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

DEFAULT_LEAGUE_ID = "1457907"
DEFAULT_TEAM_ID = "4"
DEFAULT_URL = (
    f"https://football.fantasysports.yahoo.com/f1/{DEFAULT_LEAGUE_ID}/{DEFAULT_TEAM_ID}"
)
PACIFIC = ZoneInfo("America/Los_Angeles")
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
_PRIVATE_USE_RE = re.compile(r"[\ue000-\uf8ff]")
_WHITESPACE_RE = re.compile(r"\s+")


class YahooRosterError(RuntimeError):
    """Raised when a Yahoo Fantasy roster page cannot be fetched or parsed."""


def team_url(league_id=DEFAULT_LEAGUE_ID, team_id=DEFAULT_TEAM_ID):
    return f"https://football.fantasysports.yahoo.com/f1/{league_id}/{team_id}"


def _clean(text):
    if not text:
        return ""
    text = _PRIVATE_USE_RE.sub("", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def _header_map(table):
    """Map lowercased column headers in the bottom thead row to td indices."""
    thead_rows = table.select("thead tr")
    if not thead_rows:
        return {}
    cols = {}
    idx = 0
    for cell in thead_rows[-1].find_all(["th", "td"]):
        label = _clean(cell.get_text(" ", strip=True)).lower()
        try:
            span = int(cell.get("colspan") or 1)
        except (TypeError, ValueError):
            span = 1
        if label and label not in cols:
            cols[label] = idx
        idx += span
    return cols


def _extract_team_pos(player_cell):
    """Extract (nfl_team, pos) from Yahoo's 'Ten - QB' / 'TB - DEF' subtitle."""
    for span in player_cell.select(".ysf-player-name span.D-b span, .ysf-player-name span.Fz-xxs"):
        text = _clean(span.get_text(" ", strip=True))
        m = re.match(r"^([A-Za-z]{2,4})\s*-\s*([A-Za-z0-9/,]+)$", text)
        if m:
            return m.group(1).upper(), m.group(2).upper()
    return "", ""


def parse_roster_html(html, url=DEFAULT_URL, fetched_at=None):
    """Parse a Yahoo Fantasy Football team page HTML into a structured dict."""
    soup = BeautifulSoup(html, "html.parser")
    title = _clean(soup.title.string) if soup.title and soup.title.string else ""
    team_name = title.split("|")[0].strip() if title else ""

    tables = soup.select("table.ysf-rosterswapper")
    if not tables:
        lower = html.lower()
        if "not viewable by the public" in lower or "not allowed to view" in lower:
            raise YahooRosterError(
                f"League at {url} is private (not publicly viewable)."
            )
        if "login.yahoo.com" in lower or "sign in" in title.lower():
            raise YahooRosterError(
                f"Yahoo redirected {url} to a sign-in wall."
            )
        raise YahooRosterError(
            f"No roster tables (table.ysf-rosterswapper) found at {url}."
        )

    players = []
    for table in tables:
        cols = _header_map(table)
        bye_idx = cols.get("bye")
        fan_idx = cols.get("fan pts")
        proj_idx = cols.get("proj pts")
        start_idx = cols.get("% start")
        ros_idx = cols.get("% ros")

        for tr in table.select("tbody tr"):
            tds = tr.find_all("td")
            if len(tds) < 2:
                continue
            pos_el = tr.select_one("span.pos-label")
            slot = _clean(pos_el.get_text(" ", strip=True)) if pos_el else _clean(
                tds[0].get_text(" ", strip=True)
            )
            if not slot:
                continue

            name_el = tr.select_one(".ysf-player-name a.name, .ysf-player-name a[title]")
            name = _clean(name_el.get_text(" ", strip=True)) if name_el else ""
            if not name or name.lower() == "(empty)":
                continue

            nfl_team, pos = _extract_team_pos(tds[1])
            status_el = tr.select_one(".ysf-player-status")
            status = _clean(status_el.get_text(" ", strip=True)) if status_el else ""

            opp_el = tr.select_one(".ysf-player-detail .ysf-game-status")
            if not opp_el:
                opp_el = tr.select_one(".ysf-player-detail")
            matchup = _clean(opp_el.get_text(" ", strip=True)) if opp_el else ""

            def _cell(i):
                if i is None or i >= len(tds):
                    return ""
                return _clean(tds[i].get_text(" ", strip=True))

            players.append({
                "slot": slot,
                "name": name,
                "pos": pos or slot,
                "nfl_team": nfl_team,
                "status": status,
                "bye": _cell(bye_idx),
                "matchup": matchup,
                "fan_pts": _cell(fan_idx),
                "proj_pts": _cell(proj_idx),
                "pct_start": _cell(start_idx),
                "pct_ros": _cell(ros_idx),
            })

    if not players:
        raise YahooRosterError(f"Roster tables at {url} contained no players.")

    stamp = fetched_at or datetime.datetime.now(PACIFIC).strftime("%Y-%m-%d %H:%M PT")
    return {
        "url": url,
        "team_name": team_name,
        "fetched_at": stamp,
        "players": players,
    }


def fetch_roster(url=DEFAULT_URL, timeout=15):
    """Fetch and parse a public Yahoo Fantasy Football team page."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            final_url = resp.geturl()
            if "login.yahoo.com" in final_url:
                raise YahooRosterError(
                    f"Yahoo redirected {url} to login ({final_url})."
                )
            html = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        raise YahooRosterError(f"HTTP {e.code} fetching {url}: {e.reason}") from e
    except urllib.error.URLError as e:
        raise YahooRosterError(f"Network error fetching {url}: {e.reason}") from e
    return parse_roster_html(html, url=url)


def format_markdown(data):
    """Render a parsed roster dict as a Markdown section for the Saturday brief."""
    title = data.get("team_name") or "Yahoo Fantasy team"
    stamp = data.get("fetched_at") or ""
    url = data.get("url") or DEFAULT_URL
    lines = [
        f"## Yahoo Fantasy roster — {title}",
        f"Pulled live from {url} ({stamp}, FACT).",
        "",
        "| Slot | Player | Pos | NFL | Status | Bye | Matchup (ET) | Yahoo Proj | % Start |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for p in data.get("players", []):
        lines.append(
            f"| {p['slot']} | {p['name']} | {p['pos']} | {p['nfl_team']} | "
            f"{p['status'] or '–'} | {p['bye'] or '–'} | "
            f"{p['matchup'] or '–'} | {p['proj_pts'] or '–'} | "
            f"{p['pct_start'] or '–'} |"
        )
    return "\n".join(lines)


def resolve_url(url=None, league=None, team=None, env_url=None):
    """Resolve target team URL: explicit --url > --league/--team > YAHOO_TEAM_URL > default."""
    if url:
        return url
    if league is not None or team is not None:
        return team_url(league or DEFAULT_LEAGUE_ID, team or DEFAULT_TEAM_ID)
    if env_url:
        return env_url
    return DEFAULT_URL


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url")
    ap.add_argument("--league")
    ap.add_argument("--team")
    ap.add_argument("--timeout", type=int, default=15)
    ap.add_argument("--json", action="store_true", dest="as_json")
    ap.add_argument("--out", help="Write output to this path instead of stdout")
    a = ap.parse_args()

    url = resolve_url(a.url, a.league, a.team, os.environ.get("YAHOO_TEAM_URL"))
    data = fetch_roster(url=url, timeout=a.timeout)
    text = (
        json.dumps(data, indent=2) + "\n"
        if a.as_json
        else format_markdown(data) + "\n"
    )
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w") as fh:
            fh.write(text)
        print(a.out)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
