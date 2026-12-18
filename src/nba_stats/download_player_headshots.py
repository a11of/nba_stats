"""下载每位球员的定妆照（headshot）到本地。

遍历数据库 check_my_stats.player 表获取 person_id，替换图片地址中的
{player_id} 占位符获取定妆照。CDN 在 Accept 头偏好 webp 时返回
image/webp 内容，据此校验响应并保存为 .webp 文件。
"""

import sys
import time
from pathlib import Path

import pymysql
import requests

DATABASE = "check_my_stats"
DB_CONFIG = dict(
    host="192.168.5.85",
    port=3306,
    user="root",
    password="123456",
    database=DATABASE,
    charset="utf8mb4",
)

HEADSHOT_URL_TEMPLATE = "https://cdn.nba.com/headshots/nba/latest/1040x760/{player_id}.png"

# 保存目录：src/nba_stats/static/player_headshot
SAVE_DIR = Path(__file__).resolve().parent / "static" / "player_headshot"

# 浏览器默认 Accept 头，CDN 据此优先返回 webp；部分球员仅有 png 版本。
ACCEPT_HEADER = "image/webp,image/apng,image/*,*/*;q=0.8"
REQUEST_INTERVAL = 1.0

# content-type -> 文件后缀，只接受图片格式（webp 为主，png 兜底）。
CONTENT_TYPE_EXT = {
    "image/webp": ".webp",
    "image/png": ".png",
}


def _content_type_ok(content_type: str | None) -> bool:
    return bool(content_type) and content_type.split(";", 1)[0].strip().lower() in CONTENT_TYPE_EXT


def _fetch_person_ids() -> list[int]:
    conn = pymysql.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT person_id FROM player")
            return [row[0] for row in cursor.fetchall()]
    finally:
        conn.close()


def main() -> int:
    person_ids = _fetch_person_ids()
    # 76125
    print(f"total players: {len(person_ids)}")

    SAVE_DIR.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": "nba_stats-headshot-downloader/1.0",
            "Accept": ACCEPT_HEADER,
        }
    )

    downloaded = 0
    failed = []

    for i, person_id in enumerate(person_ids, start=1):
        url = HEADSHOT_URL_TEMPLATE.format(player_id=person_id)
        try:
            resp = session.get(url, timeout=30)
            if resp.status_code == 404:
                failed.append((person_id, "404 not found"))
                print(f"[skip] {person_id}: 404", file=sys.stderr)
            else:
                resp.raise_for_status()
                content_type = resp.headers.get("Content-Type")
                if not _content_type_ok(content_type):
                    raise ValueError(f"unexpected Content-Type: {content_type!r}")

                ext = CONTENT_TYPE_EXT[content_type.split(";", 1)[0].strip().lower()]
                file_path = SAVE_DIR / f"{person_id}{ext}"
                file_path.write_bytes(resp.content)
                downloaded += 1
                print(f"[ok] {person_id} -> {file_path.name}")
        except Exception as exc:
            failed.append((person_id, str(exc)))
            print(f"[fail] {person_id}: {exc}", file=sys.stderr)

        time.sleep(REQUEST_INTERVAL)

    print(f"\ndownloaded {downloaded} headshots, skipped/failed {len(failed)}")
    if failed:
        for person_id, reason in failed:
            print(f"  - {person_id}: {reason}", file=sys.stderr)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
