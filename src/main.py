from nba_api.stats.static import players, teams
from nba_api.stats.endpoints import playercareerstats
dm = players.find_players_by_full_name("donovan mitchell")
harden = players.find_players_by_last_name("harden")
print(dm)
print(harden)

cle = teams.find_team_by_abbreviation("cle")
print(cle)
career = playercareerstats.PlayerCareerStats(player_id=1628378)  # sends the request

df = career.season_totals_regular_season.get_data_frame()
df[["SEASON_ID", "TEAM_ABBREVIATION", "PTS"]].tail(3)
