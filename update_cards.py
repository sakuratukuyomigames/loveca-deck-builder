import json
import html
import os
import re
import time
from datetime import datetime, timezone, date
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "https://llofficial-cardgame.com/manage/card-list-user/"
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
DETAIL_LIMIT = 600

UNITS = [
    ("title_1", "Printemps"),
    ("title_1", "lily white"),
    ("title_1", "BiBi"),
    ("title_2", "CYaRon!"),
    ("title_2", "AZALEA"),
    ("title_2", "Guilty Kiss"),
    ("title_3", "DiverDiva"),
    ("title_3", "A・ZU・NA"),
    ("title_3", "QU4RTZ"),
    ("title_3", "R3BIRTH"),
    ("title_4", "CatChu!"),
    ("title_4", "KALEIDOSCORE"),
    ("title_4", "5yncri5e!"),
    ("title_5", "スリーズブーケ"),
    ("title_5", "DOLLCHESTRA"),
    ("title_5", "みらくらぱーく！"),
    ("title_5", "Edel Note"),
]

# 公式カード検索のグループ名・参加ユニットに対応。
# 既存ユニットと追加グループは同じDBのgroups欄に格納する。
EXTRA_GROUP_FILTERS = [
    ("A-RISE", {"work_title": "title_1", "group_name": "A-RISE"}, "PL!-bp5-222-R"),
    ("Saint Snow", {"work_title": "title_2", "group_name": "Saint Snow"}, "PL!S-bp5-111-R"),
    ("Sunny Passion", {"work_title": "title_4", "group_name": "Sunny Passion"}, "PL!SP-bp5-027-L"),
    ("AiScReam", {"work_title": "title_7", "unit_name": "AiScReam"}, "LL-PR-004-PR"),
]

# 公式APIの表記が不明な場合は、自動で確認済みにしない。
HEART_PATTERN = re.compile(r"(?:(?:ALL|[赤黄緑青紫桃無橙])[0-9]+|\[全ブレード\])")
EXTRA_PATTERN = re.compile(r"(?:ドロー|スコア)[0-9]*")

def as_text(value):
    return "" if value is None else str(value).strip()

def as_number(value):
    value = as_text(value)
    return int(value) if re.fullmatch(r"[0-9]+", value) else None

def known_icon_text(value, pattern):
    value = as_text(value)
    if value == "-":
        return True
    if not value:
        return False
    return bool(re.fullmatch(r"(?:[\s,、/・]*" + pattern + r")+[\s,、/・]*", value))

def verified_member(value):
    if not isinstance(value, dict) or value.get("verified") is not True:
        return False
    return known_icon_text(
        value.get("raw"),
        r"(?:" + HEART_PATTERN.pattern + "|" + EXTRA_PATTERN.pattern + ")"
    )

def live_icons(sample, cached):
    raw = sample.get("attack")
    extra = "-" if sample.get("card_number") == "LL-PR-004-PR" and not as_text(sample.get("cost")) else sample.get("cost")
    valid = known_icon_text(raw, HEART_PATTERN.pattern)
    valid = valid and known_icon_text(extra, EXTRA_PATTERN.pattern)
    if valid:
        return {
            "raw": raw,
            "extra": extra,
            "verified": True,
            "format": "loveca-v2",
        }
    # 不明な表記なら、正しく取得済みの旧データを保持する。
    if (
        cached.get("verified") is True
        and known_icon_text(cached.get("raw"), HEART_PATTERN.pattern)
        and known_icon_text(cached.get("extra"), EXTRA_PATTERN.pattern)
    ):
        return dict(cached)
    return {
        "raw": raw,
        "extra": extra,
        "verified": False,
        "format": "loveca-v2",
    }

def json_request(url, headers=None, payload=None):
    headers = dict(headers or {})
    headers.setdefault("User-Agent", "Mozilla/5.0" if url.startswith(API) else "LovecaDeckBuilder/1.0")
    data = None if payload is None else json.dumps(
        payload, ensure_ascii=False
    ).encode("utf-8")
    request = Request(url, data=data, headers=headers)
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                body = response.read()
                return response.status, json.loads(body) if body else None
        except HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            delay = max(5 * (attempt + 1), as_number(error.headers.get("Retry-After")) or 0)
        except (URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
            delay = 5 * (attempt + 1)
        print("通信エラー。再試行まで待機:", delay, "秒", flush=True)
        time.sleep(delay)

def fetch_list(**params):
    cards = []
    page = 1
    expected = None
    while True:
        _, result = json_request(API + "list?" + urlencode({"page": page, **params}))
        items = result["items"]
        total = int(result["total"])
        if expected is None:
            expected = total
        if total != expected:
            raise RuntimeError("取得中にカード一覧の件数が変わりました")
        cards.extend(items)
        if len(cards) >= total:
            break
        if not items:
            raise RuntimeError("カード一覧が途中で終了しました")
        page += 1
        time.sleep(0.3)
    if len(cards) != expected or len({c["id"] for c in cards}) != expected:
        raise RuntimeError("カード一覧の件数またはIDが一致しません")
    return cards

def lv_product_name(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).casefold()

def lv_product_date(product):
    raw = unicodedata.normalize("NFKC", str(product.get("release_date") or ""))
    raw = re.sub(r"\s+", "", raw)
    m = re.fullmatch(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日(?:\(([月火水木金土日])(?:曜日)?\))?", raw)
    if not m:
        return None
    year, month, day, weekday = m.groups()
    try:
        post = date.fromisoformat(str(product.get("post_date") or "")[:10])
    except ValueError:
        post = None
    years = [int(year)] if year else ([post.year, post.year + 1] if post else [])
    matches = []
    for y in years:
        try:
            candidate = date(y, int(month), int(day))
        except ValueError:
            continue
        if weekday and "月火水木金土日"[candidate.weekday()] != weekday:
            continue
        if not year and post and candidate < post:
            continue
        matches.append(candidate.isoformat())
    return matches[0] if len(matches) == 1 else None

def lv_product_lookup(products):
    result = {}
    for product in products:
        key = lv_product_name(product.get("name"))
        value = lv_product_date(product)
        if key and value:
            result.setdefault(key, set()).add(value)
    return {key: next(iter(values)) for key, values in result.items() if len(values) == 1}

def lv_product_match(name, dates):
    key = lv_product_name(name)
    if key in dates:
        return dates[key]
    # 公式カード一覧と商品ページで接頭辞「ラブライブ！」の有無が異なる場合。
    alias = key.replace("ラブライブ!", "", 1)
    match = [value for k, value in dates.items()
             if k.replace("ラブライブ!", "", 1) == alias]
    return match[0] if len(match) == 1 else None

def lv_fetch_product_dates():
    products = []
    page = 1
    while True:
        _, data = json_request(API + "products?" + urlencode({"page": page, "per_page": 50}))
        products.extend(data["items"])
        if page >= int(data["total_pages"]):
            break
        page += 1
    return lv_product_lookup(products)


def lv_is_pr(sample):
    return as_text(sample.get("expansion")).upper() == "PR" or as_text(sample.get("rare")).upper() in ("PR", "PR+")

def lv_pr_distribution_month(detail):
    # 公式詳細の comment に記載された配布日を使用。配布概要から年月を推定しない。
    comment = html.unescape(as_text(detail.get("comment")))
    comment = unicodedata.normalize("NFKC", re.sub(r"<[^>]*>", "\n", comment))
    months = []
    for label in re.finditer(r"\[(?:配布日|配布開始日|配布期間)\]\s*[:：]?\s*", comment):
        # 2025.11.1~ / 2025年11月1日～ / 2025-11-01 など。
        match = re.match(r"(\d{4})\s*[年./-]\s*(\d{1,2})(?!\d)(?:\s*[月./-]\s*(\d{1,2})(?!\d))?", comment[label.end():])
        if not match:
            continue
        year, month, day = match.groups()
        try:
            months.append(date(int(year), int(month), int(day or 1)).isoformat()[:7])
        except ValueError:
            continue
    return min(months) if months else None

def lv_pr_detail_due(sample, row):
    if not lv_is_pr(sample):
        return False
    colors = row.get("colors")
    old = colors.get("source_product", {}) if isinstance(colors, dict) else {}
    if not isinstance(old, dict):
        return True
    if old.get("pr_distribution_month"):
        return False
    # 公式未掲載でも更新日ごとに大量再取得しない。後日掲載分を週ごとに再確認。
    try:
        last = date.fromisoformat(str(old.get("pr_month_checked") or "")[:10])
        return (datetime.now(timezone.utc).date() - last).days >= 7
    except ValueError:
        return True

def lv_source_colors(sample, row, dates, detail=None):
    code = as_text(sample.get("expansion"))
    name = as_text(sample.get("expansion_name"))
    old_colors = row.get("colors")
    old = old_colors.get("source_product", {}) if isinstance(old_colors, dict) else {}
    if not isinstance(old, dict):
        old = {}
    if not code and old.get("code"):
        return {"raw": sample.get("color"), "source_product": old}
    result = {"code": code, "name": name, "release_date": lv_product_match(name, dates)}
    if not result["release_date"] and old.get("code") == code and old.get("name") == name:
        result["release_date"] = old.get("release_date")
    if lv_is_pr(sample):
        result["pr_distribution_month"] = lv_pr_distribution_month(detail or {}) or old.get("pr_distribution_month")
        if detail:
            result["pr_month_checked"] = datetime.now(timezone.utc).date().isoformat()
        elif old.get("pr_month_checked"):
            result["pr_month_checked"] = old["pr_month_checked"]
    return {"raw": sample.get("color"), "source_product": result}


def read_cache(headers):
    cache = {}
    offset = 0
    while True:
        query = urlencode({
            "select": "card_number,card_type,blade_hearts,score,colors,groups",
            "order": "card_number",
            "limit": 1000,
            "offset": offset,
        })
        _, rows = json_request(SUPABASE_URL.rstrip("/") + "/rest/v1/cards?" + query, headers)
        if not rows:
            break
        for row in rows:
            cache[row["card_number"]] = row
        offset += len(rows)
    return cache

def old_icons(row):
    value = row.get("blade_hearts")
    return value if isinstance(value, dict) else {}

def needs_detail(sample, row):
    kind = sample.get("card_kind")
    if kind == "ライブ":
        return as_number(row.get("score")) is None
    if kind == "メンバー":
        return not verified_member(old_icons(row))
    return False


# スタッツはカード取得時に一度だけ計算し、既存JSON欄に保存する。
# 不明な値を0扱いしない。初期値として効果による増減は含めない。
LV_MEMBER_HEART_TOKEN = re.compile(r"(ALL|無色|[赤黄緑青紫桃橙無])\s*\+?([0-9]*)", re.I)
LV_STAT_GAIN = r"(?:(?:を|が)(?:(?:[0-9]+|[一二三四五六七八九十]+|X|その数|同じ数)(?:つ|個|本)?(?:ずつ|まで)?)?(?:得る|得て|獲得する|追加する|追加される|増やす|増える|増加する|加える)|(?:を|が)?\+[0-9]+)"
LV_BLADE_GAIN = re.compile(r"(?:\[(?:blade|ブレード)\]|ブレード(?:数|本数)?)" + LV_STAT_GAIN, re.I)
LV_HEART_GAIN = re.compile(r"(?:\[(?:heart_?0[1-6]|[桃赤黄緑青紫橙無]ハート|ALLハート)\]|ハート(?:数|の数)?)" + LV_STAT_GAIN, re.I)

def lv_member_heart_total(sample):
    raw = sample.get("heart")
    text = unicodedata.normalize("NFKC", raw).strip() if isinstance(raw, str) else ""
    if re.fullmatch(r"(?:0|なし|[-－―—–]+)", text):
        return 0
    if text:
        matches = list(LV_MEMBER_HEART_TOKEN.finditer(text))
        if matches and not re.sub(r"[\s,、/・]+", "", LV_MEMBER_HEART_TOKEN.sub("", text)):
            return sum(int(m.group(2)) if m.group(2) else 1 for m in matches)
        return None
    # 公式の構造化された色別の値が揃っている場合のみ、空欄のハートを補う。
    values = [as_number(sample.get(f"heart{i:02d}")) for i in range(1, 7)]
    if all(v is not None for v in values):
        extra = [as_number(sample.get(k)) for k in ("heart0", "heart07", "heart08") if k in sample]
        if all(v is not None for v in extra):
            return sum(values) + sum(extra)
    return None

def lv_stat_effect_categories(raw):
    text = unicodedata.normalize("NFKC", html.unescape(re.sub(r"<[^>]+>", "", raw or "")))
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"(?:ブレードハート|必要(?:な)?ハート)", "#", text)
    return [tag for tag, pattern in (("blade_add", LV_BLADE_GAIN), ("heart_add", LV_HEART_GAIN)) if pattern.search(text)]

def lv_search_hearts(sample, kind):
    result = {"raw": sample.get("heart")}
    if kind == "ライブ":
        result["search_stats"] = {
            "version": 1,
            "total": lv_member_heart_total(sample),
            "effect_categories": [],
        }
    elif kind == "メンバー":
        blade_count = as_number(sample.get("attack"))
        heart_count = lv_member_heart_total(sample)
        result["search_stats"] = {
            "version": 1,
            "total": blade_count + heart_count if blade_count is not None and heart_count is not None else None,
            "effect_categories": lv_stat_effect_categories(sample.get("text")),
        }
    return result

def convert(sample, row, detail, groups, attempted=False):
    kind = sample["card_kind"]
    old = old_icons(row)
    score = row.get("score") if kind == "ライブ" else None
    blade_hearts = old or {"raw": None, "extra": None, "verified": False}

    if kind == "ライブ":
        blade_hearts = live_icons(sample, old)
        if as_number(score) is None:
            score = as_number(detail.get("blade_heart"))
            if old.get("last_attempt"):
                blade_hearts["last_attempt"] = old["last_attempt"]
        # 公式API未取得のPRは、確認済みの手動補完値を使用。
        if score is None and sample["card_number"] == "LL-PR-004-PR":
            score = 3
    elif kind == "メンバー" and not verified_member(old):
        blade_hearts = {**blade_hearts, "verified": False}
        raw = detail.get("blade_heart")
        if known_icon_text(raw, r"(?:" + HEART_PATTERN.pattern + "|" + EXTRA_PATTERN.pattern + ")"):
            blade_hearts = {"raw": raw, "extra": None, "verified": True}
        elif attempted:
            blade_hearts = {
                **blade_hearts,
                "verified": False,
                "last_attempt": datetime.now(timezone.utc).isoformat(),
            }
            if raw is not None:
                blade_hearts["unparsed_raw"] = raw

    if kind == "ライブ" and score is None and attempted:
        blade_hearts["last_attempt"] = datetime.now(timezone.utc).isoformat()

    return {
        "groups": groups,
        "card_number": sample["card_number"],
        "name": sample.get("card_name"),
        "card_type": kind,
        "rarity": sample.get("rare"),
        "image_url": sample.get("picture"),
        "colors": {"raw": sample.get("color")},
        "hearts": lv_search_hearts(sample, kind),
        "blade_hearts": blade_hearts,
        "blade": as_number(sample.get("attack")) if kind != "ライブ" else None,
        "effect_text": sample.get("text"),
        "cost": as_number(sample.get("cost")) if kind != "ライブ" else None,
        "score": score,
    }

def main():
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise ValueError("Supabaseの接続設定がありません")

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": "Bearer " + SUPABASE_KEY,
    }
    cache = read_cache(headers)
    all_cards = fetch_list()
    numbers = [c.get("card_number") for c in all_cards]
    if not numbers or any(not n for n in numbers) or len(set(numbers)) != len(numbers):
        raise RuntimeError("カード番号が空、または重複しています")
    if len(all_cards) < len(cache) * 0.9:
        raise RuntimeError("公式取得件数が既存データより大幅に少ないため中止")

    print("TOTAL CARDS FETCHED:", len(all_cards), flush=True)
    try:
        product_dates = lv_fetch_product_dates()
        print("PRODUCT DATES:", len(product_dates), flush=True)
    except (HTTPError, URLError, TimeoutError, ConnectionError, KeyError, TypeError, ValueError) as error:
        print("PRODUCT DATES UNAVAILABLE:", type(error).__name__, flush=True)
        product_dates = {}
    unit_map = {}
    for title, name in UNITS:
        unit_map[name] = {c["id"] for c in fetch_list(work_title=title, unit_name=name)}
        print(name, "IDS:", len(unit_map[name]), flush=True)

    # 追加グループ取得に失敗しても既存のカード更新を止めず、以前の所属を保持する。
    all_ids = {c["id"] for c in all_cards}
    all_numbers = set(numbers)
    for name, query, anchor in EXTRA_GROUP_FILTERS:
        try:
            matched = fetch_list(**query)
            ids = {c["id"] for c in matched}
            matched_numbers = {c.get("card_number") for c in matched}
            if not ids.issubset(all_ids):
                raise RuntimeError("グループ取得結果に未確認IDがあります")
            if anchor in all_numbers and anchor not in matched_numbers:
                raise RuntimeError("確認済みカードがグループ取得結果にありません")
            if len(ids) > max(100, len(all_ids) // 10):
                raise RuntimeError("グループ取得件数が想定より大幅に多いです")
        except (HTTPError, URLError, TimeoutError, ConnectionError, KeyError, TypeError, ValueError, RuntimeError) as error:
            print("EXTRA GROUP UNAVAILABLE:", name, type(error).__name__, flush=True)
            ids = {
                c["id"] for c in all_cards
                if name in (cache.get(c["card_number"], {}).get("groups") or [])
            }
        unit_map[name] = ids
        print(name, "IDS:", len(ids), flush=True)

    pending = [
        c for c in all_cards
        if needs_detail(c, cache.get(c["card_number"], {})) or lv_pr_detail_due(c, cache.get(c["card_number"], {}))
    ]
    # 未取得を優先し、取得できなかったカードだけが毎回先頭にならないようにする。
    pending.sort(key=lambda c: (
        not lv_pr_detail_due(c, cache.get(c["card_number"], {})),
        old_icons(cache.get(c["card_number"], {})).get("last_attempt") or "",
        c["card_kind"] != "ライブ",
    ))
    details = {}
    for sample in pending[:DETAIL_LIMIT]:
        number = sample["card_number"]
        try:
            _, data = json_request(API + "detail?" + urlencode({"id": sample["id"]}))
            detail = data["card"]
            if detail.get("card_number") != number:
                raise ValueError("詳細カード番号が一致しません")
            details[number] = detail
        except (HTTPError, URLError, TimeoutError, ConnectionError, KeyError, ValueError) as error:
            print("DETAIL FAILED:", number, type(error).__name__, flush=True)
            details[number] = {}
        time.sleep(1)

    converted_cards = []
    for sample in all_cards:
        number = sample["card_number"]
        row = cache.get(number, {})
        if row and row.get("card_type") != sample["card_kind"]:
            raise RuntimeError("既存カードの種類と不一致: " + number)
        groups = [name for name, ids in unit_map.items() if sample["id"] in ids]
        converted = convert(sample, row, details.get(number, {}), groups, number in details)
        if sample["card_kind"] == "ライブ" and row.get("score") is not None:
            if converted["score"] != row["score"]:
                raise RuntimeError("既存スコアが変化しました: " + number)
        converted["colors"] = lv_source_colors(sample, row, product_dates, details.get(number))
        converted_cards.append(converted)

    if len(converted_cards) != len(all_cards):
        raise RuntimeError("変換件数が一致しないため保存を中止します")

    lives = [c for c in converted_cards if c["card_type"] == "ライブ"]
    members = [c for c in converted_cards if c["card_type"] == "メンバー"]
    print("LIVE SCORE:", sum(c["score"] is not None for c in lives), "/", len(lives), flush=True)
    print("LIVE ICONS:", sum(c["blade_hearts"].get("verified") is True for c in lives), "/", len(lives), flush=True)
    print("MEMBER ICONS:", sum(c["blade_hearts"].get("verified") is True for c in members), "/", len(members), flush=True)
    print("MEMBER STATS:", sum(c["hearts"]["search_stats"]["total"] is not None for c in members), "/", len(members), flush=True)
    print("LIVE STATS:", sum(c["hearts"]["search_stats"]["total"] is not None for c in lives), "/", len(lives), flush=True)
    print("DETAIL ATTEMPTS:", len(details), flush=True)
    print("PRODUCT NAMES:", sum(bool(c["colors"]["source_product"].get("name")) for c in converted_cards), "/", len(converted_cards), flush=True)
    print("PRODUCT RELEASE DATES:", sum(bool(c["colors"]["source_product"].get("release_date")) for c in converted_cards), "/", len(converted_cards), flush=True)

    pr_cards = [c for c in converted_cards if lv_is_pr({"expansion": c["colors"]["source_product"].get("code"), "rare": c["rarity"]})]
    print("PR DISTRIBUTION MONTHS:", sum(bool(c["colors"]["source_product"].get("pr_distribution_month")) for c in pr_cards), "/", len(pr_cards), flush=True)

    if os.environ.get("LOVECA_DRY_RUN") == "1":
        print("DRY RUN: Supabaseには書き込みません", flush=True)
        return

    save_url = SUPABASE_URL.rstrip("/") + "/rest/v1/cards?on_conflict=card_number"
    save_headers = {
        **headers,
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    saved = 0
    for i in range(0, len(converted_cards), 100):
        batch = converted_cards[i:i + 100]
        status, _ = json_request(save_url, save_headers, batch)
        saved += len(batch)
        print("SUPABASE SAVE STATUS:", status, "SAVED:", saved, flush=True)
    print("UPDATE COMPLETE:", saved, "cards", flush=True)

if __name__ == "__main__":
    main()