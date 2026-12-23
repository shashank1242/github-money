#!/usr/bin/env python3
"""Write MONEY on a GitHub contribution graph; it gets greener as you commit.

  money.py                 preview: show the graph and what would be added
  money.py --commits 40    preview as if you had made 40 real commits
  money.py --apply         create the pixel commits in this repo (no push)
"""
import argparse, json, os, subprocess, sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

LOGIN = "shashank1242"
REPO = "shashank1242/github-money"   # commits in this repo never count as "real"
START = date(2026, 12, 23)           # real commits are counted from here
FIRST_COLUMN = date(2026, 3, 22)     # Sunday where the first MONEY begins
REPEAT_WEEKS = 40                    # a new MONEY begins this often
COMMITS_PER_SHADE = 25               # real commits to turn the word one shade greener
MAX_PER_PIXEL = 20                   # safety cap on commits in one square
MESSAGE = "money-pixel"

FONT = {
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "O": [".##.", "#..#", "#..#", "#..#", "#..#", "#..#", ".##."],
    "N": ["#...#", "##..#", "##..#", "#.#.#", "#..##", "#..##", "#...#"],
    "E": ["####", "#...", "#...", "###.", "#...", "#...", "####"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
}
ROWS = [".".join(FONT[c][r] for c in "MONEY") for r in range(7)]
# (column, row), ordered left to right: the order in which squares get greener
PIXELS = [(c, r) for c in range(len(ROWS[0])) for r in range(7) if ROWS[r][c] == "#"]
LEVELS = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2,
          "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}
HERE = Path(__file__).resolve().parent


def run(*cmd, **kw):
    p = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, **kw)
    if p.returncode:
        sys.exit(f"{' '.join(cmd[:3])} failed: {p.stderr.strip()}")
    return p.stdout


def query(q, **variables):
    args = [x for k, v in variables.items() for x in ("-f", f"{k}={v}")]
    return json.loads(run("gh", "api", "graphql", "-f", "query=" + q, *args))["data"]["user"]


def fetch_calendar():
    """{date: (contributions, shade 0-4)} for the last year, plus the user's id."""
    u = query("""query($login:String!){user(login:$login){databaseId contributionsCollection{
        contributionCalendar{weeks{contributionDays{date contributionCount contributionLevel}}}}}}""",
              login=LOGIN)
    weeks = u["contributionsCollection"]["contributionCalendar"]["weeks"]
    return {date.fromisoformat(d["date"]): (d["contributionCount"], LEVELS[d["contributionLevel"]])
            for w in weeks for d in w["contributionDays"]}, u["databaseId"]


def real_commits(today):
    """Commits since START, outside this repo. GitHub allows a year per query."""
    total, begin = 0, START
    while begin <= today:
        end = min(begin + timedelta(days=364), today)
        c = query("""query($login:String!,$from:DateTime!,$to:DateTime!){user(login:$login){
            contributionsCollection(from:$from,to:$to){restrictedContributionsCount
            commitContributionsByRepository(maxRepositories:100){
            repository{nameWithOwner} contributions{totalCount}}}}}""",
                  login=LOGIN, **{"from": f"{begin}T00:00:00Z", "to": f"{end}T23:59:59Z"})
        c = c["contributionsCollection"]
        total += c["restrictedContributionsCount"]   # private work, if shown on the profile
        total += sum(r["contributions"]["totalCount"] for r in c["commitContributionsByRepository"]
                     if r["repository"]["nameWithOwner"].lower() != REPO.lower())
        begin = end + timedelta(days=1)
    return total


def target_shades(commits, first_day, today):
    """{date: wanted shade 1-4} for every square of the word up to today."""
    steps = commits * len(PIXELS) // COMMITS_PER_SHADE
    full, extra = divmod(steps, len(PIXELS))
    targets, start = {}, FIRST_COLUMN
    while start <= today:
        for i, (c, r) in enumerate(PIXELS):
            day = start + timedelta(weeks=c, days=r)
            if first_day <= day <= today:
                targets[day] = min(4, 1 + full + (i < extra))
        start += timedelta(weeks=REPEAT_WEEKS)
    return targets


def existing_pixels():
    if subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=HERE,
                      capture_output=True).returncode:
        return Counter()
    out = run("git", "log", f"--grep=^{MESSAGE}$", "--format=%as")
    return Counter(date.fromisoformat(x) for x in out.split())


def plan(targets, calendar, made):
    """Days needing one more commit. Adding one at a time lets GitHub's own shade steer."""
    todo = []
    for day, want in sorted(targets.items()):
        count, shade = calendar.get(day, (0, 0))
        if made[day] > count:
            continue                       # GitHub hasn't counted our last push yet
        if shade < want and made[day] < MAX_PER_PIXEL:
            todo.append(day)
    return todo


def draw(shades):
    colours = ["22;27;34", "14;68;41", "0;109;50", "38;166;65", "57;211;83"]
    first = min(shades)
    for r in range(7):
        cells = [shades.get(first + timedelta(weeks=w, days=r))
                 for w in range((max(shades) - first).days // 7 + 1)]
        if sys.stdout.isatty():
            print("".join("  " if s is None else f"\033[38;2;{colours[s]}m■\033[0m " for s in cells))
        else:
            print("".join(" " if s is None else ".1234"[s] for s in cells))


def commit(days, user_id):
    # GitHub's private noreply address: links to the profile without exposing an email.
    email = f"{user_id}+{LOGIN}@users.noreply.github.com"
    for day in days:
        when = f"{day}T12:00:00+00:00"
        env = {**os.environ, "GIT_AUTHOR_NAME": LOGIN, "GIT_AUTHOR_EMAIL": email,
               "GIT_COMMITTER_NAME": LOGIN, "GIT_COMMITTER_EMAIL": email,
               "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
        run("git", "commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", MESSAGE, env=env)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--apply", action="store_true", help="create the commits")
    p.add_argument("--commits", type=int, help="preview with this many real commits")
    a = p.parse_args()
    if a.apply and a.commits is not None:
        p.error("--commits is only for previews")
    today = datetime.now(timezone.utc).date()
    calendar, user_id = fetch_calendar()
    n = real_commits(today) if a.commits is None else a.commits
    targets = target_shades(n, min(calendar), today)
    todo = plan(targets, calendar, existing_pixels())
    draw({d: max(s, targets.get(d, 0)) for d, (_, s) in calendar.items()})
    print(f"\n{n} real commits since {START}; full brightness at {3 * COMMITS_PER_SHADE}.")
    if a.apply:
        commit(todo, user_id)
    print(f"{len(todo)} pixel commits {'created' if a.apply else 'needed (preview only)'}.")


if __name__ == "__main__":
    main()
