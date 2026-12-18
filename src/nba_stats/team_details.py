"""TeamDetails 结果集读取。

``TeamDetails`` 一次请求返回 9 个结果集，分别写入 team_background、
team_history、team_social_sites、team_awards_championships、team_hof、
team_retired 等表。为避免每张表各发一次请求，这里统一取一次再分发。

``TeamAwardsConf``、``TeamAwardsDiv``（分区冠军）当前没有对应表，暂不落库。
"""

from __future__ import annotations

from nba_api.stats.endpoints import teamdetails

from nba_stats import api, config

DATASETS = (
    "TeamBackground",
    "TeamHistory",
    "TeamSocialSites",
    "TeamAwardsChampionships",
    "TeamAwardsCommCup",
    "TeamHof",
    "TeamRetired",
)

EMPTY = {"headers": [], "data": []}


def fetch(team_id: int) -> dict[str, dict]:
    endpoint = api.fetch(
        lambda: teamdetails.TeamDetails(
            team_id=team_id, timeout=config.REQUEST_TIMEOUT
        ),
        label=f"TeamDetails({team_id})",
    )
    data_sets = endpoint.nba_response.get_data_sets()
    return {name: data_sets.get(name) or EMPTY for name in DATASETS}
