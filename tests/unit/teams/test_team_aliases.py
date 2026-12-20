import pytest

from src.teams.team_aliases import load_team_aliases, to_rugbypass_team


def _write(context, content):
    context.mkdir(parents=True, exist_ok=True)
    (context / "team_aliases.csv").write_text(content, encoding="utf-8")


def test_missing_file_means_no_alias(tmp_path):
    assert load_team_aliases(tmp_path) == {}


def test_several_labels_can_point_to_the_same_team(tmp_path):
    _write(tmp_path, "allrugby_label;rugbypass_team\nparis;stade-francais\nnorthamtp.;northampton\n northampton ; northampton \n")

    aliases = load_team_aliases(tmp_path)

    assert aliases == {"paris": "stade-francais", "northamtp.": "northampton", "northampton": "northampton"}


def test_unknown_label_is_used_as_is():
    assert to_rugbypass_team("toulouse", {"paris": "stade-francais"}) == "toulouse"
    assert to_rugbypass_team("paris", {"paris": "stade-francais"}) == "stade-francais"


def test_wrong_columns_are_rejected(tmp_path):
    _write(tmp_path, "allrugby;rugbypass\nparis;stade-francais\n")

    with pytest.raises(ValueError, match="colonnes attendues"):
        load_team_aliases(tmp_path)


def test_duplicated_label_is_rejected(tmp_path):
    _write(tmp_path, "allrugby_label;rugbypass_team\nparis;stade-francais\nparis;racing-92\n")

    with pytest.raises(ValueError, match="en double"):
        load_team_aliases(tmp_path)
