"""Pull Jonathan's ESPN Pick'em card for a week and file it for the standings.

His entry ("The Champ is Here") is public on ESPN's gambit API, so no login is
needed. Each pick becomes [game, "TEAM +x.x", double] at ESPN Pick'em's line
(the proposition's `spread` is the home team's number). ESPN has no doubles,
so they come only from Jonathan: --doubles TEAM,TEAM or --doubles none.

It is the fallback for picks he did not make on gridironmath.com. With no
site card for the week it files his whole ESPN card (doubles required). With a
site card it files only the games that card has no pick for (the site locks a
game at kickoff, and ESPN does too, so this is his ESPN pick when the game
started); those are singles unless he names a double. It never touches a week
already in the records file. Each pick's ESPN result (CORRECT/INCORRECT) is
checked against our own grade of the ESPN final at that line, and a pick saved
after its game locked is rejected; any problem stops the filing.

Run: python3 espn_pickem.py --week W                      # show the card + check
     python3 espn_pickem.py --week W --doubles DAL,WAS    # file it
     python3 espn_pickem.py --week W --file               # file a site-card week's gaps
"""
import argparse
import datetime
import json
import os
import sys
import zoneinfo

from standings_build import ALIAS, CARDS_URL, HERE, fetch_json, finals, grade

PACIFIC = zoneinfo.ZoneInfo("America/Los_Angeles")
API = "https://gambit-api.fantasy.espn.com/apis/v1/challenges/nfl-pickem-{season}"
ENTRY = "3716eb60-9466-11f1-b50d-3973606716ee"
LINES = "ESPN Pick'em's lines"


def team(abbrev):
    return ALIAS.get(abbrev, abbrev)


def espn_card(season, week, entry=ENTRY):
    """[(game, side, espn_result, status, saved_after_lock)] for the week, in ESPN's game order."""
    base = API.format(season=season)
    props = fetch_json(f"{base}?scoringPeriodId={week}")["propositions"]
    picks = {p["propositionId"]: dict(p["outcomesPicked"][0], saved=p["lastUpdateInfo"]["date"])
             for p in fetch_json(f"{base}/entries/{entry}")["picks"] if p["outcomesPicked"]}
    out = []
    for p in sorted(props, key=lambda p: (p["date"], p["displayOrder"])):
        if p.get("scoringPeriodId") != week or p["id"] not in picks:
            continue
        side = {o["subType"]: team(o["abbrev"]) for o in p["possibleOutcomes"]}
        pick = picks[p["id"]]
        mine = next(o for o in p["possibleOutcomes"] if o["id"] == pick["outcomeId"])
        home_line = float(p["spread"])
        num = home_line if mine["subType"] == "HOME" else -home_line
        out.append((f"{side['AWAY']}@{side['HOME']}", f"{team(mine['abbrev'])} {num:+.1f}",
                    pick.get("result"), p["status"], pick["saved"] > p["lockDate"]))
    return out


def games_left(season, week):
    """Games of the week ESPN has not finished; nothing is filed until there are none."""
    props = fetch_json(f"{API.format(season=season)}?scoringPeriodId={week}")["propositions"]
    return ["@".join(team(o["abbrev"]) for o in sorted(p["possibleOutcomes"], key=lambda o: o["subType"]))
            for p in props if p.get("scoringPeriodId") == week and p["status"] not in ("COMPLETE", "PUSH")]


def check(card, scores):
    """Lines that disagree with ESPN's own CORRECT/INCORRECT, or are not final."""
    want = {"W": "CORRECT", "L": "INCORRECT"}
    bad = []
    for game, side, result, status, late in card:
        res = grade(game, side, scores.get(game))
        if late:
            bad.append(f"{game}: pick saved after kickoff")
        elif res is None or status not in ("COMPLETE", "PUSH"):
            bad.append(f"{game}: not final")
        elif want.get(res, "PUSH") != result:
            bad.append(f"{game}: we grade {side} {res}, ESPN says {result}")
    return bad


def dump(filed):
    """The records file's own layout: one line per week header, three picks per line."""
    weeks = []
    for week in sorted(filed, key=int):
        d = filed[week]
        head = json.dumps({k: v for k, v in d.items() if k != "picks"}, ensure_ascii=False)[:-1]
        rows = [", ".join(json.dumps(p) for p in d["picks"][i:i + 3])
                for i in range(0, len(d["picks"]), 3)]
        weeks.append(f'  "{week}": {head}, "picks": [\n    ' + ",\n    ".join(rows) + "]}")
    return "{\n" + ",\n".join(weeks) + "\n}\n"


def site_games(season, week, cards_src):
    """Games Jonathan picked on gridironmath.com for the week (any card revision)."""
    devin = fetch_json(os.path.join(HERE, "records", f"devin_cards_{season}.json"))
    slates = set(devin.get(str(week), {}).get("slates", []))
    return {p["game"] for r in fetch_json(cards_src)["cards"]
            if r["who"] == "jonathan" and r["slate"] in slates
            for p in r["picks"] if p.get("side")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--week", type=int, required=True)
    ap.add_argument("--doubles", help="TEAM,TEAM as Jonathan named them, or 'none'; files the week")
    ap.add_argument("--note", default="", help="where/when he named the doubles, for the record's source")
    ap.add_argument("--file", action="store_true", help="write the record (implied by --doubles)")
    ap.add_argument("--cards", default=CARDS_URL)
    a = ap.parse_args()

    card = espn_card(a.season, a.week)
    if not card:
        sys.exit(f"No ESPN picks for Week {a.week}.")
    wins = sum(c[2] == "CORRECT" for c in card)
    site = site_games(a.season, a.week, a.cards)
    for game, side, result, *_ in card:
        print(f"{game:9} {side:10} {result}" + ("   (on his site card)" if game in site else ""))
    print(f"Week {a.week} on ESPN: {wins}-{len(card) - wins}")
    if site:
        card = [c for c in card if c[0] not in site]
        print(f"Site card covers {len(site)} games; {len(card)} ESPN pick(s) fill the rest.")
        if not card:
            print("Nothing to file.")
            return
    if left := games_left(a.season, a.week):
        sys.exit(f"Not filed: {len(left)} game(s) still to play ({', '.join(left)}); "
                 "he can still pick those on either site, so rerun once the week is over.")
    if bad := check(card, finals(a.season, a.week)):
        sys.exit("Not filed:\n  " + "\n  ".join(bad))
    if a.doubles is None and not site:
        print("Not filed: ask Jonathan for his doubles, then rerun with --doubles TEAM,TEAM (or none).")
        return
    if a.doubles is None and not a.file:
        print("Not filed: rerun with --file to add these ESPN picks as singles.")
        return

    doubles = a.doubles or "none"
    dbl = set() if doubles.lower() == "none" else {team(t.strip().upper()) for t in doubles.split(",")}
    picked = {side.split()[0] for _, side, *_ in card}
    if dbl - picked:
        sys.exit(f"Doubles {sorted(dbl - picked)} are not sides in the ESPN picks being filed.")
    path = os.path.join(HERE, "records", f"jonathan_cards_{a.season}.json")
    filed = fetch_json(path) if os.path.exists(path) else {}
    if str(a.week) in filed:
        sys.exit(f"Week {a.week} is already filed in {os.path.basename(path)}; past weeks are never changed.")

    stamp = datetime.datetime.now(PACIFIC).strftime("%Y-%m-%d %-I:%M %p PT")
    what = ("only the games his gridironmath.com card had no pick for at kickoff, at ESPN's lines; "
            "the rest of the week is his site card" if site else "his whole card")
    filed[str(a.week)] = {
        "lines": LINES,
        "source": (f"ESPN Pick'em entry 'The Champ is Here', pulled from ESPN's public API {stamp}: {what} "
                   f"(every pick saved before kickoff and matched ESPN's own grading); doubles "
                   + (", ".join(sorted(dbl)) if dbl else "none")
                   + (" named by Jonathan" if a.doubles else "")
                   + (f" {a.note}" if a.note else "")),
        "picks": [[game, side, side.split()[0] in dbl] for game, side, *_ in card],
    }
    with open(path, "w") as fh:
        fh.write(dump(filed))
    print(f"Filed Week {a.week} in {path}")


if __name__ == "__main__":
    main()
