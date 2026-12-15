"""Update only the generated Loveca point rules in index.html from the official list."""
import argparse
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.request import Request, urlopen

SOURCE = "https://llofficial-cardgame.com/lovecapointsystem/"
JST = timezone(timedelta(hours=9))
START = "// BEGIN AUTO LOVECA POINTS\n"
END = "// END AUTO LOVECA POINTS"
VOID = set("area base br col embed hr img input link meta param source track wbr".split())
NUMBER = re.compile(r"([A-Z0-9!]+-[A-Z0-9]+-[A-Z0-9]+)-[A-Z0-9+]+")
TITLE = "現在ポイントが設定されているカード"

def normalized(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))

@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)
    parent: object = field(default=None, repr=False, compare=False)

    def walk(self, tag=None):
        if tag is None or self.tag == tag:
            yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk(tag)

    def text(self):
        if self.tag in {"script", "style"}:
            return ""
        return "".join(c.text() if isinstance(c, Node) else c for c in self.children)

class Document(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.stack = [self.root]
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        parent = self.stack[-1]
        node = Node(tag, dict(attrs), parent=parent)
        parent.children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)

@dataclass(frozen=True)
class Rules:
    effective: date
    limit: int
    points: dict

def require(condition, message):
    if not condition:
        raise ValueError(message)

def parse_rules(html):
    root = Document(html).root
    headings = [h for h in root.walk("h4") if normalized(h.text()) == TITLE]
    require(len(headings) == 1, "Current rules section is missing or ambiguous")
    heading = headings[0]
    # Only the date immediately identifying the current list, not old change history.
    date_matches = re.findall(r"「(\d{4})年(\d{1,2})月(\d{1,2})日(?:\([^)]*\))?(?:時点|から適用)」において、対象となるカード", normalized(root.text()))
    require(len(set(date_matches)) == 1, "Current rules effective date is missing or ambiguous")
    effective = date(*map(int, date_matches[0]))
    limits = re.findall(r"ポイントの合計値を「(\d+)」以下", normalized(root.text()))
    require(len(set(limits)) == 1 and 0 <= int(limits[0]) <= 999, "Point limit is missing or ambiguous")
    limit = int(limits[0])

    group = None
    groups = {}
    found = {}
    for node in heading.parent.children[heading.parent.children.index(heading) + 1:]:
        if not isinstance(node, Node):
            require(not node.strip(), "Unexpected text in current list")
            continue
        value = normalized(node.text())
        if node.tag == "h3":
            match = re.fullmatch(r"(\d+)ポイント", value)
            require(match, f"Unrecognized point heading: {value!r}")
            group = int(match.group(1))
            require(1 <= group <= 999 and group not in groups, "Invalid or duplicate point group")
            groups[group] = {"count": None, "cards": set()}
            continue
        if not value and not list(node.walk("a")):
            continue
        require(group is not None, "Card list appears before point heading")
        count = re.fullmatch(r"テキスト(\d+)種", value)
        if count:
            require(groups[group]["count"] is None, "Duplicate group count")
            groups[group]["count"] = int(count.group(1))
            continue
        links = list(node.walk("a"))
        require(links and groups[group]["count"] is not None, "Unrecognized current card list structure")
        for link in links:
            url = urlsplit(urljoin(SOURCE, link.attrs.get("href", "")))
            require(url.scheme == "https" and url.hostname == "llofficial-cardgame.com"
                    and url.path.rstrip("/") == "/cardlist/searchresults", "Unexpected link in current card list")
            numbers = parse_qs(url.query).get("cardno", [])
            require(len(numbers) == 1, "Card link has no unique card number")
            card = unicodedata.normalize("NFKC", numbers[0]).strip().upper()
            match = NUMBER.fullmatch(card)
            require(match, f"Unrecognized card number: {card!r}")
            base = match.group(1)
            require(base not in found or found[base] == group, f"Conflicting points: {base}")
            found[base] = group
            groups[group]["cards"].add(base)

    require(groups and found, "Empty rules list; manual review required")
    for points, data in groups.items():
        require(data["count"] is not None and len(data["cards"]) == data["count"],
                f"{points}pt group: official count {data['count']!r}, parsed {len(data['cards'])}")
    return Rules(effective, limit, found)

def update_index(html, rules, today):
    require(html.count(START) == html.count(END) == 1, "Generated block markers missing or ambiguous")
    before, tail = html.split(START)
    previous, after = tail.split(END)
    old_date = date.fromisoformat(re.search(r'const LV_POINT_EFFECTIVE = "(\d{4}-\d{2}-\d{2})";', previous).group(1))
    old_limit = int(re.search(r"const LV_POINT_LIMIT = (\d+);", previous).group(1))
    old_points = dict(json.loads(re.search(r"const LV_RESTRICTION_POINTS = new Map\((\[.*?\])\);", previous, re.S).group(1)))
    require(rules.effective >= old_date, "Official effective date regressed; old rules retained")
    if rules.effective > today:
        print(f"New rules effective {rules.effective}; retaining current rules until then (JST).")
        return html
    if (old_date, old_limit, old_points) == (rules.effective, rules.limit, rules.points):
        print(f"Rules unchanged: {len(rules.points)} card groups, limit {rules.limit}, {rules.effective}.")
        return html
    entries = ",\n".join("  " + json.dumps([base, points]) for base, points in
                         sorted(rules.points.items(), key=lambda row: (-row[1], row[0])))
    new_block = (
        f'const LV_POINT_LIMIT = {rules.limit};\n'
        f'const LV_POINT_EFFECTIVE = "{rules.effective}";\n'
        f'const LV_RESTRICTION_POINTS = new Map([\n{entries}\n]);\n'
    )
    print(f"Updating rules: {len(rules.points)} card groups, limit {rules.limit}, {rules.effective}.")
    return before + START + new_block + END + after

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, default=Path(__file__).with_name("index.html"))
    parser.add_argument("--html", type=Path, help="Use a saved HTML fixture instead of network")
    parser.add_argument("--check", action="store_true", help="Validate without modifying index.html")
    args = parser.parse_args()
    if args.html:
        html = args.html.read_text(encoding="utf-8")
    else:
        request = Request(SOURCE, headers={"User-Agent": "LovecaDeckBuilder/1.0 (regulation update)", "Cache-Control": "no-cache"})
        with urlopen(request, timeout=30) as response:
            require(response.status == 200 and response.headers.get_content_type() == "text/html", "Unexpected official response")
            raw = response.read(4_000_001)
            require(len(raw) <= 4_000_000, "Official response too large")
            html = raw.decode(response.headers.get_content_charset() or "utf-8")
    rules = parse_rules(html)
    old = args.index.read_bytes().decode("utf-8")
    new = update_index(old, rules, datetime.now(JST).date())
    if new != old and not args.check:
        args.index.write_bytes(new.encode("utf-8"))

if __name__ == "__main__":
    main()
