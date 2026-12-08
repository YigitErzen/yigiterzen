"""Render account statistics from GitHub into dependency-free SVGs."""

from collections import Counter
from datetime import date, timedelta
from html import escape
import json
import os
from pathlib import Path
import sys
from urllib.parse import quote
from urllib.request import Request, urlopen

API = "https://api.github.com"
TEXT = "#E6EDF3"
MUTED = "#B9C5D4"
ACCENT = "#79C0FF"
LAVENDER = "#C4B5FD"

QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""


def request(path, payload=None):
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": "Bearer " + os.environ["GITHUB_TOKEN"],
        "User-Agent": "github-profile-graphics",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    body = None if payload is None else json.dumps(payload).encode()
    if body is not None:
        headers["Content-Type"] = "application/json"
    with urlopen(Request(API + path, data=body, headers=headers), timeout=30) as response:
        return json.load(response)


def public_repositories(login):
    page = 1
    while True:
        batch = request(f"/users/{quote(login, safe='')}/repos?type=owner&per_page=100&page={page}")
        if not isinstance(batch, list):
            raise RuntimeError("GitHub did not return public repository data")
        yield from (repo for repo in batch if not repo["private"])
        if len(batch) < 100:
            break
        page += 1


def statistics(login):
    result = request("/graphql", {"query": QUERY, "variables": {"login": login}})
    if result.get("errors") or not (result.get("data") or {}).get("user"):
        raise RuntimeError("GitHub did not return a contribution collection")
    collection = result["data"]["user"]["contributionsCollection"]
    repos = list(public_repositories(login))
    languages = Counter()
    for repo in repos:
        if not repo["fork"] and repo["name"].casefold() != login.casefold():
            path = "/".join(quote(part, safe="") for part in repo["full_name"].split("/"))
            languages.update(request(f"/repos/{path}/languages"))
    return collection, repos, languages


def streaks(counts):
    latest = max(counts)
    current = 0
    if counts[latest] == 0:
        latest -= timedelta(days=1)
    while counts.get(latest, 0):
        current += 1
        latest -= timedelta(days=1)

    longest = running = 0
    previous = None
    for day, count in sorted(counts.items()):
        if previous is None or day - previous != timedelta(days=1):
            running = 0
        running = running + 1 if count else 0
        longest = max(longest, running)
        previous = day
    return current, longest


def label(x, y, value, size, color=TEXT, weight=500, anchor="start"):
    return (f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(value))}</text>')


def card(width, height, heading, subtitle, contents, description):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title description">
  <title id="title">{escape(heading)}</title>
  <desc id="description">{escape(description)}</desc>
  <defs><linearGradient id="bg"><stop stop-color="#151D39"/><stop offset="1" stop-color="#0D1117"/></linearGradient></defs>
  <rect x=".5" y=".5" width="{width-1}" height="{height-1}" rx="14" fill="url(#bg)" stroke="#40547C"/>
  <g font-family="system-ui,sans-serif">
    {label(20, 33, heading, 21, TEXT, 680)}
    {label(20, 53, subtitle, 12, MUTED)}
    {contents}
  </g>
</svg>
'''


def count(value, metric):
    if type(value) is not int or value < 0:
        raise RuntimeError(f"GitHub did not return a valid count for {metric}")
    return value


def summary_card(collection, repos, counts):
    current, longest = streaks(counts)
    calendar = collection["contributionCalendar"]
    metrics = [
        ("Contributions", f'{count(calendar.get("totalContributions"), "contributions"):,}', ACCENT),
        ("Public repos", f"{len(repos):,}", ACCENT),
        ("Commits", f'{count(collection.get("totalCommitContributions"), "commits"):,}', ACCENT),
        ("Current streak", f"{current} d", LAVENDER),
        ("Longest streak", f"{longest} d", LAVENDER),
    ]
    secondary = [
        ("Stars received", sum(count(repo.get("stargazers_count"), "stars received") for repo in repos)),
        ("Pull requests", count(collection.get("totalPullRequestContributions"), "pull requests")),
        ("Issues opened", count(collection.get("totalIssueContributions"), "issues opened")),
        ("PR reviews", count(collection.get("totalPullRequestReviewContributions"), "PR reviews")),
    ]
    metrics.extend((name, f"{value:,}", ACCENT) for name, value in secondary if value > 0)

    rows = (len(metrics) + 2) // 3
    columns, extra = divmod(len(metrics), rows)
    contents = []
    offset = 0
    for row in range(rows):
        cells = columns + (row < extra)
        y = 79 + round((row + 0.5) * 144 / rows)
        for index, (name, value, color) in enumerate(metrics[offset:offset + cells]):
            x = 20 + round((index + 0.5) * 380 / cells)
            contents.extend((
                label(x, y, value, 25, color, 700, "middle"),
                label(x, y + 18, name, 12, MUTED, 550, "middle"),
            ))
        offset += cells

    description = "; ".join(f"{name}: {value}" for name, value, _ in metrics)
    return card(420, 244, "GitHub statistics", "Activity and streaks · rolling year", "\n".join(contents), description)


def language_card(languages):
    contents = []
    ranking = sorted(languages.items(), key=lambda row: (-row[1], row[0]))
    largest = ranking[:5]
    if len(ranking) > 5:
        largest.append(("Other", sum(size for _, size in ranking[5:])))
    total = sum(languages.values())
    colors = ("#79C0FF", "#A78BFA", "#5E9CD7", "#BEB4FD", "#8097DF", "#B9C5D4")
    description = []
    if not total:
        contents.append(label(20, 97, "No language bytes reported by GitHub.", 14, MUTED))
    else:
        x = 20
        for index, (name, size) in enumerate(largest):
            percent = size / total
            width = 380 * percent
            contents.append(f'<rect x="{x:.4f}" y="70" width="{width:.4f}" height="9" fill="{colors[index]}"/>')
            x += width
            y = 103 + index * 23
            contents.extend((
                f'<circle cx="24" cy="{y - 5}" r="4" fill="{colors[index]}"/>',
                label(35, y, name, 13),
                label(400, y, f"{percent:.1%}", 13, MUTED, 600, "end"),
            ))
            description.append(f"{name}: {percent:.1%}")
    return card(420, 244, "Most used languages", "Code bytes · owned public, non-fork repositories",
                "\n".join(contents), "; ".join(description) or "No language data")


def activity_card(calendar, counts, narrow=False):
    scale = ("#242D46", "#275481", "#2F77B5", "#7563CF", "#B69DFF")
    width, height, step = (440, 340, 14) if narrow else (880, 218, 15)
    weeks = calendar["weeks"]
    panels = (weeks[:27], weeks[27:]) if narrow else (weeks,)
    contents = []
    for panel, series in enumerate(panels):
        top = 79 + panel * 122
        for col, week in enumerate(series):
            x = 38 + col * step
            for cell in week["contributionDays"]:
                day = date.fromisoformat(cell["date"])
                count = cell["contributionCount"]
                row = (day.weekday() + 1) % 7
                level = sum(count >= bound for bound in (1, 4, 9, 16))
                y = top + row * step
                contents.append(
                    f'<rect x="{x}" y="{y}" width="12" height="12" rx="3" fill="{scale[level]}">'
                    f'<title>{day.isoformat()}: {count} contributions</title></rect>'
                )
                if day.day == 1:
                    contents.append(label(x, top - 7, day.strftime("%b"), 12, MUTED))
        for row, name in ((1, "M"), (3, "W"), (5, "F")):
            contents.append(label(19, top + 10 + row * step, name, 11, MUTED))
    baseline = height - 14
    contents.append(label(width - 160, baseline, "Less", 12, MUTED))
    for index, color in enumerate(scale):
        contents.append(f'<rect x="{width-128+index*15}" y="{baseline-10}" width="11" height="11" rx="3" fill="{color}"/>')
    contents.append(label(width - 20, baseline, "More", 12, MUTED, anchor="end"))
    date_range = f"{min(counts).isoformat()} to {max(counts).isoformat()}"
    total = calendar["totalContributions"]
    contents.append(label(20, baseline, f"{total:,} contributions", 12, MUTED))
    return card(width, height, "Contribution activity", date_range, "\n".join(contents),
                f"{total:,} GitHub contributions from {date_range}")


def main(login, output):
    collection, repos, languages = statistics(login)
    calendar = collection["contributionCalendar"]
    counts = {
        date.fromisoformat(day["date"]): count(day.get("contributionCount"), "daily contributions")
        for week in calendar["weeks"] for day in week["contributionDays"]
    }
    if not counts:
        raise RuntimeError("GitHub returned an empty calendar")
    output.mkdir(parents=True, exist_ok=True)
    (output / "stats.svg").write_text(summary_card(collection, repos, counts), encoding="utf-8")
    (output / "languages.svg").write_text(language_card(languages), encoding="utf-8")
    (output / "activity.svg").write_text(activity_card(calendar, counts), encoding="utf-8")
    (output / "activity-mobile.svg").write_text(activity_card(calendar, counts, narrow=True), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
