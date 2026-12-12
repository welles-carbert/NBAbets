from datetime import date, datetime

from backend import config
from backend.connectors import injuries

NAMES = {"Boston Celtics": "BOS", "Milwaukee Bucks": "MIL", "LA Clippers": "LAC"}

SAMPLE_TEXT = """Injury Report: 12/09/26 05:00 PM
Game Date Game Time Matchup Team Player Name Current Status Reason
12/09/2026 07:00 (ET) BOS@MIL Boston Celtics Tatum, Jayson Questionable Injury/Illness - Right Ankle; Sprain
Holiday, Jrue Probable Injury/Illness - Back; Soreness
Milwaukee Bucks Antetokounmpo, Giannis Out Injury/Illness - Left Calf; Strain
Porter Jr., Michael Doubtful Rest
08:30 (ET) LAC@DEN LA Clippers NOT YET SUBMITTED
Page 1 of 3"""


def test_parse_report_text_carries_team_forward():
    rows = injuries.parse_report_text(SAMPLE_TEXT, NAMES)
    got = [(r["team"], r["player"], r["status"]) for r in rows]
    assert got == [
        ("Boston Celtics", "Tatum, Jayson", "Questionable"),
        ("Boston Celtics", "Holiday, Jrue", "Probable"),
        ("Milwaukee Bucks", "Antetokounmpo, Giannis", "Out"),
        ("Milwaukee Bucks", "Porter Jr., Michael", "Doubtful"),
    ]
    assert rows[0]["reason"].startswith("Injury/Illness")


def test_records_flip_names_and_filter_to_tonight():
    rows = injuries.parse_report_text(SAMPLE_TEXT, NAMES)
    games = [{"home_tricode": "MIL", "away_tricode": "BOS"}]
    recs = injuries._rows_to_records(rows, date(2026, 12, 9), games, "u")
    names = {r["player_name"]: r["status"] for r in recs}
    assert names["Giannis Antetokounmpo"] == "Out" and names["Michael Porter Jr."] == "Doubtful"
    assert all(r["team_tricode"] in ("BOS", "MIL") for r in recs)


def test_candidate_urls_cover_both_formats():
    urls = injuries.candidate_urls(datetime(2026, 12, 9, 17, 7, tzinfo=config.NBA_TZ))
    assert urls[0].endswith("Injury-Report_2026-12-09_05_00PM.pdf")
    assert urls[1].endswith("Injury-Report_2026-12-09_05PM.pdf")
    assert urls[2].endswith("Injury-Report_2026-12-09_04_45PM.pdf")
