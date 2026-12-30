# Results: all French communes coded with Upgrade new

French Wikipedia articles of the **34,875 communes** (INSEE COG 2026), downloaded on 29-30 December 2026 and coded
with the free algorithm Upgrade new (`src/upgrade_new.py`, list v3, `schema/upgrade_new_filter.json`):
**3,308,721 sentences, 3,780,845 coded words**, no failed article. Produced by `src/run_all_communes.py`.

Codes: N natural, C cultural, B constructural (environments); E emotions, A actions, R reflections (responses).

| File | Content |
|---|---|
| `communes_summary_fr.csv` | one row per commune: population, position, sentences (`phrases`), words per code, sentences with a PID cell (`phrases_pid`) |
| `pid_matrices_fr.csv.gz` | 16 rows per commune: sentences and share of each environment x response cell, with its keywords (`-` = none) |
| `spans_fr.csv.gz` | every coded word: sentence, position, text, code, linked environments (`pid`), list entry, tag, department |
| `map_data.zip` | data of the interactive map, **without the "Climat" sections**: counts per commune (JSON), exact word lists (CSV), LISEZMOI (`src/map_files.py`) |
| `run_report.txt` | report of the run |

Reading the files (pandas opens the `.gz` files directly):

    import pandas as pd
    spans = pd.read_csv("data/results/spans_fr.csv.gz", dtype={"sentence_id": str, "pid": str, "dept": str})
    spans["insee"] = spans["sentence_id"].str.split("-").str[0]

## Read before using

- Read `insee` and `dept` as **text** (`01004`, `2A004`).
- Compare communes with rates (per sentence), not raw counts: counts follow the length of the article.
- **N is inflated by standard paragraphs.** The sections "Climat" hold 58 % of the N words. `map_data.zip` leaves them
  out; the other files keep them. The map (`carte/`) also leaves out
  the most common standard sentences copied from one article to another (`schema/standard_sentences.csv`), removed by
  `src/standard_sentences.py` when it is built: they are still in all the files here, `map_data.zip` included. Other standard paragraphs remain (e.g. "Paysages" in Pas-de-Calais, "Risques
  majeurs" in Gironde): compare N between regions with caution. PID cells are hardly affected.
- A sentence can be in several PID cells: do not add the cells, use `phrases_pid`.
- The algorithm was evaluated on sentences of large cities only (see `docs/big_cities_benchmark.csv`), not on villages.
- 10 communes have no `name` in the summary and 8 have no coordinates (names are completed in `map_data.zip`).

The full texts and sentences are not stored here (about 450 MB). `sentence_id` contains the Wikipedia revision
(`<insee>-fr-<revision>-s<n>`), so each article can be found again.
