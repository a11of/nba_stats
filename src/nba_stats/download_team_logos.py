"""下载每支球队的 logo 图片到本地。

遍历 nba_api 内置 data.py 中的 teams 二维数组，取每个元素第 0 位索引作为
team_id，替换图片地址中的 {team_id} 占位符获取 SVG logo，并保存到本地目录。
"""

import sys
from pathlib import Path

import requests
from nba_api.stats.library.data import teams

LOGO_URL_TEMPLATE = "https://www.darko.app/api/img/logo/{team_id}"

# 保存目录：src/nba_stats/static/team_logo
SAVE_DIR = Path(__file__).resolve().parent / "static" / "team_logo"

EXPECTED_CONTENT_TYPE = "image/svg+xml"


def _content_type_ok(content_type: str | None) -> bool:
    return bool(content_type) and content_type.split(";", 1)[0].strip().lower() == EXPECTED_CONTENT_TYPE


def main() -> int:
    SAVE_DIR.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update(
        {"User-Agent": "nba_stats-logo-downloader/1.0"}
    )

    downloaded = 0
    failed = []

    for team in teams:
        team_id = team[0]
        url = LOGO_URL_TEMPLATE.format(team_id=team_id)
        try:
            resp = session.get(url, timeout=30)
            resp.raise_for_status()

            content_type = resp.headers.get("Content-Type")
            if not _content_type_ok(content_type):
                raise ValueError(
                    f"unexpected Content-Type: {content_type!r}"
                )

            file_path = SAVE_DIR / f"{team_id}.svg"
            file_path.write_bytes(resp.content)
            downloaded += 1
            print(f"[ok] {team_id} -> {file_path.name}")
        except Exception as exc:
            failed.append((team_id, str(exc)))
            print(f"[fail] {team_id}: {exc}", file=sys.stderr)

    print(f"\ndownloaded {downloaded} logos, failed {len(failed)}")
    if failed:
        for team_id, reason in failed:
            print(f"  - {team_id}: {reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
