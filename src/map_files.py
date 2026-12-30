"""Files for the interactive map, without the "Climat" sections (run after run_all_communes.py).

Many articles contain the same standard paragraph on the climate (weather station,
temperatures). Its words are coded N correctly, but they say nothing about the
commune: in departments 69 and 70 they are 68 % and 80 % of the N words. Here the
sentences of the sections "Climat" are left out of every count (words, sentences, cells).
Nothing is downloaded or coded again.

Output, in data/processed/all_communes/map/ and together in carte_ludovic.zip:
    communes_carte_corrige.json   same columns as communes_carte.json + phrases_total
    mots_communes.csv             insee, case, type, mot, nombre
    LISEZMOI.txt                  meaning of the columns

Usage:
    python src/map_files.py
    python src/map_files.py --only 69 70      # test on some departments (output in map_test/)
"""

import argparse
import sys
import zipfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pid_matrix as pm             # noqa: E402

ALL = Path(__file__).resolve().parent.parent / "data" / "processed" / "all_communes"
CLIMATE = r"^climat"                # title of the section, any case
CODES = ["N", "C", "B", "E", "A", "R"]
CELLS = [e + "x" + r for e in "NCB" for r in "EAR"]

README = """Fichiers pour la carte interactive (sans les sections "Climat")

communes_carte_corrige.json : memes colonnes que communes_carte.json, a mettre a sa place.
  phrases, N, C, B, E, A, R, phrases_pid et les 9 cases (NxE ... BxR) sont comptes sans
  les phrases des sections "Climat". Les totaux sont donc un peu plus petits qu'avant.
  phrases_total = nombre de phrases de l'article entier (information seulement).
  Taux : 100 * N / phrases, avec la colonne phrases de ce fichier.

  Limite de N : d'autres paragraphes types restent, inegaux selon les regions (par exemple
  "Paysages" dans le Pas-de-Calais, "Risques majeurs" en Gironde). Comparer N entre
  regions avec prudence.
  8 communes n'ont pas de lat / lon.

mots_communes.csv : les mots trouves dans chaque commune (UTF-8, separateur virgule).
  insee   code INSEE, a lire comme du texte
  case    N, C, B, E, A, R (tous les mots du code) ou NxE ... BxR (mots d'une case PID)
  type    env = mot d'environnement, rep = mot de reponse
  mot     entree de la liste de mots-cles (forme de base : "foret" pour "forets")
  nombre  nombre d'occurrences, sans les sections "Climat"
  Pour une region ou un departement : additionner nombre par (case, type, mot).
  Ne pas additionner les 9 cases entre elles : un meme mot peut etre dans plusieurs cases.
"""


def words_of_cell(text: str) -> list:
    """'visiter 3; courir 1' -> [('visiter', 3), ('courir', 1)]"""
    return [(w, int(n)) for w, n in (item.rsplit(" ", 1) for item in text.split("; "))] if text else []


def department(d: str) -> tuple:
    """(counts per commune, words per commune, check table with the climate sections)"""
    sents = pd.read_parquet(ALL / "sentences" / f"dept_{d}.parquet",
                            columns=["sentence_id", "insee", "langue", "section_titre"])
    spans = pd.read_csv(ALL / "spans" / f"dept_{d}.csv", dtype={"pid": str, "sentence_id": str})
    spans["pid"] = spans["pid"].fillna("")
    total = sents.groupby("insee").size().rename("phrases_total").to_frame()
    check = total.join(spans.join(sents.set_index("sentence_id")["insee"], on="sentence_id")
                       .groupby(["insee", "code"]).size().unstack(fill_value=0).reindex(columns=CODES, fill_value=0))

    climate = sents["section_titre"].fillna("").str.strip().str.contains(CLIMATE, case=False)
    kept = sents[~climate]
    spans = spans[spans["sentence_id"].isin(kept["sentence_id"])]
    located = spans.join(kept.set_index("sentence_id")["insee"], on="sentence_id")

    out = total.join(kept.groupby("insee").size().rename("phrases"))
    out = out.join(located.groupby(["insee", "code"]).size().unstack(fill_value=0)
                   .reindex(columns=CODES, fill_value=0))
    linked = located[located["code"].isin(list("EAR")) & ~located["pid"].isin(["", "0"])]
    out["phrases_pid"] = linked.groupby("insee")["sentence_id"].nunique()

    m = pm.corpus_matrices(spans, kept[["sentence_id", "insee", "langue"]])
    m = m[(m["environment"] != "-") & (m["response"] != "-")]
    m["case"] = m["environment"] + "x" + m["response"]
    out = out.join(m.pivot(index="insee", columns="case", values="sentences").reindex(columns=CELLS))
    out = out.fillna(0).astype(int)

    located["mot"] = located["entry"].replace({"any value in °C (rule I6)": "°C value"})
    w = located.groupby(["insee", "code", "mot"]).size().rename("nombre").reset_index()
    w = w.rename(columns={"code": "case"})
    w["type"] = w["case"].map(lambda c: "env" if c in "NCB" else "rep")
    rows = [(r.insee, r.case, kind, mot, n)
            for r in m[m["sentences"] > 0].itertuples()
            for kind, text in (("env", r.environment_keywords), ("rep", r.response_keywords))
            for mot, n in words_of_cell(text)]
    columns = ["insee", "case", "type", "mot", "nombre"]
    words = pd.concat([w[columns], pd.DataFrame(rows, columns=columns)], ignore_index=True)
    return out, words, check


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", nargs="*", help="some departments only (e.g. 69 70)")
    args = ap.parse_args()
    depts = sorted(p.stem[5:] for p in (ALL / "spans").glob("dept_*.csv"))
    if args.only:
        depts = [d for d in depts if d in args.only]
    if not depts:
        sys.exit(f"No coded department in {ALL / 'spans'}: run src/run_all_communes.py first.")

    parts = []
    for i, d in enumerate(depts, start=1):
        parts.append(department(d))
        print(f"dept {d} ({i}/{len(depts)})", flush=True)
    counts, words, check = (pd.concat(x) for x in zip(*parts))

    # the counts with the climate sections must be those of communes_summary_fr.csv
    summary = pd.read_csv(ALL / "communes_summary_fr.csv", dtype={"insee": str, "dept": str}).set_index("insee")
    if not args.only and set(summary.index) != set(counts.index):
        sys.exit("The communes differ from communes_summary_fr.csv: departments missing?")
    old = summary.loc[check.index, ["phrases"] + CODES].to_numpy()
    if (old != check[["phrases_total"] + CODES].fillna(0).to_numpy()).any():
        sys.exit("The counts differ from communes_summary_fr.csv: run src/run_all_communes.py --steps pid")

    meta = summary[["name", "dept", "pop", "lat", "lon"]].copy()
    titles = pd.read_csv(ALL / "titles_fr.csv", dtype=str).drop_duplicates("insee").set_index("insee")["titre"]
    meta["name"] = meta["name"].fillna(titles.str.replace(r" \(.*\)$", "", regex=True))
    meta["pop"] = meta["pop"].astype("Int64")
    meta[["lat", "lon"]] = meta[["lat", "lon"]].round(5)
    carte = meta.join(counts, how="inner").sort_index().reset_index()

    folder = ALL / ("map_test" if args.only else "map")
    folder.mkdir(exist_ok=True)
    carte.to_json(folder / "communes_carte_corrige.json", orient="records", force_ascii=False)
    words.sort_values(["insee", "case", "type", "nombre"], ascending=[True, True, True, False]).to_csv(
        folder / "mots_communes.csv", index=False, encoding="utf-8")
    (folder / "LISEZMOI.txt").write_text(README, encoding="utf-8")
    archive = folder / "carte_ludovic.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("communes_carte_corrige.json", "mots_communes.csv", "LISEZMOI.txt"):
            z.write(folder / name, name)

    before, after = summary.loc[counts.index, CODES].sum(), counts[CODES].sum()
    print(f"\n{len(carte):,} communes, {counts['phrases'].sum():,} sentences kept of "
          f"{counts['phrases_total'].sum():,}, {len(words):,} rows of words")
    print("words removed with the climate sections: "
          + ", ".join(f"{c} {100 * (1 - after[c] / before[c]):.1f} %" for c in CODES if before[c]))
    print("sentences with a PID cell: "
          f"{summary.loc[counts.index, 'phrases_pid'].sum():,} -> {counts['phrases_pid'].sum():,}")
    print(f"-> {archive} ({archive.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
