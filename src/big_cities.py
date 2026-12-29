"""Benchmark of the free algorithms against Opus on the 3 largest cities of each region.

The keyword algorithms (Koinos only, Naive, Upgrade, Upgrade+) cost nothing; the
reference is the IA method with Claude Opus (llm_coder.py, prompt ia-v3), run
once on a random sample of sentences of each city through the Message Batches
API (about half price). Its answers go to the usual cache
(data/llm/llm_coder_answers.jsonl), so the algorithms can be improved and
scored again as often as needed at no cost.

Steps (run them in this order, from the repository root):

    python src/big_cities.py cities     # 1. Wikidata: the 3 most populated communes of each of the
                                        #    13 metropolitan regions -> data/big_cities/cities.csv
                                        #    (check the file; edit it by hand if needed)
    python src/big_cities.py fetch      # 2. French Wikipedia text of each city (free, cached)
                                        #    -> data/big_cities/articles/<insee>.json
    python src/big_cities.py sample     # 3. sentences, then 150 at random per city (fixed seed)
                                        #    -> data/big_cities/sample_sentences.csv
    python src/big_cities.py plan       # 4. what the Opus batch would send and cost (no call)
    python src/big_cities.py submit     # 5. send the batch to Opus (never above --max-cost, 10 $)
    python src/big_cities.py collect    # 6. later: fetch the answers when the batch has ended
    python src/big_cities.py split      # 7. one test city per region (fixed seed), the others for
                                        #    development -> data/big_cities/split.csv (never redrawn)
    python src/big_cities.py tune       # 8. learn the F1/F5 filters of Upgrade new on the development
                                        #    cities only -> schema/upgrade_new_filter.json
    python src/big_cities.py compare    # 9. score all algorithms against Opus, test and development
                                        #    cities apart -> docs/big_cities_benchmark.csv + summary
                                        #    (only the TEST score counts: the rules were tuned on dev)

Lyon is already coded in full by Opus (revision 241583218, in the cache): its
sample is drawn from that revision and costs nothing.

Budget: `submit` adds up the real cost of the answers already received (batch
price) and a worst-case estimate of what it is about to send (no prompt cache,
output 1.5 times the average of the Opus run on the pilot articles). If the
total would exceed --max-cost, it sends only the cities that fit; run `collect`,
then `submit` again: the real cost of the first part then replaces its estimate.

Needs ANTHROPIC_API_KEY in the project .env (steps 5 and 6 only).
"""
import argparse
import json
import random
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import unquote

import pandas as pd
import requests

import benchmark as bm
import compare_coders as cc
import compare_methods as methods_mod
import hybrid
import keyword_coder as kc
import llm_coder
import pid_matrix as pm
import split_sentences as ss
import wikipedia_text as wt

ROOT = kc.ROOT
DIR = ROOT / "data" / "big_cities"
CITIES = DIR / "cities.csv"
ARTICLES = DIR / "articles"
SAMPLE = DIR / "sample_sentences.csv"
BATCHES = DIR / "batches.json"
OUT = ROOT / "docs" / "big_cities_benchmark.csv"

MODEL = "claude-opus-5-5"
N_SENTENCES = 150
PER_REGION = 3
SEED = 2026
MAX_COST = 10.0
BATCH_DISCOUNT = 0.5            # Message Batches API: half price
PRICE = bm.PRICES[MODEL]        # $ per million tokens: input, output, cache read
MAX_TOKENS = 32000

# Lyon: already coded in full by Opus on this revision (data/reference/), reused at no cost.
REUSED = {"69123": methods_mod.ARTICLES["Lyon"]["path"]}

REGIONS = {
    "Auvergne-Rhône-Alpes": "01 03 07 15 26 38 42 43 63 69 73 74",
    "Bourgogne-Franche-Comté": "21 25 39 58 70 71 89 90",
    "Bretagne": "22 29 35 56",
    "Centre-Val de Loire": "18 28 36 37 41 45",
    "Corse": "2A 2B",
    "Grand Est": "08 10 51 52 54 55 57 67 68 88",
    "Hauts-de-France": "02 59 60 62 80",
    "Île-de-France": "75 77 78 91 92 93 94 95",
    "Normandie": "14 27 50 61 76",
    "Nouvelle-Aquitaine": "16 17 19 23 24 33 40 47 64 79 86 87",
    "Occitanie": "09 11 12 30 31 32 34 46 48 65 66 81 82",
    "Pays de la Loire": "44 49 53 72 85",
    "Provence-Alpes-Côte d'Azur": "04 05 06 13 83 84",
}
REGION_OF = {d: r for r, ds in REGIONS.items() for d in ds.split()}

WIKIDATA = "https://query.wikidata.org/sparql"
QUERY = """
SELECT ?commune ?communeLabel ?insee ?pop ?popDate ?article WHERE {
  { ?commune wdt:P31 wd:Q484170 . } UNION { VALUES ?commune { wd:Q90 } }
  ?commune wdt:P374 ?insee .
  FILTER NOT EXISTS { ?commune wdt:P576 ?dissolved . }
  ?commune p:P1082 ?st . ?st ps:P1082 ?pop .
  OPTIONAL { ?st pq:P585 ?popDate . }
  FILTER(?pop > 10000)
  OPTIONAL { ?article schema:about ?commune ; schema:isPartOf <https://fr.wikipedia.org/> . }
  OPTIONAL { ?commune rdfs:label ?communeLabel . FILTER(LANG(?communeLabel) = "fr") }
}
"""


# --- 1. cities -------------------------------------------------------------------------------

def department(insee: str) -> str:
    return insee[:3] if insee.startswith("97") else insee[:2]


def step_cities(args) -> None:
    print("Querying Wikidata (communes above 10,000 inhabitants)...")
    for attempt in range(1, 5):
        r = requests.get(WIKIDATA, params={"query": QUERY, "format": "json"},
                         headers={"User-Agent": wt.user_agent(), "Accept": "application/sparql-results+json"},
                         timeout=180)
        if r.status_code == 200:
            break
        print(f"  HTTP {r.status_code} (try {attempt})")
        time.sleep(10 * attempt)
    else:
        sys.exit("Wikidata did not answer; try again later.")
    rows = []
    for b in r.json()["results"]["bindings"]:
        g = lambda k: b[k]["value"] if k in b else None
        rows.append({"qid": g("commune").rsplit("/", 1)[-1], "name": g("communeLabel"), "insee": g("insee"),
                     "pop": float(g("pop")), "pop_date": g("popDate") or "", "article": g("article") or ""})
    df = pd.DataFrame(rows)
    # latest population statement of each commune (ties: the largest)
    df = df.sort_values(["qid", "pop_date", "pop"]).groupby("qid").tail(1)
    df["department"] = df["insee"].map(department)
    df["region"] = df["department"].map(REGION_OF)
    df = df[df["region"].notna()]
    df = df.sort_values(["region", "pop"], ascending=[True, False])
    df["rank"] = df.groupby("region").cumcount() + 1
    top = df[df["rank"] <= PER_REGION].copy()
    top["title"] = [unquote(a.rsplit("/wiki/", 1)[-1]).replace("_", " ") if a else "" for a in top["article"]]
    top["pop"] = top["pop"].astype(int)
    cols = ["region", "rank", "insee", "qid", "name", "pop", "pop_date", "title"]
    DIR.mkdir(parents=True, exist_ok=True)
    top[cols].to_csv(CITIES, index=False, encoding="utf-8")
    print(top[cols].to_string(index=False))
    missing = top[top["title"] == ""]
    if len(missing):
        print(f"\nWARNING: no French article for {', '.join(missing['name'])}: fill the title by hand.")
    print(f"\n{len(top)} cities in {top['region'].nunique()} regions -> {CITIES}")
    print("Check the list (populations come from Wikidata) and edit the file if needed.")


def load_cities() -> pd.DataFrame:
    if not CITIES.exists():
        sys.exit(f"{CITIES} not found: run `python src/big_cities.py cities` first.")
    return pd.read_csv(CITIES, dtype={"insee": str, "rank": int})


# --- 2. fetch --------------------------------------------------------------------------------

def article_path(insee: str) -> Path:
    return REUSED.get(insee, ARTICLES / f"{insee}.json")


def step_fetch(args) -> None:
    cities = load_cities()
    session = requests.Session()
    ARTICLES.mkdir(parents=True, exist_ok=True)
    for c in cities.itertuples(index=False):
        path = article_path(c.insee)
        if path.exists() and not args.refresh:
            print(f"  {c.name}: cached ({path.name})")
            continue
        params = {"action": "query", "format": "json", "formatversion": 2, "prop": "extracts|revisions",
                  "titles": c.title, "redirects": 1, "explaintext": 1, "exsectionformat": "wiki",
                  "rvprop": "ids|timestamp", "maxlag": 5}
        for attempt in range(1, 6):
            try:
                r = session.get(wt.API.format(lang="fr"), params=params,
                                headers={"User-Agent": wt.user_agent()}, timeout=60)
                data = r.json() if r.status_code == 200 else {}
                if data and "error" not in data:
                    break
                print(f"  {c.name}: HTTP {r.status_code} (try {attempt})")
            except (requests.RequestException, ValueError) as e:
                print(f"  {c.name}: {type(e).__name__} (try {attempt})")
            time.sleep(5 * attempt)
        else:
            print(f"  {c.name}: FAILED, run `fetch` again later")
            continue
        record = wt.parse_api_response(data, c.title)
        if record["missing"]:
            print(f"  {c.name}: no article titled {c.title!r}; correct the title in {CITIES.name}")
            continue
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        print(f"  {c.name}: revision {record['revision_id']}, {len(record['texte']):,} characters")
        time.sleep(wt.PAUSE)


# --- 3. sample -------------------------------------------------------------------------------

def city_sentences(insee: str) -> pd.DataFrame:
    path = article_path(insee)
    if not path.exists():
        sys.exit(f"article of {insee} not found: run `python src/big_cities.py fetch` first.")
    return cc.load_sentences(path, insee)


def step_sample(args) -> None:
    cities = load_cities()
    rows = []
    for c in cities.itertuples(index=False):
        sents = city_sentences(c.insee)
        rng = random.Random(f"{SEED}-{c.insee}")
        idx = sorted(rng.sample(range(len(sents)), min(args.n, len(sents))))
        pick = sents.iloc[idx].assign(city=c.name, region=c.region, n_article_sentences=len(sents))
        rows.append(pick)
        print(f"  {c.name:<22} {len(sents):>5} sentences -> {len(pick)} sampled")
    sample = pd.concat(rows, ignore_index=True)
    cols = ["sentence_id", "insee", "city", "region", "revision_id", "index", "section_titre", "section_type",
            "text", "n_article_sentences"]
    sample[cols].to_csv(SAMPLE, index=False, encoding="utf-8")
    print(f"{len(sample)} sentences from {sample['insee'].nunique()} cities -> {SAMPLE}")


def load_sample() -> pd.DataFrame:
    if not SAMPLE.exists():
        sys.exit(f"{SAMPLE} not found: run `python src/big_cities.py sample` first.")
    s = pd.read_csv(SAMPLE, dtype={"insee": str, "sentence_id": str}, keep_default_na=False)
    return s


# --- 4-6. Opus through the Message Batches API ---------------------------------------------

def all_requests(sample: pd.DataFrame) -> dict:
    """{insee: [(sentence ids, request)]} for the cities to send (Lyon is reused)."""
    out = {}
    for insee, g in sample.groupby("insee", sort=False):
        if insee in REUSED:
            continue
        out[insee] = llm_coder.build_requests(g.sort_values("index"), g["city"].iloc[0])
    return out


def custom_id(request: dict) -> str:
    return hybrid.cache_key(MODEL, request, llm_coder.PROMPT_VERSION)[:64]


def usage_cost(u: dict) -> float:
    pin, pout, pcache = PRICE
    c = (u.get("input", 0) * pin + u.get("cache_write", 0) * pin * 1.25 + u.get("output", 0) * pout
         + u.get("cache_read", 0) * pcache) / 1e6
    return c * (BATCH_DISCOUNT if u.get("batch") else 1.0)


def opus_mean_output() -> float:
    """Average output tokens per request of the Opus run on the pilot articles (from the cache)."""
    n = out = 0
    if llm_coder.CACHE.exists():
        for line in llm_coder.CACHE.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                if row["model"] == MODEL and row["prompt"] == llm_coder.PROMPT_VERSION:
                    n += 1
                    out += row["answer"].get("usage", {}).get("output", 0)
    return out / n if n else 2000.0


def worst_case(requests_: list, system_tokens: int, out_tokens: float) -> float:
    """Batch price, no prompt cache, output 1.5 times the average."""
    pin, pout, _ = PRICE
    tin = sum(system_tokens + len(json.dumps(r, ensure_ascii=False)) // 3 for r in requests_)
    return (tin * pin + 1.5 * out_tokens * len(requests_) * pout) / 1e6 * BATCH_DISCOUNT


def status_of(sample: pd.DataFrame):
    kw = kc.load_list()
    coder = llm_coder.make_coder(kw, MODEL, cache=llm_coder.CACHE, offline=True)
    reqs = all_requests(sample)
    spent, done, todo = 0.0, {}, {}
    for insee, items in reqs.items():
        for _, r in items:
            key = hybrid.cache_key(MODEL, r, llm_coder.PROMPT_VERSION)
            if key in coder.answers:
                spent += usage_cost(coder.answers[key].get("usage", {}))
                done.setdefault(insee, []).append(r)
            else:
                todo.setdefault(insee, []).append(r)
    return kw, reqs, spent, done, todo


def load_batches() -> dict:
    return json.loads(BATCHES.read_text(encoding="utf-8")) if BATCHES.exists() else {}


def pending_ids(batches: dict) -> set:
    return {cid for b in batches.values() if b.get("collected") is not True for cid in b["custom_ids"]}


def step_plan(args) -> None:
    sample = load_sample()
    kw, reqs, spent, done, todo = status_of(sample)
    system_tokens = len(llm_coder.system_prompt(kw)) // 3
    out = opus_mean_output()
    pending = pending_ids(load_batches())
    todo_list = [r for rs in todo.values() for r in rs if custom_id(r) not in pending]
    n_all = sum(len(v) for v in reqs.values())
    print(f"{sample['insee'].nunique()} cities, {len(sample)} sentences; Lyon reused from the cache.")
    print(f"Opus requests: {n_all} in all, {sum(len(v) for v in done.values())} answered, "
          f"{len(todo_list)} to send ({len(pending)} already in a pending batch).")
    print(f"Spent so far (real, batch price): ${spent:.2f}")
    print(f"To send, worst case (no prompt cache, output x1.5): ${worst_case(todo_list, system_tokens, out):.2f}")
    exp = worst_case(todo_list, system_tokens, out / 1.5)
    print(f"To send, without prompt cache and average output: ${exp:.2f}  (cache usually makes it lower)")
    print(f"Budget: ${args.max_cost:.2f}")


def step_submit(args) -> None:
    import anthropic
    sample = load_sample()
    kw, reqs, spent, done, todo = status_of(sample)
    batches = load_batches()
    pending = pending_ids(batches)
    system = llm_coder.system_prompt(kw)
    system_tokens = len(system) // 3
    out = opus_mean_output()
    budget = args.max_cost - spent
    chosen, committed, n_cities = [], 0.0, 0
    for insee, rs in todo.items():
        rs = [r for r in rs if custom_id(r) not in pending]
        if not rs:
            continue
        if args.cities and n_cities >= args.cities:
            break
        cost = worst_case(rs, system_tokens, out)
        if committed + cost > budget:
            print(f"  stop before {sample.loc[sample['insee'] == insee, 'city'].iloc[0]}: worst case "
                  f"${spent + committed + cost:.2f} > ${args.max_cost:.2f}")
            break
        chosen += rs
        committed += cost
        n_cities += 1
    if not chosen:
        print("Nothing to send (all answered, pending, or no budget left). Run `collect` or `plan`.")
        return
    print(f"Sending {len(chosen)} requests; spent ${spent:.2f}, this batch at most ${committed:.2f} "
          f"(worst case), budget ${args.max_cost:.2f}.")
    if not args.yes and input("Send? [y/N] ").strip().lower() != "y":
        print("Cancelled.")
        return
    hybrid.load_env()
    client = anthropic.Anthropic()
    params = lambda r: {
        "model": MODEL, "max_tokens": MAX_TOKENS,
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        "output_config": {"effort": llm_coder.EFFORT, "format": {"type": "json_schema", "schema": llm_coder.SCHEMA}},
        "messages": [{"role": "user", "content": json.dumps(r, ensure_ascii=False)}],
    }
    batch = client.beta.messages.batches.create(
        requests=[{"custom_id": custom_id(r), "params": params(r)} for r in chosen])
    batches[batch.id] = {"created": datetime.now().isoformat(timespec="seconds"), "requests": len(chosen),
                         "worst_case_usd": round(committed, 2), "custom_ids": [custom_id(r) for r in chosen]}
    BATCHES.write_text(json.dumps(batches, indent=1), encoding="utf-8")
    print(f"Batch {batch.id} sent ({batch.processing_status}). Run `python src/big_cities.py collect` "
          f"later (usually within an hour, at most 24 h).")


def step_collect(args) -> None:
    import anthropic
    sample = load_sample()
    kw, reqs, spent, done, todo = status_of(sample)
    by_id = {custom_id(r): r for rs in reqs.values() for _, r in rs}
    batches = load_batches()
    if not batches:
        print("No batch sent yet.")
        return
    hybrid.load_env()
    client = anthropic.Anthropic()
    coder = llm_coder.make_coder(kw, MODEL, cache=llm_coder.CACHE, offline=True)
    for bid, info in batches.items():
        if info.get("collected") is True:
            continue
        b = client.beta.messages.batches.retrieve(bid)
        counts = b.request_counts
        print(f"Batch {bid}: {b.processing_status} (succeeded {counts.succeeded}, errored {counts.errored}, "
              f"processing {counts.processing}, expired {counts.expired})")
        if b.processing_status != "ended":
            continue
        stored = failed = 0
        for res in client.beta.messages.batches.results(bid):
            request = by_id.get(res.custom_id)
            if request is None:
                continue
            if res.result.type != "succeeded":
                failed += 1
                continue
            m = res.result.message
            u = m.usage
            usage = {"input": u.input_tokens, "output": u.output_tokens,
                     "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
                     "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0,
                     "served_by": m.model, "batch": bid}
            if m.stop_reason == "refusal":
                answer = {"status": "refused", "spans": [], "usage": usage}
            else:
                text = next((x.text for x in m.content if x.type == "text"), "")
                try:
                    answer = {"status": "checked" if m.stop_reason != "max_tokens" else "truncated",
                              **json.loads(text), "usage": usage}
                except json.JSONDecodeError:
                    failed += 1
                    continue
            if not coder.has(request):
                coder.store(request, answer)
                stored += 1
        info["collected"] = True
        info["stored"], info["failed"] = stored, failed
        print(f"  {stored} answers stored in the cache, {failed} failed (run `submit` again to resend them).")
    BATCHES.write_text(json.dumps(batches, indent=1), encoding="utf-8")
    _, _, spent, done, todo = status_of(sample)
    print(f"Answered requests: {sum(len(v) for v in done.values())}, still to send: "
          f"{sum(len(v) for v in todo.values())}. Real cost so far: ${spent:.2f}.")


# --- 7. compare ----------------------------------------------------------------------------

PARTS = {"all": list(kc.CODES), "env": list(kc.ENV_CODES), "resp": list(kc.RESPONSE_CODES),
         **{c: [c] for c in kc.CODES}}


def versus(method: pd.DataFrame, ref: pd.DataFrame, codes) -> dict:
    m, r = method[method["code"].isin(codes)], ref[ref["code"].isin(codes)]

    def hits(a, b):
        idx = {}
        for sid, code, s, e in zip(b["sentence_id"], b["code"], b["start"], b["end"]):
            idx.setdefault((sid, code), []).append((s, e))
        return sum(any(s < e2 and s2 < e for s2, e2 in idx.get((sid, code), []))
                   for sid, code, s, e in zip(a["sentence_id"], a["code"], a["start"], a["end"]))

    hm, hr = hits(m, r), hits(r, m)
    return {"n": len(m), "n_ref": len(r), "found_by_method": hm, "found_in_ref": hr}


def prf(d: dict) -> dict:
    p = d["found_by_method"] / d["n"] if d["n"] else float("nan")
    r = d["found_in_ref"] / d["n_ref"] if d["n_ref"] else float("nan")
    f = 2 * p * r / (p + r) if p == p and r == r and p + r else float("nan")
    return {"precision": p, "recall": r, "f1": f}


def pid_counts(method: pd.DataFrame, ref: pd.DataFrame) -> dict:
    a, b = pm.cell_set(method), pm.cell_set(ref)
    return {"n": len(a), "n_ref": len(b), "found_by_method": len(a & b), "found_in_ref": len(a & b)}


def opus_spans(sample: pd.DataFrame, kw: dict) -> dict:
    """{insee: Opus spans on the sampled sentences}; raises if answers are missing."""
    coder = llm_coder.make_coder(kw, MODEL, cache=llm_coder.CACHE, offline=True)
    out = {}
    for insee, g in sample.groupby("insee", sort=False):
        ids = set(g["sentence_id"])
        if insee in REUSED:
            full = city_sentences(insee)
            spans, _, _ = llm_coder.code_article(full, coder, "Lyon" if insee == "69123" else g["city"].iloc[0])
            out[insee] = spans[spans["sentence_id"].isin(ids)]
        else:
            spans, _, _ = llm_coder.code_article(g.sort_values("index"), coder, g["city"].iloc[0])
            out[insee] = spans
    return out


SPLIT = DIR / "split.csv"
DEV_ONLY = {"69123"}    # Lyon: used to build Upgrade+ and the rules, always a development city


def make_split() -> pd.DataFrame:
    """One test city per region, drawn at random (fixed seed); the others are development cities.
    Written once to data/big_cities/split.csv and then always read back, so it never changes."""
    if SPLIT.exists():
        return pd.read_csv(SPLIT, dtype={"insee": str})
    cities = load_cities()
    rng = random.Random(f"{SEED}-split")
    rows = []
    for region, g in cities.groupby("region", sort=True):
        candidates = sorted(i for i in g["insee"] if i not in DEV_ONLY)
        test = rng.choice(candidates)
        for c in g.itertuples(index=False):
            rows.append({"insee": c.insee, "city": c.name, "region": region,
                         "split": "test" if c.insee == test else "dev"})
    split = pd.DataFrame(rows)
    split.to_csv(SPLIT, index=False, encoding="utf-8")
    return split


def step_split(args) -> None:
    existed = SPLIT.exists()
    split = make_split()
    print(("Existing split (unchanged): " if existed else "New split: ") + str(SPLIT))
    for name, g in split.groupby("split"):
        print(f"  {name}: {len(g)} cities -> {', '.join(g['city'])}")


def step_tune(args) -> None:
    """Learn the F1 and F5 filters of Upgrade new on the development cities only."""
    import upgrade_new
    sample = load_sample()
    kw = kc.load_list()
    split = make_split()
    dev = set(split.loc[split["split"] == "dev", "insee"])
    sdev = sample[sample["insee"].isin(dev)]
    ref = opus_spans(sdev, kw)
    filt = upgrade_new.learn(sdev, kw, pd.concat(ref.values(), ignore_index=True),
                             cities=sorted(sdev["city"].unique()))
    print(f"Learned on {sdev['insee'].nunique()} development cities ({len(sdev)} sentences) -> "
          f"{upgrade_new.FILTER_FILE}")
    print(f"  F1 entries dropped: {', '.join(filt['drop_entries']) or '-'}")
    print(f"  F5 (entry, form) dropped: {', '.join(f'{e} ({f})' for e, f in filt['drop_entry_forms']) or '-'}")


def pooled_rows(df: pd.DataFrame, label: str, rng) -> list:
    """Pooled scores of the cities in `df`, with a 95 % bootstrap interval over cities."""
    rows = []
    cities = list(df["insee"].unique())
    for (name, part), g in df.groupby(["method", "part"], sort=False):
        tot = g[["n", "n_ref", "found_by_method", "found_in_ref"]].sum().to_dict()
        g = g.set_index("insee")
        vals = []
        for _ in range(1000):
            pick = [rng.choice(cities) for _ in cities]
            d = g.loc[pick, ["n", "n_ref", "found_by_method", "found_in_ref"]].sum().to_dict()
            vals.append(prf(d)["f1"])
        vals = sorted(v for v in vals if v == v)
        lo, hi = (vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]) if vals else (float("nan"),) * 2
        rows.append({"city": label, "insee": "", "region": "", "split": label.split()[-1].lower(),
                     "method": name, "part": part, **tot, **prf(tot), "f1_ci_low": lo, "f1_ci_high": hi})
    return rows


def step_compare(args) -> None:
    import upgrade_new
    sample = load_sample()
    kw = kc.load_list()
    v4 = kc.load_list(ROOT / "schema" / "keyword_list_v4.yaml")
    split = make_split()
    split_of = dict(zip(split["insee"], split["split"]))
    if not upgrade_new.FILTER_FILE.exists():
        print("F1/F5 filters of Upgrade new not learned yet: learning them on the development cities.")
        step_tune(args)
    filt = upgrade_new.load_filter()
    learned_on = set(filt.get("development_cities", []))
    test_cities = set(split.loc[split["split"] == "test", "city"])
    if learned_on & test_cities:
        sys.exit(f"{upgrade_new.FILTER_FILE.name} was learned on test cities ({learned_on & test_cities}); "
                 f"run `python src/big_cities.py tune` again.")
    methods = {"Koinos only": lambda g: kc.code_sentences(g, kw, "a"),
               "Naive": lambda g: kc.code_sentences(g, kw, "a_plus"),
               "Upgrade": lambda g: kc.code_sentences(g, kw, "a_form"),
               "Upgrade+": lambda g: kc.code_sentences(g, bm.upgrade_plus_list(kw, v4), "a_form"),
               "Upgrade new": lambda g: upgrade_new.code_sentences(g, kw, filt=filt)}
    try:
        ref = opus_spans(sample, kw)
    except hybrid.MissingAnswers:
        _, _, spent, done, todo = status_of(sample)
        sys.exit(f"Opus answers missing for {sum(len(v) for v in todo.values())} requests: run `submit` "
                 f"and `collect` first.")
    rows = []
    for insee, g in sample.groupby("insee", sort=False):
        city, region = g["city"].iloc[0], g["region"].iloc[0]
        for name, code in methods.items():
            spans = code(g)
            parts = {**{p: versus(spans, ref[insee], c) for p, c in PARTS.items()},
                     "PID cells": pid_counts(spans, ref[insee])}
            for part, d in parts.items():
                rows.append({"city": city, "insee": insee, "region": region, "split": split_of[insee],
                             "method": name, "part": part, **d, **prf(d)})
    per_city = pd.DataFrame(rows)
    rng = random.Random(SEED)
    pooled = (pooled_rows(per_city[per_city["split"] == "test"], "ALL test", rng)
              + pooled_rows(per_city[per_city["split"] == "dev"], "ALL dev", rng)
              + pooled_rows(per_city, "ALL all", rng))
    df = pd.concat([per_city, pd.DataFrame(pooled)], ignore_index=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False, float_format="%.3f", encoding="utf-8")

    pd.set_option("display.width", 220)
    n_test = per_city.loc[per_city["split"] == "test", "insee"].nunique()
    print(f"\n{sample['insee'].nunique()} cities ({n_test} test, {sample['insee'].nunique() - n_test} development), "
          f"{len(sample)} sampled sentences; reference: IA {MODEL}")
    print(f"Upgrade new: F1/F5 learned on the development cities only ({filt.get('learned', '?')}); "
          f"F1 drops {', '.join(filt.get('drop_entries', [])) or '-'}")
    for label in ("ALL test", "ALL dev"):
        part_rows = df[df["city"] == label]
        print(f"\nF1 against Opus, {label.split()[-1].upper()} cities pooled (95 % interval over cities)")
        for name in methods:
            line = []
            for part in ("all", "env", "resp", "N", "C", "B", "E", "A", "R", "PID cells"):
                r = part_rows[(part_rows["method"] == name) & (part_rows["part"] == part)].iloc[0]
                txt = f"{part} {r.f1:.2f}"
                if part in ("all", "env", "resp"):
                    txt += f" [{r.f1_ci_low:.2f}-{r.f1_ci_high:.2f}]"
                if part in ("resp", "PID cells"):
                    txt += f" (P {r.precision:.2f} R {r.recall:.2f})"
                line.append(txt)
            print(f"  {name:<12} " + " | ".join(line))
    print("\nF1 per TEST city (all spans / responses)")
    t = per_city[(per_city["split"] == "test") & (per_city["part"].isin(["all", "resp"]))].pivot_table(
        index=["region", "city"], columns=["method", "part"], values="f1")
    print(t[[(m, p) for m in methods for p in ("all", "resp")]].round(2).to_string())
    _, _, spent, _, _ = status_of(sample)
    print(f"\nOpus cost of this benchmark (real, batch price): ${spent:.2f}")
    print(f"written: {OUT}")


def main() -> None:
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=["cities", "fetch", "sample", "plan", "submit", "collect", "split", "tune",
                                     "compare"])
    ap.add_argument("--n", type=int, default=N_SENTENCES, help="sentences per city (step sample)")
    ap.add_argument("--max-cost", type=float, default=MAX_COST, help="budget in $ for Opus (steps plan, submit)")
    ap.add_argument("--cities", type=int, default=0, help="submit: send at most this many cities (test run)")
    ap.add_argument("--yes", action="store_true", help="submit without asking for confirmation")
    ap.add_argument("--refresh", action="store_true", help="fetch: download the articles again")
    args = ap.parse_args()
    {"cities": step_cities, "fetch": step_fetch, "sample": step_sample, "plan": step_plan, "submit": step_submit,
     "collect": step_collect, "split": step_split, "tune": step_tune, "compare": step_compare}[args.step](args)


if __name__ == "__main__":
    main()
