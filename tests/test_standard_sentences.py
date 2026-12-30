import pandas as pd
import pytest

import standard_sentences as st

PATTERNS = {("radon", "source"): [(10, 50)], ("orage", "neige"): [()], ("travail", "transport"): [(18,)]}


def spans(*rows):
    return pd.DataFrame(rows, columns=["sentence_id", "start", "text", "code", "pid", "entry"])


def commune(**values):
    zero = dict.fromkeys(st.CODES + st.CELLS, 0)
    return {"insee": "79170", "phrases": 30, "phrases_pid": 1, **zero, **values}


def words(*rows):
    return pd.DataFrame(rows, columns=["insee", "case", "type", "mot", "nombre"])


def test_find_needs_the_same_words_at_the_same_positions():
    table = spans(("a-fr-1-s0", 10, "Radon", "N", "", "radon"), ("a-fr-1-s0", 50, "source", "N", "", "source"),
                  ("b-fr-1-s0", 10, "radon", "N", "", "radon"), ("b-fr-1-s0", 51, "source", "N", "", "source"),
                  ("c-fr-1-s0", 10, "radon", "N", "", "radon"),
                  ("d-fr-1-s0", 77, "orage", "N", "", "orageux"), ("d-fr-1-s0", 90, "neige", "N", "", "neige"),
                  ("e-fr-1-s0", 77, "orage", "N", "", "orageux"), ("e-fr-1-s0", 90, "neige", "N", "", "neige"),
                  ("e-fr-1-s0", 99, "montagne", "N", "", "montagne"),
                  ("f-fr-1-s0", 18, "travail", "A", "N", "travailler"), ("f-fr-1-s0", 222, "transport", "B", "", "transport"),
                  ("g-fr-1-s0", 19, "travail", "A", "N", "travailler"), ("g-fr-1-s0", 222, "transport", "B", "", "transport"))
    assert set(st.find(table, PATTERNS)["sentence_id"]) == {"a-fr-1-s0", "d-fr-1-s0", "f-fr-1-s0"}


def test_remove_words_sentence_and_cell():
    found = spans(("79170-fr-1-s4", 5, "eaux", "N", "", "eau"), ("79170-fr-1-s4", 20, "baignade", "A", "N", "se baigner"))
    table = words(("79170", "N", "env", "eau", 3), ("79170", "A", "rep", "se baigner", 1),
                  ("79170", "NxA", "env", "eau", 1), ("79170", "NxA", "rep", "se baigner", 1))
    c, w = st.remove([commune(N=3, A=1, NxA=1)], table, found)
    assert c == [commune(N=2, phrases=29, phrases_pid=0)]
    assert w.values.tolist() == [["79170", "N", "env", "eau", 2]]


def test_remove_stops_when_the_files_differ():
    with pytest.raises(SystemExit):
        st.remove([commune(N=1)], words(("79170", "N", "env", "neige", 1)),
                  spans(("79170-fr-1-s4", 5, "eaux", "N", "", "eau")))


def test_pattern_file():
    patterns = st.load_patterns()
    assert (27, 58) in patterns["urbaine", "villes"]
    assert all(len(s) <= len(w) for w, starts in patterns.items() for s in starts)
