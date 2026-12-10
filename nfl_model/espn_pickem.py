"""Pull Jonathan's ESPN Pick'em card for a week and file it for the standings.

His entry ("The Champ is Here") is public on ESPN's gambit API, so no login is
needed. Each pick becomes [game, "TEAM +x.x", double] at ESPN Pick'em's line
(the proposition's `spread` is the home team's number). ESPN has no doubles,
so they come only from Jonathan: --doubles TEAM,TEAM or --doubles none.

It is the fallback for weeks he did not pick on gridironmath.com: it will not
file a week that already has a site card or a hand-filed entry. Each pick's
ESPN result (CORRECT/INCORRECT) is checked against our own grade of the ESPN
final at that line; any disagreement stops the filing.

Run: python3 espn_pickem.py --week W                      # show the card + check
     python3 espn_pickem.py --week W --doubles DAL,WAS    # file it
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
    """[(game, side, espn_result, status)] for the week, in ESPN's game order."""
    base = API.format(season=season)
    props = fetch_json(f"{base}?scoringPeriodId={week}")["propositions"]
    picks = {p["propositionId"]: p["outcomesPicked"][0]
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
                    pick.get("result"), p["status"]))
    return out


def check(card, scores):
    """Lines that disagree with ESPN's own CORRECT/INCORRECT, or are not final."""
    want = {"W": "CORRECT", "L": "INCORRECT"}
    bad = []
    for game, side, result, status in card:
        res = grade(game, side, scores.get(game))
        if res is None or status not in ("COMPLETE", "PUSH"):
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


def site_card(season, week, cards_src):
    devin = fetch_json(os.path.join(HERE, "records", f"devin_cards_{season}.json"))
    slates = set(devin.get(str(week), {}).get("slates", []))
    return any(r["who"] == "jonathan" and r["slate"] in slates and any(p.get("side") for p in r["picks"])
               for r in fetch_json(cards_src)["cards"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--week", type=int, required=True)
    ap.add_argument("--doubles", help="TEAM,TEAM as Jonathan named them, or 'none'; files the week")
    ap.add_argument("--note", default="", help="where/when he named the doubles, for the record's source")
    ap.add_argument("--cards", default=CARDS_URL)
    a = ap.parse_args()

    card = espn_card(a.season, a.week)
    if not card:
        sys.exit(f"No ESPN picks for Week {a.week}.")
    bad = check(card, finals(a.season, a.week))
    wins = sum(r == "CORRECT" for *_, r, _ in card)
    for game, side, result, _ in card:
        print(f"{game:9} {side:10} {result}")
    print(f"Week {a.week} on ESPN: {wins}-{len(card) - wins}")
    if bad:
        sys.exit("Does not match ESPN's grading:\n  " + "\n  ".join(bad))
    if a.doubles is None:
        print("Not filed: ask Jonathan for his doubles, then rerun with --doubles TEAM,TEAM (or none).")
        return

    dbl = set() if a.doubles.lower() == "none" else {team(t.strip().upper()) for t in a.doubles.split(",")}
    picked = {side.split()[0] for _, side, _, _ in card}
    if dbl - picked:
        sys.exit(f"Doubles {sorted(dbl - picked)} are not sides he picked on ESPN.")
    path = os.path.join(HERE, "records", f"jonathan_cards_{a.season}.json")
    filed = fetch_json(path) if os.path.exists(path) else {}
    if str(a.week) in filed:
        sys.exit(f"Week {a.week} is already filed in {os.path.basename(path)}; past weeks are never changed.")
    if site_card(a.season, a.week, a.cards):
        sys.exit(f"Jonathan has a gridironmath.com card for Week {a.week}; the ESPN pull is only a fallback.")

    stamp = datetime.datetime.now(PACIFIC).strftime("%Y-%m-%d %-I:%M %p PT")
    filed[str(a.week)] = {
        "lines": LINES,
        "source": (f"ESPN Pick'em entry 'The Champ is Here', pulled from ESPN's public API {stamp} "
                   f"(every pick matched ESPN's own grading); doubles "
                   + (", ".join(sorted(dbl)) if dbl else "none") + " named by Jonathan"
                   + (f" {a.note}" if a.note else "")),
        "picks": [[game, side, side.split()[0] in dbl] for game, side, _, _ in card],
    }
    with open(path, "w") as fh:
        fh.write(dump(filed))
    print(f"Filed Week {a.week} in {path}")


if __name__ == "__main__":
    main()
