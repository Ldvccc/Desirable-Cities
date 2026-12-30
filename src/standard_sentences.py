"""Remove the standard sentences from the map data (called by update_carte.py).

Many articles share sentences copied word for word. Their words are coded correctly but say nothing
about the commune. schema/standard_sentences.csv lists those that are left out of the map:
    general    same text everywhere ("Le radon ... peut constituer une source significative ...")
    negative   the commune does NOT have it ("Elle est située hors unité urbaine" is coded "urbain")
    fill-in    fixed wording with a figure or fact of the commune, that decided alone where a word is
               frequent: travel to work, dangerous goods, trade, housing census, natural disaster orders,
               clay risk, property tax, workers, river basin, smoking bans (docs/revue_mots.csv)
The other fill-in sentences (protected natural areas, protected monuments ...) are kept. docs/phrases_types.csv has the full review, these kept sentences included.

The text of the sentences is not needed. A copied sentence is recognised by its coded words (`words`,
in lower case, all of them, in this order) and their exact positions in the sentence (`starts`).
`starts` can stop early: the next words are then at any position (figures move them). Empty: all free.

For each sentence found, its words are taken out of N ... R, of the cells NxE ... BxR and of the word
list, and the sentence out of `phrases`.
"""

import json
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pid_matrix as pm                                   # noqa: E402
from map_files import CELLS, CODES, words_of_cell         # noqa: E402

PATTERNS = Path(__file__).resolve().parent.parent / "schema" / "standard_sentences.csv"
# Standard sentence placed in a "Climat" section: map_files.py has already removed it.
ALREADY_REMOVED = {"17437-fr-241337136-s45"}
COLUMNS = ["sentence_id", "start", "text", "code", "pid", "entry"]


def load_patterns(path: Path = PATTERNS) -> dict:
    """{words: [starts, ...]}, starts being the positions of the first words only, or ()."""
    table = pd.read_csv(path, dtype=str, keep_default_na=False)
    patterns = {}
    for w, s in zip(table["words"], table["starts"]):
        patterns.setdefault(tuple(w.split("|")), []).append(tuple(map(int, s.split("|"))) if s else ())
    return patterns


def load_spans(source: Path) -> pd.DataFrame:
    """Coded words, from one file (data/results/spans_fr.csv.gz) or a folder of dept_XX.csv."""
    files = sorted(source.glob("dept_*.csv")) if source.is_dir() else [source]
    if not files or not files[0].exists():
        sys.exit(f"Coded words not found: {source}")
    types = {c: str for c in COLUMNS if c != "start"}
    return pd.concat([pd.read_csv(f, usecols=COLUMNS, dtype=types, engine="pyarrow") for f in files],
                     ignore_index=True)


def find(spans: pd.DataFrame, patterns: dict) -> pd.DataFrame:
    """Coded words of the standard sentences only."""
    word = spans["text"].astype(object).str.lower()
    number = pd.Series(pd.factorize(spans["sentence_id"])[0], index=spans.index)
    near = word.isin({w for words in patterns for w in words})
    others = number[~near].unique()                       # a sentence with any other coded word is not standard
    part = spans[near & ~number.isin(others)]
    part = part.assign(word=word, number=number).sort_values(["number", "start"])
    sentences = {}
    for n, w, s in zip(part["number"].tolist(), part["word"].tolist(), part["start"].tolist()):
        words, starts = sentences.setdefault(n, ([], []))
        words.append(w)
        starts.append(s)
    keep = {n for n, (w, s) in sentences.items()
            if any(tuple(s[:len(p)]) == p for p in patterns.get(tuple(w), []))}
    part = part[part["number"].isin(keep) & ~part["sentence_id"].isin(ALREADY_REMOVED)]
    return part.drop(columns=["word", "number"])


def cells(found: pd.DataFrame) -> tuple:
    """(sentences per insee and cell, words per insee, cell, type and word) of the sentences with a link."""
    linked = found[found["code"].isin(list("EAR")) & ~found["pid"].fillna("").isin(["", "0"])]
    if linked.empty:
        return Counter(), Counter()
    spans = found.assign(pid=found["pid"].fillna(""))[found["sentence_id"].isin(linked["sentence_id"])]
    sentences = spans[["sentence_id"]].drop_duplicates()
    sentences = sentences.assign(insee=sentences["sentence_id"].str.split("-").str[0], langue="fr")
    m = pm.corpus_matrices(spans, sentences)
    m = m[(m["environment"] != "-") & (m["response"] != "-") & (m["sentences"] > 0)]
    count, words = Counter(), Counter()
    for r in m.itertuples():
        cell = r.environment + "x" + r.response
        count[r.insee, cell] += r.sentences
        for kind, text in (("env", r.environment_keywords), ("rep", r.response_keywords)):
            for w, n in words_of_cell(text):
                words[r.insee, cell, kind, w] += n
    return count, words


def remove(communes: list, words: pd.DataFrame, found: pd.DataFrame) -> tuple:
    """(communes, words) without the sentences found; stops if the files are not from the same run."""
    found = found.assign(insee=found["sentence_id"].str.split("-").str[0])
    sentences = found.groupby("insee")["sentence_id"].nunique()
    codes = Counter(zip(found["insee"].tolist(), found["code"].tolist()))
    linked = found[found["code"].isin(list("EAR")) & ~found["pid"].fillna("").isin(["", "0"])]
    pid = linked.groupby("insee")["sentence_id"].nunique()
    in_cells, minus = cells(found[COLUMNS])
    entry = found["entry"].replace({"any value in °C (rule I6)": "°C value"})
    minus.update((i, c, "env" if c in "NCB" else "rep", w)
                 for i, c, w in zip(found["insee"].tolist(), found["code"].tolist(), entry.tolist()))

    taken = pd.Series([minus.get(k, 0) for k in zip(*(words[k].tolist() for k in ("insee", "case", "type", "mot")))],
                      index=words.index, dtype=int)
    left = words["nombre"] - taken
    out = []
    for c in communes:
        i = c["insee"]
        new = {**c, "phrases": c["phrases"] - int(sentences.get(i, 0))}
        new.update({k: c[k] - codes[i, k] for k in CODES} | {k: c[k] - in_cells[i, k] for k in CELLS})
        if "phrases_pid" in c:
            new["phrases_pid"] = c["phrases_pid"] - int(pid.get(i, 0))
        out.append(new)
    wrong = [c["insee"] for c in out if c["phrases"] <= 0 or min(c[k] for k in CODES + CELLS) < 0]
    if taken.sum() != sum(minus.values()) or (left < 0).any() or wrong:
        sys.exit("Standard sentences: the coded words and the map data do not come from the same run.")
    return out, words.assign(nombre=left)[left > 0]


def correct(raw: Path, source: Path) -> None:
    """Correct communes_carte.json and mots_communes.csv in the folder raw."""
    carte, mots = raw / "communes_carte.json", raw / "mots_communes.csv"
    communes = json.loads(carte.read_text(encoding="utf-8"))
    words = pd.read_csv(mots, dtype={"insee": str}, keep_default_na=False)
    found = find(load_spans(source), load_patterns())
    new, words = remove(communes, words, found)
    carte.write_text(json.dumps(new, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    words.to_csv(mots, index=False, encoding="utf-8")
    total = {k: (sum(c[k] for c in communes), sum(c[k] for c in new)) for k in CODES}
    print(f"Standard sentences: {found['sentence_id'].nunique():,} removed. "
          + ", ".join(f"{k} {a:,} -> {b:,}" for k, (a, b) in total.items()), flush=True)
