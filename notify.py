
# -*- coding: utf-8 -*-
"""
高雄活動情報站：官方活動資料擷取與 Supabase 同步
資料來源：
1. 高雄旅遊網活動 API
2. 文化部 iCulture 藝文活動 API
3. 文化部展覽 API

注意：
- 使用 SUPABASE_SECRET_KEY，僅供 GitHub Actions 後端使用。
- 不將資料不完整的活動標示為已確認。
- 不會將示範資料寫入資料庫。
"""

import os
import re
import html
import hashlib
import requests
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

from datetime import datetime, date, time
from time import sleep
from zoneinfo import ZoneInfo


TZ = ZoneInfo("Asia/Taipei")
NOW = datetime.now(TZ)

TOURISM_API = (
    "https://khh.travel/zh-tw/OpenData/EventNgisXML"
)

CULTURE_API = (
    "https://cloud.culture.tw/frontsite/trans/"
    "SearchShowAction.do?method=doFindTypeJ&category=all"
)

EXHIBITION_API = (
    "https://cloud.culture.tw/frontsite/trans/"
    "SearchShowAction.do?method=doFindTypeJ&category=6"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 KaohsiungEventBot/1.0",
    "Accept": "*/*",
}

CATEGORIES = [
    "展覽",
    "市集",
    "動漫活動",
    "品牌快閃活動",
    "期間限定展售與主題活動",
    "音樂表演",
    "親子活動",
    "其他活動",
]


def clean(value):
    if value is None:
        return ""
    value = re.sub(r"<[^>]+>", " ", str(value))
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def pick(row, *keys):
    if not isinstance(row, dict):
        return ""
    lookup = {str(k).lower(): v for k, v in row.items()}
    for key in keys:
        value = lookup.get(key.lower())
        if value not in (None, ""):
            return value
    return ""


def parse_date(value):
    text = clean(value)
    if not text:
        return None

    match = re.search(
        r"(20\d{2})[-/.年]?\s*(\d{1,2})[-/.月]?\s*(\d{1,2})",
        text,
    )
    if match:
        try:
            return date(
                int(match.group(1)),
                int(match.group(2)),
                int(match.group(3)),
            )
        except ValueError:
            return None

    match = re.search(
        r"(?:民國)?(\d{2,3})年(\d{1,2})月(\d{1,2})日?",
        text,
    )
    if match:
        try:
            year = int(match.group(1))
            if year < 1911:
                year += 1911
            return date(year, int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None

    return None


def infer_categories(title, description):
    text = f"{title} {description}".lower()
    matched = []

    rules = [
        ("動漫活動", [
            "動漫", "漫畫展", "cosplay", "同人",
            "acgn", "電競", "遊戲活動"
        ]),
        ("品牌快閃活動", [
            "品牌快閃", "快閃店", "popup", "pop-up"
        ]),
        ("期間限定展售與主題活動", [
            "期間限定", "限定店", "限定展售", "主題活動"
        ]),
        ("市集", [
            "市集", "夜市", "文創攤", "特色攤位"
        ]),
        ("音樂表演", [
            "演唱會", "音樂祭", "音樂會",
            "live演出", "live house"
        ]),
        ("親子活動", [
            "親子", "兒童", "幼兒", "家庭日"
        ]),
        ("展覽", [
            "展覽", "特展", "美展", "攝影展",
            "藝術展", "博物館展", "畫展"
        ]),
        ("其他活動", [
            "講座", "論壇", "節慶", "校園活動",
            "運動賽事", "路跑", "嘉年華",
            "工作坊", "戲劇", "劇場", "表演"
        ]),
    ]

    for category, words in rules:
        if any(word in text for word in words):
            matched.append(category)

    if not matched:
        matched = ["其他活動"]

    return matched[0], matched[1:]


def make_event(
    title,
    start,
    end,
    venue,
    address,
    price,
    description,
    url,
    source,
):
    title = clean(title)
    venue = clean(venue)
    address = clean(address)
    description = clean(description)
    url = clean(url)

    if not title:
        return None

    # 必須有明確高雄場地或地址，避免誤收外縣市活動。
    location_text = f"{venue} {address}"
    if "高雄" not in location_text:
        return None

    start_date = parse_date(start)
    end_date = parse_date(end) or start_date

    # 日期不完整的活動不自動公開。
    if not start_date:
        event_status = "unconfirmed"
        confidence = "incomplete"
        start_at = None
        end_at = None
    else:
        start_at = datetime.combine(
            start_date, time.min, TZ
        ).isoformat()

        end_at = datetime.combine(
            end_date or start_date, time.max, TZ
        ).isoformat()

        if end_date < NOW.date():
            event_status = "ended"
        elif start_date <= NOW.date() <= end_date:
            event_status = "ongoing"
        else:
            event_status = "upcoming"

        confidence = "official_confirmed"

    primary, secondary = infer_categories(title, description)

    # 以活動名稱、日期、場地建立跨來源去重識別碼。
    identity = "|".join([
        re.sub(r"\s+", "", title).lower(),
        start_date.isoformat() if start_date else "",
        re.sub(r"\s+", "", venue).lower(),
    ])

    source_key = hashlib.sha256(
        identity.encode("utf-8")
    ).hexdigest()

    return {
        "title": title,
        "description": description[:3000],
        "primary_category": primary,
        "secondary_tags": secondary,
        "start_at": start_at,
        "end_at": end_at,
        "date_text": (
            f"{start_date.isoformat()} 至 {end_date.isoformat()}"
            if start_date else "日期待確認"
        ),
        "venue_name": venue,
        "address": address,
        "price_text": clean(price) or "請以主辦單位公告為準",
        "is_free": (
            True if any(x in clean(price) for x in ["免費", "免票"])
            else None
        ),
        "official_url": (
            url if url.startswith(("https://", "http://")) else ""
        ),
        "event_status": event_status,
        "confidence_status": confidence,
        "source_name": source,
        "source_key": source_key,
        "last_seen_at": NOW.isoformat(),
        "last_updated_at": NOW.isoformat(),
    }


def request_json(url):
    max_retries = 3

    for attempt in range(1, max_retries + 1):
        try:
            print(
                f"正在連線文化部 API："
                f"第 {attempt}/{max_retries} 次"
            )

            response = requests.get(
                url,
                headers=HEADERS,
                timeout=(15, 90),
            )

            response.raise_for_status()

            payload = response.json()

            print("文化部 API 連線成功")
            return payload

        except requests.exceptions.RequestException as error:
            print(
                f"文化部 API 連線失敗："
                f"第 {attempt} 次｜{error}"
            )

            if attempt < max_retries:
                wait_seconds = attempt * 10

                print(
                    f"等待 {wait_seconds} 秒後重新連線..."
                )

                sleep(wait_seconds)

            else:
                raise

        except ValueError as error:
            print(f"文化部 API 回傳資料格式錯誤：{error}")
            raise


def walk_dicts(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_dicts(child)


def unwrap_rows(payload):
    if isinstance(payload, list):
        return payload

    if isinstance(payload, dict):
        for key in [
            "data", "Data", "result", "results",
            "items", "records"
        ]:
            if isinstance(payload.get(key), list):
                return payload[key]

    return [
        row for row in walk_dicts(payload)
        if pick(row, "title", "titile", "activityName", "name")
    ]


def fetch_tourism():
    response = requests.get(
        TOURISM_API, headers=HEADERS, timeout=25
    )
    response.raise_for_status()

    body = response.text.lstrip("\ufeff \r\n\t")
    events = []

    if body.startswith(("[", "{")):
        try:
            payload = response.json()
            rows = list(walk_dicts(payload))
        except ValueError:
            rows = []
    else:
        rows = []

    if not rows:
        root = ET.fromstring(response.content)
        rows = []
        for node in root.iter():
            row = {}
            for child in node.iter():
                key = child.tag.split("}")[-1]
                value = clean(child.text)
                if value:
                    row[key] = value
            if pick(row, "Name", "EventName", "活動名稱"):
                rows.append(row)

    for row in rows:
        title = pick(
            row, "Name", "EventName", "活動名稱", "title"
        )
        event = make_event(
            title,
            pick(row, "Start", "StartDate", "StartDateTime"),
            pick(row, "End", "EndDate", "EndDateTime"),
            pick(row, "Location", "Place", "Venue"),
            pick(row, "Add", "Address", "PostalAddress"),
            pick(row, "Charge", "FeeInfo", "Price"),
            pick(row, "Description", "介紹", "活動內容"),
            pick(row, "Map", "WebsiteURL", "URL", "Website"),
            "高雄旅遊網（觀光局）",
        )
        if event:
            events.append(event)

    print(f"高雄旅遊網：取得 {len(events)} 筆")
    return events


def fetch_culture(url, source_name):
    payload = request_json(url)
    rows = unwrap_rows(payload)
    events = []

    for row in rows:
        sessions = (
            row.get("showInfo")
            or row.get("showinfo")
            or row.get("show_info")
            or [{}]
        )

        if isinstance(sessions, dict):
            sessions = [sessions]

        for session in sessions:
            if not isinstance(session, dict):
                session = {}

            address = (
                pick(session, "location", "address")
                or pick(row, "location", "address")
            )

            venue = (
                pick(session, "locationName", "venue")
                or pick(row, "locationName", "venue", "showUnit")
            )

            event = make_event(
                pick(row, "title", "titile", "activityName", "name"),
                pick(row, "startDate", "start")
                or pick(session, "time", "startDate"),
                pick(row, "endDate", "end")
                or pick(session, "endTime", "endDate"),
                venue,
                address,
                pick(session, "price", "Price", "onSales")
                or pick(row, "Price", "price", "onSales"),
                pick(row, "descriptionFilterHtml", "description", "comment"),
                pick(row, "sourceWebPromote", "webSales", "url"),
                source_name,
            )

            if event:
                events.append(event)

    print(f"{source_name}：取得 {len(events)} 筆")
    return events


def supabase_headers():
    secret = os.getenv("SUPABASE_SECRET_KEY", "").strip()

    if not secret:
        raise RuntimeError(
            "找不到 SUPABASE_SECRET_KEY，請檢查 GitHub Secrets。"
        )

    return {
        "apikey": secret,
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }



def sync_to_supabase(events):
    base_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")

    if not base_url:
        raise RuntimeError("找不到 SUPABASE_URL。")

    # 如果網址已經包含 /rest/v1，就先移除，避免重複加入
    if base_url.endswith("/rest/v1"):
        base_url = base_url[:-len("/rest/v1")]

    print("Supabase 網址主機：", urlparse(base_url).netloc)
    print("Supabase API 路徑：", urlparse(base_url).path)
    print("整理後的 Supabase 網址：", base_url)

    headers = supabase_headers()
    inserted = 0
    updated = 0
    skipped = 0

    headers = supabase_headers()
    inserted = 0
    updated = 0
    skipped = 0

    for event in events:
        source_key = event["source_key"]

        # 查詢相同 source_key，避免重複新增
        query = requests.get(
            f"{base_url}/rest/v1/events",
            params={
                "select": "id,confidence_status,event_status",
                "source_key": f"eq.{source_key}",
                "limit": "1",
            },
            headers=headers,
            timeout=20,
        )

        print("實際查詢網址：", query.url)
        print("HTTP 狀態：", query.status_code)
        print("回應 Content-Type：", query.headers.get("Content-Type"))
        print("重新導向紀錄：", [
            (r.status_code, r.url) for r in query.history
        ])
        print("最終回應網址：", query.url)
        print("回應內容開頭：", query.text[:500])

        query.raise_for_status()

        try:
            existing = query.json()
        except ValueError as exc:
            raise RuntimeError(
                "Supabase 回傳內容不是有效 JSON，請檢查上方 HTTP 狀態與回應內容。"
            ) from exc

        if existing:
            # 已由管理者確認的資料，不覆蓋確認狀態
            old = existing[0]

            if old.get("confidence_status") in [
                "official_confirmed", "cross_verified"
            ]:
                event.pop("confidence_status", None)
                event.pop("event_status", None)

            result = requests.patch(
                f"{base_url}/rest/v1/events",
                params={"source_key": f"eq.{source_key}"},
                headers=headers,
                json=event,
                timeout=20,
            )
            result.raise_for_status()
            updated += 1

        else:
            result = requests.post(
                f"{base_url}/rest/v1/events",
                headers=headers,
                json=event,
                timeout=20,
            )

            if result.status_code == 409:
                skipped += 1
                continue

            result.raise_for_status()
            inserted += 1

    print("Supabase 同步完成")
    print(f"新增：{inserted} 筆")
    print(f"更新：{updated} 筆")
    print(f"略過：{skipped} 筆")



def main():
    all_events = []

    sources = [
        ("高雄旅遊網", fetch_tourism),
        (
            "文化部 iCulture",
            lambda: fetch_culture(
                CULTURE_API,
                "文化部 iCulture 藝文活動",
            ),
        ),
        (
            "文化部展覽",
            lambda: fetch_culture(
                EXHIBITION_API,
                "文化部展覽資訊（替代來源）",
            ),
        ),
    ]

    for name, loader in sources:
        try:
            records = loader()
            all_events.extend(records)
        except Exception as error:
            print(f"來源失敗：{name}｜{type(error).__name__}: {error}")

       # 檢查不同來源是否有相同 source_key
    grouped = {}

    for event in all_events:
        key = event["source_key"]

        if key not in grouped:
            grouped[key] = []

        grouped[key].append(event)

    # 顯示重複資料，方便確認是否誤刪不同活動
    duplicate_count = 0

    print("\n========== 重複活動檢查 ==========")

    for key, records in grouped.items():
        if len(records) > 1:
            duplicate_count += len(records) - 1

            print("\n發現相同識別碼：")
            for record in records:
                print(
                    "活動：", record["title"],
                    "| 日期：", record["date_text"],
                    "| 場地：", record["venue_name"],
                    "| 來源：", record["source_name"],
                )

    # 暫時維持原本去重複方式
    unique = {}

    for key, records in grouped.items():
        # 優先保留資料較完整的紀錄
        records.sort(
            key=lambda item: (
                bool(item.get("official_url")),
                bool(item.get("address")),
                bool(item.get("description")),
            ),
            reverse=True,
        )

        unique[key] = records[0]

    events = list(unique.values())

    print("\n========== 去重複統計 ==========")
    print(f"原始資料：{len(all_events)} 筆")
    print(f"重複資料多出：{duplicate_count} 筆")
    print(f"去重複後：{len(events)} 筆")

    print(f"本次整理完成：共 {len(events)} 筆不重複活動")

    if not events:
        raise RuntimeError(
            "本次沒有取得可寫入的高雄活動，停止同步，避免清空資料。"
        )

    sync_to_supabase(events)


if __name__ == "__main__":
    main()
