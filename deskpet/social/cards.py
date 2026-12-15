"""Read the bundled operator cards without starting the social director."""
import json
from pathlib import Path

from deskpet import ROOT
from deskpet.animation.roster import ROSTER


CARD_FILE = ROOT / "assets/social/operator_cards.json"


def load_roster_cards(path=CARD_FILE):
    """Join wiki cards to local display names by game character ID, including alternate forms."""
    with Path(path).open(encoding="utf-8") as source:
        data = json.load(source)
    by_id = {card["id"]: card for card in data["cards"].values()}
    return {name: by_id[role.asset.removeprefix("build_")] for name, role in ROSTER.items()
            if role.asset.removeprefix("build_") in by_id}
