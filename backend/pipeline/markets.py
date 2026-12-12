"""Reads a Polymarket market and works out what each outcome means.

Every later step (projections, evaluation, grading) needs the same answers:
which team or side an outcome is, which player a prop is about, and what the
line is from that outcome's point of view. This module is the one place that
decides.

Spread convention (verify on the first live run): the market's line applies to
the FIRST outcome's team, e.g. "Bucks (-1.5)" with outcomes [Bucks, Celtics]
means Bucks -1.5 / Celtics +1.5.
"""
import json
import re
import unicodedata

PROP_STAT = {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast", "player_threes": "fg3m"}
PROP_WORD = {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast", "player_threes": "3PM"}

_LINE_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)")


def name_key(name: str | None) -> str:
    """Normalize a person's name for matching: accents, punctuation, suffixes."""
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", " ", s)
    parts = [p for p in s.split() if p not in {"jr", "sr", "ii", "iii", "iv"}]
    return " ".join(parts)


def _as_list(v) -> list:
    if isinstance(v, list):
        return v
    try:
        out = json.loads(v or "[]")
        return out if isinstance(out, list) else []
    except (TypeError, ValueError):
        return []


def _line_from_text(text: str | None) -> float | None:
    if not text:
        return None
    # Prefer a number in parentheses or after O/U, else the last number in the text.
    m = re.search(r"\(([+-]?\d+(?:\.\d+)?)\)", text) or re.search(r"O/U\s*([+-]?\d+(?:\.\d+)?)", text, re.I)
    if m:
        return float(m.group(1))
    nums = _LINE_RE.findall(text)
    return float(nums[-1]) if nums else None


def team_for(label: str, game: dict) -> str | None:
    """Map an outcome label ('Bucks', 'MIL', 'Milwaukee Bucks') to a tricode in this game."""
    lab = (label or "").strip().lower()
    for side in ("home", "away"):
        name = (game.get(f"{side}_name") or "").lower()
        tri = (game.get(f"{side}_tricode") or "").lower()
        if lab and ((name and name in lab) or lab == tri):
            return game.get(f"{side}_tricode")
    return None


def prop_subject(market: dict) -> str | None:
    if market.get("group_item_title"):
        return market["group_item_title"].strip()
    q = market.get("question") or ""
    return q.split(":")[0].strip() if ":" in q else None


def interpret(market: dict, game: dict | None) -> list[dict] | None:
    """Return one dict per outcome, or None if the market can't be read safely.

    Each outcome: index, outcome, side ('MIL' / 'over' / 'under'), line (from
    this outcome's view), subject (player name or 'game'), label (human text).
    """
    mtype = market.get("market_type") or ""
    outcomes = _as_list(market.get("outcomes"))
    if len(outcomes) != 2 or not game:
        return None
    line = market.get("line")
    if line is None:
        line = _line_from_text(market.get("question"))

    if mtype == "moneyline":
        res = []
        for i, o in enumerate(outcomes):
            tri = team_for(o, game)
            if not tri:
                return None
            res.append({"index": i, "outcome": o, "side": tri, "line": None, "subject": "game",
                        "label": f"{o} moneyline"})
        return res if res[0]["side"] != res[1]["side"] else None

    if mtype == "spread":
        if line is None:
            return None
        tris = [team_for(o, game) for o in outcomes]
        if not all(tris) or tris[0] == tris[1]:
            return None
        lines = [float(line), -float(line)]
        return [{"index": i, "outcome": o, "side": tris[i], "line": lines[i], "subject": "game",
                 "label": f"{o} {lines[i]:+g}"} for i, o in enumerate(outcomes)]

    if mtype == "total" or mtype in PROP_STAT:
        if line is None:
            return None
        sides = []
        for o in outcomes:
            ol = str(o).strip().lower()
            sides.append("over" if ol in ("over", "yes") else "under" if ol in ("under", "no") else None)
        if None in sides or sides[0] == sides[1]:
            return None
        if mtype == "total":
            return [{"index": i, "outcome": o, "side": sides[i], "line": float(line), "subject": "game",
                     "label": f"{sides[i].title()} {float(line):g} total points"} for i, o in enumerate(outcomes)]
        player = prop_subject(market)
        if not player:
            return None
        word = PROP_WORD[mtype]
        return [{"index": i, "outcome": o, "side": sides[i], "line": float(line), "subject": player,
                 "label": f"{player} {sides[i].title()} {float(line):g} {word}"} for i, o in enumerate(outcomes)]

    return None
