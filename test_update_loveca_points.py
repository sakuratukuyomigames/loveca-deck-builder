"""Regression tests for the official point table and fail-closed update behavior."""
import unittest
from datetime import date
from urllib.parse import quote

from update_loveca_points import parse_rules, update_index, Rules, START, END

CURRENT = {
    5: ["LL-bp2-001-R＋"],
    4: ["PL!N-bp1-003-R＋", "PL!N-bp1-003-P", "PL!N-bp1-003-SEC"],
    3: ["PL!N-bp1-012-R＋", "PL!N-bp1-012-P"],
    2: ["PL!N-bp1-002-R＋", "PL!N-bp1-002-SEC", "PL!N-sd1-008-SD",
        "PL!N-sd1-008-RM", "PL!HS-bp2-014-N", "PL!N-pb1-011-R"],
    1: ["PL!SP-bp1-005-R", "PL!N-bp1-029-L", "PL!SP-sd1-019-SD",
        "PL!SP-sd1-019-SD2", "PL!SP-sd1-020-SD", "PL!SP-pb1-014-N",
        "PL!N-bp3-030-L", "PL!N-bp4-030-L"],
}
EXPECTED = {
    "LL-BP2-001": 5, "PL!N-BP1-003": 4, "PL!N-BP1-012": 3,
    "PL!N-BP1-002": 2, "PL!N-SD1-008": 2, "PL!HS-BP2-014": 2, "PL!N-PB1-011": 2,
    "PL!SP-BP1-005": 1, "PL!N-BP1-029": 1, "PL!SP-SD1-019": 1, "PL!SP-SD1-020": 1,
    "PL!SP-PB1-014": 1, "PL!N-BP3-030": 1, "PL!N-BP4-030": 1,
}

def fixture(groups=CURRENT, date_text="2026年8月8日(土)", limit="９"):
    chunks = [
        '<p>「' + date_text + '時点」において、対象となるカードは以下の通りです。</p>',
        '<p>ポイントの合計値を「' + limit + '」以下にする必要があります。</p>',
        '<div class="accordion-Btn-Wrapper"><div>旧データ<h3>9ポイント</h3>'
        '<p><a href="/cardlist/searchresults/?cardno=OLD-bp1-999-R">old</a></p></div>',
        '<h4>現在ポイントが設定されているカード</h4>',
    ]
    for point, cards in groups.items():
        count = len({card.rsplit("-", 1)[0] for card in cards})
        chunks.extend([f'<h3>{point}ポイント</h3>', f'<p>テキスト{count}種</p>'])
        for card in cards:
            chunks.append(f'<p><a href="/cardlist/searchresults/?cardno={quote(card)}">{card}</a></p>')
    return "\n".join(chunks) + "</div>"

INDEX = (
    "unchanged before\n" + START +
    'const LV_POINT_LIMIT = 9;\nconst LV_POINT_EFFECTIVE = "2026-08-08";\n'
    'const LV_RESTRICTION_POINTS = new Map([["LL-BP2-001",5],["PL!N-BP1-003",4]]);\n'
    + END + "\nunchanged after"
)

class RulesTests(unittest.TestCase):
    def test_current(self):
        result = parse_rules(fixture())
        self.assertEqual(result, Rules(date(2026, 8, 8), 9, EXPECTED))

    def test_added_changed_removed_and_limit(self):
        result = parse_rules(fixture({6: ["LL-bp2-001-R＋"], 2: ["PL!-bp8-009-P"]}, "2026年12月20日(日)", "10"))
        new = update_index(INDEX, result, date(2026, 12, 20))
        self.assertIn('["LL-BP2-001", 6]', new)
        self.assertIn('["PL!-BP8-009", 2]', new)
        self.assertNotIn("PL!N-BP1-003", new)
        self.assertIn("LV_POINT_LIMIT = 10", new)
        self.assertTrue(new.startswith("unchanged before\n"))
        self.assertTrue(new.endswith("\nunchanged after"))
        self.assertEqual(update_index(new, result, date(2026, 12, 20)), new)

    def test_future(self):
        result = parse_rules(fixture(date_text="2027年1月1日(金)"))
        self.assertEqual(update_index(INDEX, result, date(2026, 12, 31)), INDEX)

    def test_regression(self):
        result = parse_rules(fixture(date_text="2026年7月25日(土)"))
        with self.assertRaises(ValueError):
            update_index(INDEX, result, date(2026, 12, 31))

    def test_partial(self):
        with self.assertRaises(ValueError):
            parse_rules(fixture().replace("テキスト7種", "テキスト8種"))

    def test_missing_date(self):
        with self.assertRaises(ValueError):
            parse_rules(fixture().replace("時点", "予定"))

    def test_conflicting_points(self):
        with self.assertRaises(ValueError):
            parse_rules(fixture({4: ["LL-bp2-001-P"], 2: ["LL-bp2-001-R"]}))

    def test_history_is_not_current(self):
        with self.assertRaises(ValueError):
            parse_rules(fixture().replace("現在ポイントが設定されているカード", "以前のカード"))

    def test_empty_requires_review(self):
        with self.assertRaises(ValueError):
            parse_rules(fixture({}))

if __name__ == "__main__":
    unittest.main()
