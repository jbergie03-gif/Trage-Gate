"""Gather everything the Saturday brief reads into one markdown file.

Saturday morning Jonathan wants one message: what the model says about every
game, what Fantasy Guru wrote this week, and how both touch his Yahoo roster
and his FanDuel lineups. The pulls already exist (odds_snapshot.py,
fantasyguru_pull.py, picksheet_build.py); this just runs them in order and
writes the inputs side by side so the summary is written from files, not from
memory.

    python3 weekly_brief.py                      # next slate, all pulls
    python3 weekly_brief.py --no-pull            # re-read what is on disk
    python3 weekly_brief.py --roster ~/memory/<bot>/yahoo-fantasy-team.md
    WEATHER_LOG=<path> python3 weekly_brief.py   # keep the forecast log there

Output: ~/fgdata/brief/<season>-w<week>.md (or --out). Nothing here is a
recommendation; the labels are the reader's job. The model section carries the
same coin-flip / error-bar notes as the pick sheet, and the game-day section
reads ESPN's live depth charts (rerun gameday_check.py on Sunday once the
inactives are out). The Fantasy Guru
section is their text, quoted, so it stays marked as a media claim.
"""
import argparse
import datetime
import glob
import json
import os
import re
import subprocess

import pandas as pd

import fantasyguru_pull as fg
import game_model
import gameday_check
import input_check
import line_shop
import picksheet_build
import weather
import yahoo_roster

HERE = os.path.dirname(os.path.abspath(__file__))
PACIFIC = fg.PACIFIC
YAHOO_CACHE = os.path.join(fg.OUT, "yahoo", "roster.json")


def run(cmd, env=None):
    """Run a pull, keep going when it fails, and say so in the brief."""
    print("$", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=HERE, text=True, capture_output=True,
                       env={**os.environ, **(env or {})})
    tail = (r.stdout + r.stderr).strip().splitlines()[-6:]
    return r.returncode, tail


def pulls(season, week):
    L = ["## Pulls"]
    steps = [
        ["bash", "fetch_data.sh"],
        ["python3", "odds_snapshot.py"],
        ["python3", "fantasyguru_pull.py", "--season", str(season),
         "--week", str(week)],
    ]
    for cmd in steps:
        code, tail = run(cmd)
        L.append(f"- `{' '.join(cmd)}` -> exit {code}")
        L += [f"    {t}" for t in tail]
    return L


def model_section(df, season, week, games=None, stamp=None):
    if games is None:
        games, stamp = picksheet_build.rows(df, season, week)
    L = [f"## Model vs DraftKings ({stamp or 'no DK snapshot'})",
         "", "| Game | Kick | Line | Total | Model pick | Note | Model total | O/U note |",
         "|---|---|---|---|---|---|---|---|"]
    for g in games:
        star = " **x2**" if g.get("devinDouble") else ""
        L.append(f"| {g['away']} @ {g['home']} | {g['kick']} | {g['spread']} | "
                 f"{g['total']} | {g['devin']}{star} | {g['devinNote']} | "
                 f"{g.get('modelTotal', '')} | {g.get('totalNote', '')} |")
    L += ["", "Spread model is scored flat; totals model has no demonstrated "
          "O/U edge (49% historically) — totals are leans, not plays."]
    return L


def shop_section(games, season):
    """Best number per side across the snapshot's books, Pinnacle as the check."""
    try:
        snap, stamp = line_shop.snapshot()
        shares, span = line_shop.key_share(
            pd.read_csv(game_model.GAMES, usecols=["season", "result"]),
            last=season - 1)
        return line_shop.section(games, snap, stamp, shares, span)
    except Exception as e:  # noqa: BLE001 - the brief goes out without it
        return ["## Line shopping", f"- failed: {e!r}"]


def weather_section(season, week, log=True):
    """Kickoff forecasts, logged so the under lean gets graded on forecasts."""
    try:
        rows = weather.pull(season, week)
    except Exception as e:  # noqa: BLE001 - the brief goes out without it
        return ["## Weather at kickoff", f"- forecast pull failed: {e!r}"]
    saved = []
    if log:
        try:
            weather.log(rows)
        except OSError as e:
            saved = ["", f"- forecast log not saved: {e!r}"]
    return weather.section(rows) + saved + ["", "Notes `weather:` lines "
                                    "(`python3 weather.py --notes --no-log`):",
                                    ""] + [f"    {weather.note_line(r)}  <- "
                                           f"{r['match']}" for r in rows]


def check_section(season, week):
    try:
        return ["## Input check (QB assumptions, injuries the model saw)", ""] + \
            input_check.check(season, week, game_model.DATA)
    except Exception as e:  # the brief is still useful without it
        return ["## Input check", f"failed: {e}"]


def gameday_section(season, week, names, roster_path):
    try:
        listed = dict(gameday_check.roster(roster_path))
    except (OSError, UnicodeDecodeError):
        listed = {}
    mine = [(n, listed.get(n, "")) for n in names] or roster_path
    try:
        return gameday_check.check(season, week, mine)
    except Exception as e:  # noqa: BLE001 - ESPN down should not sink the brief
        return ["## Game-day check", f"failed: {e!r}"]


def latest(sub):
    days = sorted(d for d in glob.glob(os.path.join(fg.OUT, sub, "*"))
                  if os.path.isdir(d))
    return days[-1] if days else None


def rankings_section(roster):
    day = latest("rankings")
    L = [f"## Fantasy Guru rankings ({os.path.basename(day) if day else 'none'})"]
    if not day:
        return L
    frames = []
    for path in glob.glob(os.path.join(day, "*.csv")):
        try:
            d = pd.read_csv(path)
        except Exception:
            continue
        d["pos"] = os.path.basename(path)[:-4].upper()
        frames.append(d)
    if not frames:
        return L + ["no readable files"]
    allr = pd.concat(frames, ignore_index=True)
    name_col = next((c for c in allr.columns
                     if c.lower() in ("player", "name")), allr.columns[0])
    rank_col = next((c for c in allr.columns
                     if c.lower() in ("rank", "rk", "#")), None)
    if roster:
        L += ["", "| Roster player | Pos | FG rank |", "|---|---|---|"]
        for name in roster:
            hit = allr[allr[name_col].astype(str).str.contains(
                re.escape(name.split()[-1]), case=False, na=False)
                & allr[name_col].astype(str).str.contains(
                re.escape(name.split()[0][:3]), case=False, na=False)]
            if hit.empty:
                L.append(f"| {name} | – | not ranked |")
            else:
                r = hit.iloc[0]
                L.append(f"| {name} | {r['pos']} | "
                         f"{r[rank_col] if rank_col else '?'} |")
    L += ["", f"full files: {day}"]
    return L


def smash_section():
    day = latest("smash")
    L = [f"## SMASH ({os.path.basename(day) if day else 'none'}) — measured, not applied"]
    if not day:
        return L
    path = os.path.join(day, "matchups.csv")
    if os.path.exists(path):
        d = pd.read_csv(path)
        num = [c for c in d.columns if d[c].dtype != object]
        if num:
            col = num[-1]
            d = d.reindex(d[col].abs().sort_values(ascending=False).index)
            L += ["", "| " + " | ".join(d.columns) + " |",
                  "|" + "---|" * len(d.columns)]
            L += ["| " + " | ".join(str(v) for v in r) + " |"
                  for r in d.head(8).itertuples(index=False)]
    L += ["", f"files: {day}"]
    return L


def articles_section():
    day = latest("articles")
    L = [f"## Fantasy Guru articles ({os.path.basename(day) if day else 'none'})"]
    if not day:
        return L
    for path in sorted(glob.glob(os.path.join(day, "*.txt"))):
        with open(path) as fh:
            title = fh.readline().strip()
            fh.readline()
            body = fh.read()
        L.append(f"- **{title}** — {len(body)} chars — `{path}`")
    L += ["", "Read the start/sit, injury report, cash breakdown, Marlin's "
          "betting column and game scripts in full before writing the brief; "
          "quote them as Fantasy Guru claims (UNV) until checked elsewhere."]
    return L


def default_roster():
    """~/memory/yahoo-fantasy-team.md, else the first ~/memory/*/ copy."""
    flat = os.path.expanduser("~/memory/yahoo-fantasy-team.md")
    nested = sorted(glob.glob(os.path.expanduser("~/memory/*/yahoo-fantasy-team.md")))
    return flat if os.path.exists(flat) or not nested else nested[0]


def roster_names(path):
    if not path or not os.path.exists(path):
        return []
    names = []
    for line in open(path):
        m = re.match(r"\|\s*[A-Z/]+\s*\|\s*([A-Za-z.' -]+?)\s*[(|]", line)
        if m and m.group(1).lower() != "player":
            names.append(m.group(1))
    return names


def roster_section(yahoo_url, roster_path, pull=True):
    """Pull Jonathan's live Yahoo roster; fall back to cached JSON or memory note."""
    err = None
    data = None
    if yahoo_url:
        if pull:
            try:
                data = yahoo_roster.fetch_roster(yahoo_url)
                try:
                    os.makedirs(os.path.dirname(YAHOO_CACHE), exist_ok=True)
                    with open(YAHOO_CACHE, "w") as fh:
                        json.dump(data, fh, indent=2)
                except OSError:
                    pass
            except Exception as e:  # noqa: BLE001 - brief still runs with fallback
                err = str(e)
        elif os.path.exists(YAHOO_CACHE):
            try:
                with open(YAHOO_CACHE) as fh:
                    cached = json.load(fh)
                if cached.get("url") == yahoo_url:
                    data = cached
                else:
                    err = f"cached roster is for {cached.get('url')}, not {yahoo_url}"
            except Exception as e:  # noqa: BLE001
                err = f"cached roster unreadable: {e}"
    if data and data.get("players"):
        lines = yahoo_roster.format_markdown(data).splitlines()
        names = [p["name"] for p in data["players"]]
        return lines, names
    names = roster_names(roster_path)
    lines = ["## Yahoo Fantasy roster"]
    if err:
        lines.append(f"- Live Yahoo pull failed ({err}).")
    if names:
        lines.append(
            f"- Falling back to {roster_path} ({len(names)} players; verify moves with Jonathan)."
        )
    else:
        lines.append(
            "- No live Yahoo roster and no fallback roster file found; ask Jonathan to confirm his roster."
        )
    return lines, names


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--season", type=int)
    ap.add_argument("--week", type=int)
    ap.add_argument("--no-pull", action="store_true")
    ap.add_argument("--yahoo-url",
                    default=os.environ.get("YAHOO_TEAM_URL", yahoo_roster.DEFAULT_URL))
    ap.add_argument("--roster", default=default_roster())
    ap.add_argument("--out")
    a = ap.parse_args()

    df = game_model.build(*game_model.load())
    season, week = a.season, a.week
    if season is None or week is None:
        season, week = game_model.next_slate(df)
    now = datetime.datetime.now(PACIFIC).strftime("%Y-%m-%d %H:%M PT")
    L = [f"# Saturday brief — {season} week {week}", f"built {now}", ""]
    if not a.no_pull:
        L += pulls(season, week) + [""]
        df = game_model.build(*game_model.load())
    games, stamp = picksheet_build.rows(df, season, week, margins=True)
    L += model_section(df, season, week, games, stamp) + [""]
    L += shop_section(games, season) + [""]
    L += weather_section(season, week, log=not a.no_pull) + [""]
    L += check_section(season, week) + [""]
    roster_lines, roster = roster_section(a.yahoo_url, a.roster, pull=not a.no_pull)
    L += gameday_section(season, week, roster, a.roster) + [""]
    L += roster_lines + [""]
    L += rankings_section(roster) + [""]
    L += smash_section() + [""]
    L += articles_section()

    out = a.out or os.path.join(fg.OUT, "brief", f"{season}-w{week:02d}.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as fh:
        fh.write("\n".join(L) + "\n")
    print(out)


if __name__ == "__main__":
    main()
