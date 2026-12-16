"""Tests of the response filters of Upgrade new (src/upgrade_new.py). Skipped without spaCy."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
spacy = pytest.importorskip("spacy")
try:
    spacy.load("fr_core_news_md")
except OSError:
    pytest.skip("spaCy model fr_core_news_md not installed", allow_module_level=True)

import keyword_coder as kc  # noqa: E402
import upgrade_new as un  # noqa: E402

KW = kc.load_list()


def coded(sentence: str, filt: dict = None) -> pd.DataFrame:
    s = pd.DataFrame({"sentence_id": ["t-s0"], "text": [sentence]})
    spans = un.code_sentences(s, KW, filt=filt or {}, explain=True)
    return spans[spans["code"].isin(un.RESPONSE)]


def reason(sentence: str, word: str, filt: dict = None) -> str:
    spans = coded(sentence, filt)
    row = spans[spans["text"] == word]
    assert len(row) == 1, f"{word!r} not coded as a response in {sentence!r}"
    return row["dropped"].iloc[0]


def test_real_action_is_kept():
    assert reason("Les habitants se promènent le long des quais le dimanche.", "promènent") == ""


def test_fame_about_the_place_is_kept():
    assert reason("La ville est célèbre pour sa gastronomie.", "célèbre") == ""


@pytest.mark.parametrize("sentence, word", [
    ("L'arrestation tristement célèbre de Jean Moulin eut lieu en 1943.", "célèbre"),
    ("Lyon est le lieu de naissance de nombreuses célébrités.", "célébrités"),
    ("La communauté juive célèbre le culte selon le rite séfarade.", "célèbre"),
    ("Le célèbre architecte Tony Garnier y construisit des abattoirs.", "célèbre"),
])
def test_f2_fame(sentence, word):
    assert reason(sentence, word).startswith("F2")


@pytest.mark.parametrize("sentence, word", [
    ("Sa façade est inspirée par la Renaissance française.", "inspirée"),
    ("Une architecture bourgeoise, en partie d'inspiration parisienne.", "inspiration"),
    ("La loi de modernisation de l'action publique territoriale.", "action"),
    ("La société plaça 24 000 actions de 500 francs.", "actions"),
    ("Les rues qui conduisent vers le quartier de la gare sont étroites.", "conduisent"),
])
def test_f3_fixed_expressions(sentence, word):
    assert reason(sentence, word).startswith("F3")


def test_f1_learned_entry_is_dropped_and_environments_untouched():
    sentence = "Le projet de tramway traverse le parc."
    spans = un.code_sentences(pd.DataFrame({"sentence_id": ["t-s0"], "text": [sentence]}), KW,
                              filt={"drop_entries": ["projet"]}, explain=True)
    assert spans.loc[spans["text"] == "projet", "dropped"].iloc[0].startswith("F1")
    assert (spans.loc[~spans["code"].isin(un.RESPONSE), "dropped"] == "").all()


def test_without_filter_file_f1_f5_do_nothing():
    assert reason("Le projet de tramway a été voté.", "projet", filt={}) == ""
