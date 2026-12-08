from collections import Counter
from datetime import date
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import profile_stats

SVG = "{http://www.w3.org/2000/svg}"
FIELDS = {
    "Pull requests": "totalPullRequestContributions",
    "Issues opened": "totalIssueContributions",
    "PR reviews": "totalPullRequestReviewContributions",
}
PRIMARY = {"Contributions", "Public repos", "Commits", "Current streak", "Longest streak"}


def collection():
    return {
        "contributionCalendar": {
            "totalContributions": 1,
            "weeks": [{"contributionDays": [{"date": "2026-12-08", "contributionCount": 1}]}],
        },
        "totalCommitContributions": 0,
        **dict.fromkeys(FIELDS.values(), 0),
    }


class SummaryCardTest(unittest.TestCase):
    def test_secondary_visibility_and_balanced_rows_for_every_combination(self):
        secondary = ["Stars received", *FIELDS]
        for flags in product((0, 2), repeat=len(secondary)):
            with self.subTest(secondary=flags):
                data = collection()
                data.update(zip(FIELDS.values(), flags[1:]))
                repos = [{"stargazers_count": flags[0]}]
                card = ET.fromstring(profile_stats.summary_card(data, repos, {date(2026, 12, 8): 1}))
                description = card.findtext(SVG + "desc")
                metrics = dict(entry.split(": ", 1) for entry in description.split("; "))
                visible = {name for name, value in zip(secondary, flags) if value}
                self.assertEqual(set(metrics), PRIMARY | visible)
                self.assertEqual(metrics["Commits"], "0")
                self.assertEqual(metrics["Contributions"], "1")
                self.assertEqual(metrics["Current streak"], "1 d")
                for name in visible:
                    self.assertEqual(metrics[name], "2")

                rows = {}
                for element in card.iter(SVG + "text"):
                    if element.text in metrics:
                        rows.setdefault(element.get("y"), []).append(int(element.get("x")))
                self.assertEqual(sum(map(len, rows.values())), len(metrics))
                self.assertLessEqual(max(map(len, rows.values())) - min(map(len, rows.values())), 1)
                for positions in rows.values():
                    self.assertIn(len(positions), (2, 3))
                    self.assertEqual(len(positions), len(set(positions)))
                    self.assertEqual(positions[0] + positions[-1], 420)

    def test_confirmed_zero_repositories_and_streaks_are_rendered(self):
        data = collection()
        data["contributionCalendar"]["totalContributions"] = 0
        card = profile_stats.summary_card(data, [], {date(2026, 12, 8): 0})
        self.assertIn("Public repos: 0", card)
        self.assertIn("Contributions: 0", card)
        self.assertIn("Current streak: 0 d", card)
        self.assertIn("Longest streak: 0 d", card)

    def test_unavailable_api_counts_do_not_replace_existing_svgs(self):
        for missing in ("totalIssueContributions", "stargazers_count", "contributionCount"):
            with self.subTest(field=missing), TemporaryDirectory() as directory:
                output = Path(directory)
                previous = output / "stats.svg"
                previous.write_text("Previously published statistics", encoding="utf-8")
                data = collection()
                repos = [{"stargazers_count": 0}]
                if missing == "contributionCount":
                    data["contributionCalendar"]["weeks"][0]["contributionDays"][0][missing] = None
                elif missing == "stargazers_count":
                    repos[0].pop(missing)
                else:
                    data.pop(missing)
                with patch.object(profile_stats, "statistics", return_value=(data, repos, Counter())):
                    with self.assertRaisesRegex(RuntimeError, "valid count"):
                        profile_stats.main("test", output)
                self.assertEqual(previous.read_text(encoding="utf-8"), "Previously published statistics")

    def test_missing_repository_response_is_distinct_from_empty_repositories(self):
        with patch.object(profile_stats, "request", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "public repository data"):
                list(profile_stats.public_repositories("test"))


if __name__ == "__main__":
    unittest.main()
