"""Code the French Wikipedia article of every French commune with Upgrade new (paper 2).

Pipeline, department by department, French only:

    communes   data/processed/communes.csv            (src/wikidata_communes.py, run if missing)
    titles     <out>/titles_fr.csv                    French article title of each commune (Wikidata sitelinks)
    text       <out>/corpus/dept_XX.parquet           plain text of the articles (MediaWiki API)
    sentences  <out>/sentences/dept_XX.parquet        one row per sentence (src/split_sentences.py)
    code       <out>/spans/dept_XX.csv                Upgrade new spans (src/upgrade_new.py)
    pid        <out>/pid_matrices_fr.csv              one PID matrix per commune (src/pid_matrix.py)
               <out>/communes_summary_fr.csv          one row per commune: sentences, spans per code, PID cells
               <out>/run_report.txt                   counts, failures, timings

<out> = data/processed/all_communes (not versioned, like all of data/processed).

Usage:
    python src/run_all_communes.py --check              # check that everything is ready (builds communes.csv if missing)
    python src/run_all_communes.py --only 70            # test on one department (Haute-Saône)
    python src/run_all_communes.py                      # all departments (the text step takes hours)
    python src/run_all_communes.py --steps code pid     # redo only some steps
    python src/run_all_communes.py --force              # redo the department files that already exist

Resuming: every step writes one file per department and skips the departments
whose file already exists; each article is cached in data/processed/wikipedia_cache/fr/.
An interrupted run (Ctrl+C, lost connection, sleep) resumes where it stopped:
just run the same command again. When the internet connection is lost, the script
waits until it is back (up to 12 hours) and goes on by itself. On Windows it also
keeps the PC from going to sleep by itself while it runs (closing the lid or
choosing "Sleep" still stops it).

Upgrade new must be the version of the paper: the script stops if
schema/upgrade_new_filter.json (filters F1 and F5, learned on the development
cities) is missing.
"""

import argparse
import ctypes
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import keyword_coder as kc          # noqa: E402
import pid_matrix as pm             # noqa: E402
import split_sentences as ss        # noqa: E402
import upgrade_new as un            # noqa: E402
import wikidata_communes as wc      # noqa: E402
import wikipedia_text as wt         # noqa: E402
import wikipedia_titles as wti      # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
COMMUNES = ROOT / "data" / "processed" / "communes.csv"
OUT = ROOT / "data" / "processed" / "all_communes"
TITLES_CACHE = ROOT / "data" / "processed" / "titles_cache_fr_all.json"
CACHE_DIR = str(ROOT / "data" / "processed" / "wikipedia_cache")
LANG = "fr"
EXPECTED_COMMUNES = 34875
MAX_ROUNDS = 3               # rounds of tries of a request, connection checked in between
MAX_FAILURES = 3             # articles failed in a row before stopping
MAX_WAIT_HOURS = 12          # wait for a lost connection
STEPS = ["titles", "text", "sentences", "code", "pid"]
RESPONSE = ["E", "A", "R"]
CODES = ["N", "C", "B", "E", "A", "R"]


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def dept_of(insee: str) -> str:
    """Department code of an INSEE code: 2 characters, 3 for overseas (97x)."""
    return insee[:3] if insee.startswith("97") else insee[:2]


# --- checks ------------------------------------------------------------------------------

def check_ready(need_network: bool) -> list:
    """List of problems that would stop the run (empty = ready)."""
    problems = []
    filt = un.load_filter()
    if not un.FILTER_FILE.exists():
        problems.append(f"{un.FILTER_FILE.relative_to(ROOT)} missing: Upgrade new would run without F1/F5. "
                        "Copy the file from the 39-city benchmark into schema/ and commit it.")
    elif not filt.get("drop_entries"):
        problems.append(f"{un.FILTER_FILE.name} has no learned entry (expected projet, proposition).")
    try:
        un.nlp()
    except SystemExit as e:
        problems.append(str(e))
    if not kc.LIST_PATH.exists():
        problems.append(f"keyword list {kc.LIST_PATH} missing")
    if need_network:
        info = {"action": "query", "meta": "siteinfo", "format": "json"}
        services = [("Wikidata", wti.API, info), ("Wikipedia", wt.API.format(lang=LANG), info)]
        if not COMMUNES.exists():
            services.append(("Wikidata Query Service", wc.ENDPOINT,
                             {"query": "SELECT ?x WHERE { wd:Q90 wdt:P374 ?x }", "format": "json"}))
        for name, url, params in services:
            try:
                r = requests.get(url, params=params, timeout=60, headers={"User-Agent": wt.user_agent()})
                if r.status_code != 200:
                    problems.append(f"{name} answers HTTP {r.status_code}: {wc.plain(r.text)}")
            except requests.RequestException as e:
                problems.append(f"{name} unreachable ({type(e).__name__}): check internet / VPN / HTTPS_PROXY")
    return problems


def load_communes() -> pd.DataFrame:
    if not COMMUNES.exists():
        log(f"{COMMUNES.relative_to(ROOT)} missing: running src/wikidata_communes.py")
        if subprocess.run([sys.executable, str(ROOT / "src" / "wikidata_communes.py")], cwd=ROOT).returncode:
            sys.exit("The list of communes could not be built (see the message above).")
    df = pd.read_csv(COMMUNES, dtype={"insee": str, "qid": str}, encoding="utf-8")
    df["dept"] = df["insee"].map(dept_of)
    if len(df) != EXPECTED_COMMUNES:
        log(f"WARNING: {len(df)} communes in communes.csv, {EXPECTED_COMMUNES} expected "
            "(COG 2026). Check with src/check_cog.py before using the results.")
    return df


# --- network and sleep -------------------------------------------------------------------

def keep_awake() -> None:
    """Windows: no automatic sleep while the script runs (the screen may turn off)."""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def online() -> bool:
    """True when Wikipedia answers, whatever the answer."""
    try:
        requests.get(wt.API.format(lang=LANG), params={"action": "query", "meta": "siteinfo", "format": "json"},
                     headers={"User-Agent": wt.user_agent()}, timeout=30)
        return True
    except requests.RequestException:
        return False


def wait_online() -> None:
    """Return when the connection is back; stop the script after MAX_WAIT_HOURS."""
    if online():
        return
    start = time.time()
    log(f"connection lost: waiting for it to come back (at most {MAX_WAIT_HOURS} h, Ctrl+C to stop)")
    while not online():
        if time.time() - start > MAX_WAIT_HOURS * 3600:
            sys.exit("Stopped: no connection. Run the same command again to resume.")
        time.sleep(30)
    log(f"connection back after {(time.time() - start) / 60:.0f} min, going on")


def persistent(fetch, progress=lambda: 0):
    """Call fetch(); after a failure wait for the connection and try again. Gives up (RuntimeError)
    after MAX_ROUNDS failures without progress."""
    rounds, before = 0, progress()
    while True:
        try:
            return fetch()
        except RuntimeError:
            now = progress()
            rounds, before = (1 if now > before else rounds + 1), now
            if rounds >= MAX_ROUNDS:
                raise
            wait_online()


# --- steps -------------------------------------------------------------------------------

def step_titles(communes: pd.DataFrame, force: bool) -> pd.DataFrame:
    path = OUT / "titles_fr.csv"
    cache = wti.load_cache(str(TITLES_CACHE))
    qids = communes["qid"].dropna().unique().tolist()
    try:
        sitelinks = persistent(lambda: wti.get_sitelinks(qids, [LANG], cache, str(TITLES_CACHE)),
                               progress=lambda: len(cache))
    except RuntimeError as e:
        sys.exit(f"Stopped: {e}\nRun the same command again to resume.")
    titles = wti.build_titles(communes, sitelinks, [LANG])
    titles = titles.drop_duplicates(["insee", "langue"])
    path.parent.mkdir(parents=True, exist_ok=True)
    titles.sort_values("insee").to_csv(path, index=False, encoding="utf-8")
    log(f"titles: {len(titles)} French articles for {len(communes)} communes "
        f"({len(communes) - titles['insee'].nunique()} without article) -> {path.name}")
    return titles


def step_text(dept: str, titles: pd.DataFrame, communes: pd.DataFrame, session, force: bool, failures: list):
    path = OUT / "corpus" / f"dept_{dept}.parquet"
    if path.exists() and not force:
        return pd.read_parquet(path), 0
    t = titles[titles["insee"].map(dept_of) == dept]
    records, downloaded, in_a_row = {}, 0, 0
    for n, (_, row) in enumerate(t.iterrows(), start=1):
        try:
            record, fresh = persistent(lambda: wt.get_page(row, session, CACHE_DIR))
        except RuntimeError as e:
            failures.append((row["insee"], row["titre"], str(e)))
            in_a_row += 1
            if in_a_row >= MAX_FAILURES:
                sys.exit(f"Stopped: {in_a_row} articles in a row failed. Check internet / VPN, then run the "
                         "same command again (the articles already downloaded are kept).")
            continue
        in_a_row = 0
        records[(row["insee"], row["langue"])] = record
        if fresh:
            downloaded += 1
            time.sleep(wt.PAUSE)
        if n % 100 == 0:
            log(f"  dept {dept}: {n}/{len(t)} articles ({downloaded} downloaded)")
    if any(f[0] in set(t["insee"]) for f in failures):
        log(f"  dept {dept}: some articles failed, department not saved; rerun to retry them")
        return pd.DataFrame(), downloaded
    corpus = wt.build_corpus(t, communes, records)
    path.parent.mkdir(parents=True, exist_ok=True)
    corpus.to_parquet(path, index=False)
    return corpus, downloaded


def step_sentences(dept: str, corpus: pd.DataFrame, force: bool) -> pd.DataFrame:
    path = OUT / "sentences" / f"dept_{dept}.parquet"
    if path.exists() and not force:
        return pd.read_parquet(path)
    sentences = ss.build_sentences(corpus) if not corpus.empty else ss.build_sentences(corpus.head(0))
    if not corpus.empty:
        ss.check_sentences(sentences, corpus)
    path.parent.mkdir(parents=True, exist_ok=True)
    sentences.to_parquet(path, index=False)
    return sentences


def step_code(dept: str, sentences: pd.DataFrame, kw: dict, filt: dict, force: bool) -> pd.DataFrame:
    path = OUT / "spans" / f"dept_{dept}.csv"
    if path.exists() and not force:
        return pd.read_csv(path, dtype={"pid": str, "sentence_id": str})
    spans = un.code_sentences(sentences[["sentence_id", "text"]], kw, filt) if len(sentences) else \
        pd.DataFrame(columns=["sentence_id", "start", "end", "text", "code", "pid", "entry", "tag", "src",
                              "kind", "method"])
    path.parent.mkdir(parents=True, exist_ok=True)
    spans.to_csv(path, index=False, encoding="utf-8")
    return spans


def step_pid(depts: list, communes: pd.DataFrame) -> None:
    sent_parts, span_parts = [], []
    for d in depts:
        sp, cp = OUT / "sentences" / f"dept_{d}.parquet", OUT / "spans" / f"dept_{d}.csv"
        if sp.exists() and cp.exists():
            sent_parts.append(pd.read_parquet(sp, columns=["sentence_id", "insee", "langue"]))
            span_parts.append(pd.read_csv(cp, dtype={"pid": str, "sentence_id": str}))
    if not sent_parts:
        log("pid: nothing coded yet")
        return
    sentences = pd.concat(sent_parts, ignore_index=True)
    spans = pd.concat(span_parts, ignore_index=True)
    spans["pid"] = spans["pid"].fillna("")
    log(f"pid: {len(sentences):,} sentences, {len(spans):,} spans, "
        f"{sentences['insee'].nunique():,} communes")
    matrices = pm.corpus_matrices(spans, sentences)
    matrices.to_csv(OUT / "pid_matrices_fr.csv", index=False, encoding="utf-8")

    # one row per commune: sentences, spans per code, sentences with a PID cell
    spans = spans.join(sentences.set_index("sentence_id")["insee"], on="sentence_id")
    summary = sentences.groupby("insee").size().rename("phrases").to_frame()
    summary = summary.join(spans.pivot_table(index="insee", columns="code", values="start",
                                             aggfunc="size", fill_value=0).reindex(columns=CODES, fill_value=0))
    linked = spans[spans["code"].isin(RESPONSE) & ~spans["pid"].isin(["", "0"])]
    summary["phrases_pid"] = linked.groupby("insee")["sentence_id"].nunique()
    summary = summary.fillna(0).astype(int).reset_index()
    meta = communes[["insee", "name", "dept", "pop", "lat", "lon"]]
    summary = meta.merge(summary, on="insee", how="right")
    summary.to_csv(OUT / "communes_summary_fr.csv", index=False, encoding="utf-8")
    log("pid: saved pid_matrices_fr.csv and communes_summary_fr.csv")


# --- main --------------------------------------------------------------------------------

def main() -> None:
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", nargs="*", help="restrict to these departments (e.g. 70 2A 971)")
    ap.add_argument("--steps", nargs="*", choices=STEPS, default=STEPS)
    ap.add_argument("--force", action="store_true", help="redo the files that already exist")
    ap.add_argument("--check", action="store_true", help="check that everything is ready and stop")
    args = ap.parse_args()

    need_network = bool({"titles", "text"} & set(args.steps))
    problems = check_ready(need_network)
    if problems:
        print("Not ready:\n- " + "\n- ".join(problems))
        sys.exit(1)
    filt = un.load_filter()
    log(f"ready: Upgrade new with F1 = {filt['drop_entries']}, F5 = {filt.get('drop_entry_forms', [])}")
    communes = load_communes()
    depts = sorted(communes["dept"].unique())
    if args.only:
        unknown = set(args.only) - set(depts)
        if unknown:
            sys.exit(f"unknown departments: {sorted(unknown)}")
        depts = [d for d in depts if d in args.only]
        communes_run = communes[communes["dept"].isin(depts)]
    else:
        communes_run = communes
    log(f"{len(communes_run):,} communes in {len(depts)} departments")
    if args.check:
        print("Everything is ready.")
        return

    keep_awake()
    OUT.mkdir(parents=True, exist_ok=True)
    t0, failures, timings = time.time(), [], {}
    per_dept = {"titles", "text", "sentences", "code"} & set(args.steps)
    if per_dept:
        titles = step_titles(communes_run, args.force) if {"titles", "text"} & set(args.steps) \
            else pd.read_csv(OUT / "titles_fr.csv", dtype=str)
        titles = titles[titles["insee"].isin(communes_run["insee"])]
        kw = kc.load_list()
        session = requests.Session()
        for i, d in enumerate(depts, start=1):
            td = time.time()
            if "text" in args.steps or not (OUT / "corpus" / f"dept_{d}.parquet").exists():
                corpus, downloaded = step_text(d, titles, communes, session, args.force, failures)
            else:
                corpus, downloaded = pd.read_parquet(OUT / "corpus" / f"dept_{d}.parquet"), 0
            if any(dept_of(f[0]) == d for f in failures):
                continue
            sentences = step_sentences(d, corpus, args.force and "sentences" in args.steps)
            spans = step_code(d, sentences, kw, filt, args.force and "code" in args.steps) \
                if "code" in args.steps else pd.DataFrame()
            timings[d] = time.time() - td
            done = time.time() - t0
            eta = done / i * (len(depts) - i)
            log(f"dept {d} ({i}/{len(depts)}): {len(corpus)} articles ({downloaded} downloaded), "
                f"{len(sentences):,} sentences, {len(spans):,} spans | elapsed {done / 60:.0f} min, "
                f"left about {eta / 60:.0f} min")
    if "pid" in args.steps:
        step_pid(depts, communes)

    report = [f"run of {time.strftime('%Y-%m-%d %H:%M')}, {(time.time() - t0) / 60:.1f} min",
              f"departments: {len(depts)}, communes: {len(communes_run)}",
              f"Upgrade new filter: {un.FILTER_FILE.name}, F1 = {filt['drop_entries']}",
              f"failed articles: {len(failures)}"] + [f"  {a} {b}: {c}" for a, b, c in failures[:200]]
    (OUT / "run_report.txt").write_text("\n".join(report), encoding="utf-8")
    log("\n".join(report[:4]))
    if failures:
        log("Some articles failed (network): run the same command again to retry them.")


if __name__ == "__main__":
    main()
