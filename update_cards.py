from urllib.parse import urlencode
import re
import json
import os
from urllib.request import Request, urlopen
import time
from urllib.error import HTTPError
URL = "https://llofficial-cardgame.com/cardlist/"
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")

def main():
    print("Checking official Loveca card list...")

    request = Request(
        URL,
        headers={"User-Agent": "Mozilla/5.0"}
    )

    for attempt in range(3):
        try:
            response = urlopen(request, timeout=20)
            break
        except HTTPError as error:
            if error.code != 503 or attempt == 2:
                raise
            print("HTTP 503: 30秒待って再試行します")
            time.sleep(30)
    with response:
    
        html = response.read().decode("utf-8", errors="replace")
        print("HTTP status:", response.status)
        print("Page size:", len(html))
    print("HTML API PATHS:", sorted(set(re.findall(r'[^"\'\s<>]*card-list-user[^"\'\s<>]*', html))))
    links = re.findall(
        r"""(?:href|src)=["']([^"']+)["']""",
        html
    )

    candidates = [
        link
        for link in links
        if any(
            word in link.lower()
            for word in ("card", "api", "json", "search")
        )
    ]

    print(
        "Candidate links:",
        json.dumps(candidates[:30], ensure_ascii=False)
    )
    for link in links:
        if "bushiroad-card-manager" in link and ".js" in link:
            print("CARD SCRIPT:", link)
            
    print("Checking card list JavaScript...")

    js_url = (
        "https://llofficial-cardgame.com/wordpress/"
        "wp-content/plugins/bushiroad-card-manager/"
        "assets/sys.cardlist.js"
    )

    js_request = Request(
        js_url,
        headers={"User-Agent": "Mozilla/5.0"}
    )

    with urlopen(js_request, timeout=20) as response:
        js = response.read().decode("utf-8", errors="replace")

    print("JS size:", len(js))

    for word in ("ajax", "api", "fetch", "admin-ajax", "wp-json"):
        print(word, "found:", word in js.lower())

    print("JS preview:", js[:1000])

    for word in ("endpoints", "card_list", "cardlist"):
        pos = js.lower().find(word.lower())
        if pos >= 0:
            print("FOUND", word, js[max(0, pos-150):pos+350])
    for match in re.finditer(r".{0,120}endpoints.{0,300}", js, re.I):
        print("ENDPOINT DETAIL:", match.group(0)[:420])
    print("Checking card list API TEST...")
    for match in re.finditer(r"buildDetailPageUrl", js):
        print("BUILD URL CHECK:", js[max(0, match.start()-200):match.start()+1000])

    api_url = "https://llofficial-cardgame.com/manage/card-list-user/list?page=2"
    api_request = Request(
        api_url,
        headers={"User-Agent": "Mozilla/5.0"}
    )

    try:
        with urlopen(api_request, timeout=20) as response:
            data = response.read()
            print("API status:", response.status)
            print("Content-Type:", response.headers.get("Content-Type"))
            print("API response size:", len(data))
            print("API preview:", data[:500].decode("utf-8", errors="replace"))
            print("JSON KEYS:", list(json.loads(data).keys()))
            print("CARD FIELDS:", list(json.loads(data)["items"][0].keys()))
            total_pages = (json.loads(data)["total"] + 14) // 15
            all_cards = []
            for page in range(1, total_pages + 1):
                page_url = f"https://llofficial-cardgame.com/manage/card-list-user/list?page={page}"
                page_request = Request(page_url, headers={"User-Agent": "Mozilla/5.0"})
                with urlopen(page_request, timeout=20) as page_response:
                    page_data = json.load(page_response)
                    all_cards.extend(page_data["items"])
                    print(f"Page {page}/{total_pages}: {len(all_cards)} cards")

            print("TOTAL CARDS FETCHED:", len(all_cards))
            for card in all_cards:
                if card.get("card_number") != "PL!-pb2-000-R":
                    continue
                print("RAW CARD CHECK:", json.dumps(card, ensure_ascii=False))
            def fetch_unit_ids(work_title, unit_name):
                unit_ids = set()
                unit_page = 1
                while True:
                    unit_url = "https://llofficial-cardgame.com/manage/card-list-user/list?" + urlencode({
                        "page": unit_page,
                        "work_title": work_title,
                        "unit_name": unit_name
                    })
                    unit_request = Request(
                        unit_url,
                        headers={"User-Agent": "Mozilla/5.0"}
                    )
                    with urlopen(unit_request, timeout=20) as unit_response:
                        unit_data = json.load(unit_response)
                    for card in unit_data["items"]:
                        unit_ids.add(card["id"])
                    if unit_page * unit_data["per_page"] >= unit_data["total"]:
                        break
                    unit_page += 1
                    time.sleep(0.3)
                return unit_ids

        units = [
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

        unit_map = {}

        for work_title, unit_name in units:
            ids = fetch_unit_ids(work_title, unit_name)
            unit_map[unit_name] = ids
            print(unit_name, "IDS:", len(ids))
        blade_heart_cache = {}
        cache_offset = 0
        while True:
            cache_url = SUPABASE_URL.rstrip("/") + f"/rest/v1/cards?select=card_number,card_type,blade_hearts,score&order=card_number&limit=1000&offset={cache_offset}"
            cache_request = Request(
                cache_url,
                headers={
                    "apikey": SUPABASE_KEY,
                    "Authorization": "Bearer " + SUPABASE_KEY
                }
            )
            with urlopen(cache_request, timeout=30) as response:
                cache_rows = json.load(response)
            if not cache_rows:
                break
            for row in cache_rows:
                value = row.get("blade_hearts")
                if isinstance(value, dict):
                    blade_heart_cache[row["card_number"]] = {
                        "blade_hearts": value,
                        "score": row.get("score"),
                        "card_type": row.get("card_type")
                    }
            cache_offset += len(cache_rows)
        detail_count = 0
        converted_cards = []
        for sample in all_cards:
            card_number = sample.get("card_number")
            detail_card = {}
            if (
                card_number in blade_heart_cache
                and blade_heart_cache[card_number]["blade_hearts"].get("verified") is True
                and not (
                    sample.get("card_kind") == "ライブ"
                    and blade_heart_cache[card_number]["score"] is None
                )
            ):
                detail_card = {"blade_heart": blade_heart_cache[card_number]["blade_hearts"]["raw"]}
            elif detail_count < 100 and sample.get("card_kind") in ("メンバー", "ライブ"):
                detail_count += 1
                detail_url = f"https://llofficial-cardgame.com/manage/card-list-user/detail?id={sample['id']}"
                detail_request = Request(detail_url, headers={"User-Agent": "Mozilla/5.0"})
                with urlopen(detail_request, timeout=20) as detail_response:
                    detail_card = json.load(detail_response)["card"]
                print("BLADE HEART CHECK:", sample["id"], detail_card.get("blade_heart"))
                print("LIST BLADE HEART:", sample.get("blade_heart"))
                time.sleep(1)
            groups = [
                name for name, ids in unit_map.items()
                if sample["id"] in ids
            ]
            converted = {
                    "groups": groups,
                "card_number": sample.get("card_number"),
                "name": sample.get("card_name"),
                "card_type": sample.get("card_kind"),
                "rarity": sample.get("rare"),
                "image_url": sample.get("picture"),
                "colors": {"raw": sample.get("color")},
                "hearts": {"raw": sample.get("heart")},
                            "blade_hearts": {
                "raw": sample.get("attack") if sample.get("card_kind") == "ライブ" else detail_card.get("blade_heart"),
                "extra": sample.get("cost") if sample.get("card_kind") == "ライブ" else None,
                "verified": (
            sample.get("card_kind") == "メンバー"
            and detail_card.get("blade_heart") not in (None, "")
            )
            },
            "blade": int(sample["attack"]) if sample.get("card_kind") != "ライブ" and str(sample.get("attack", "")).isdigit() else None,
            "effect_text": sample.get("text"),
            "cost": int(sample["cost"]) if sample.get("card_kind") != "ライブ" and str(sample.get("cost", "")).isdigit() else None,
            "score": int(detail_card["blade_heart"]) if sample.get("card_kind") == "ライブ" and str(detail_card.get("blade_heart", "")).isdigit() else None,
                 }
        if card_number in blade_heart_cache:
            cached = blade_heart_cache[card_number]
            if cached["blade_hearts"].get("verified") is True:
                converted["blade_hearts"] = cached["blade_hearts"]
            if cached["score"] is not None:
                converted["score"] = cached["score"]
        converted_cards.append(converted)
        print("CONVERTED CARD:", json.dumps(converted, ensure_ascii=False))
        if not SUPABASE_URL or not SUPABASE_KEY:
            raise ValueError("Supabaseの接続設定がありません")

        save_url = SUPABASE_URL.rstrip("/") + "/rest/v1/cards?on_conflict=card_number"
        for i in range(0, len(converted_cards), 100):
            save_request = Request(
            save_url,
         data=json.dumps(converted_cards[i:i+100], ensure_ascii=False).encode("utf-8"),
            headers={
            "apikey": SUPABASE_KEY,
            "Authorization": "Bearer " + SUPABASE_KEY,
            "Content-Type": "application/json",
            "Prefer": "resolution=merge-duplicates,return=representation",
            },
            method="POST",
            )
            with urlopen(save_request, timeout=30) as save_response:
                print("SUPABASE SAVE STATUS:", save_response.status)
                print("SUPABASE SAVE RESULT:", save_response.read().decode("utf-8")[:500])
                print("TOTAL PAGES:", (json.loads(data)["total"] + json.loads(data)["per_page"] - 1) // json.loads(data)["per_page"])
                print("FIRST CARD:", json.dumps(json.loads(data)["items"][0], ensure_ascii=False))
                print("CARD NUMBER FOUND:", "PL!-bp3-019-SRL" in data.decode("utf-8", errors="replace"))
    except Exception as error:
        if hasattr(error, "read"):
            print("ERROR DETAILS:", error.read().decode("utf-8"))
        print("API check error:", type(error).__name__, str(error))
if __name__ == "__main__":
    main()