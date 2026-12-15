"""Benchmark of cheaper LLMs against the reference LLM (Opus) and the human coders.

Each test model codes the three pilot articles with the IA method (llm_coder.py:
same prompt ia-v3, manual v2 and list v3 as Opus). The reference model is read
from the cache only: it is NEVER called again. Every test model is then scored
  - against Opus: all spans, environments (N, C, B), responses (E, A, R), each
    code, and PID cells (sentence, environment, response);
  - against the human coders on Courchaton: union and consensus of H1 and H2;
  - against the keyword algorithm Upgrade+ (environments and all spans).
Opus itself is scored the same way, as a yardstick.

Answers are cached in data/llm/llm_coder_answers.jsonl: a second run with the
same models costs nothing; an interrupted run resumes where it stopped.

Usage (from the repository root):
    python src/model_benchmark.py --plan                      # what would be sent, no call
    python src/model_benchmark.py                             # run the 3 default test models
    python src/model_benchmark.py --models deepseek-chat --articles Courchaton   # small first test
    python src/model_benchmark.py --offline                   # scores from the cache only

Outputs: docs/model_benchmark.csv (one row per model, article and part) and a
summary table printed on screen.

Keys (project .env): ANTHROPIC_API_KEY for Claude models, DEEPSEEK_API_KEY for
deepseek-*, DASHSCOPE_API_KEY for qwen-* (Alibaba Cloud Model Studio, international).
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

import benchmark as bm
import compare_coders as cc
import compare_methods as methods_mod
import hybrid
import keyword_coder as kc
import llm_coder
import pid_matrix as pm

ROOT = kc.ROOT
OUT = ROOT / "docs" / "model_benchmark.csv"
REFERENCE = "claude-opus-5-5"
TEST_MODELS = ["claude-haiku-5-5", "deepseek-chat", "qwen-plus"]

# $ per million tokens: input, output, cache read. CHECK the current prices on each provider's
# page before relying on the cost column (nan = unknown: the cost is then not computed).
PRICES = {**bm.PRICES,
          "deepseek-chat": (float("nan"),) * 3,
          "deepseek-reasoner": (float("nan"),) * 3,
          "qwen-plus": (float("nan"),) * 3,
          "qwen-max": (float("nan"),) * 3}

PARTS = {"all": list(kc.CODES), "env": list(kc.ENV_CODES), "resp": list(kc.RESPONSE_CODES),
         **{c: [c] for c in kc.CODES}}


def versus(method: pd.DataFrame, ref: pd.DataFrame, codes) -> dict:
    """Precision, recall, F1 of `method` against `ref`: same word region, same code."""
    m, r = method[method["code"].isin(codes)], ref[ref["code"].isin(codes)]

    def share(a, b):
        if not len(a):
            return float("nan")
        idx = {}
        for sid, code, s, e in zip(b["sentence_id"], b["code"], b["start"], b["end"]):
            idx.setdefault((sid, code), []).append((s, e))
        return sum(any(s < e2 and s2 < e for s2, e2 in idx.get((sid, code), []))
                   for sid, code, s, e in zip(a["sentence_id"], a["code"], a["start"], a["end"])) / len(a)

    p, rec = share(m, r), share(r, m)
    f = 2 * p * rec / (p + rec) if p == p and rec == rec and p + rec else float("nan")
    return {"n": len(m), "n_ref": len(r), "precision": p, "recall": rec, "f1": f}


def pid_versus(method: pd.DataFrame, ref: pd.DataFrame) -> dict:
    a, b = pm.cell_set(method), pm.cell_set(ref)
    tp = len(a & b)
    p = tp / len(a) if a else float("nan")
    r = tp / len(b) if b else float("nan")
    f = 2 * p * r / (p + r) if p == p and r == r and p + r else float("nan")
    return {"n": len(a), "n_ref": len(b), "precision": p, "recall": r, "f1": f}


def human_spans(sentences: pd.DataFrame) -> dict:
    """{'union': spans, 'consensus': spans} of the two human coders of Courchaton."""
    ref = cc.load_reference(methods_mod.ARTICLES["Courchaton"]["reference"], sentences)
    ref = ref.assign(code=ref["base_code"])
    union = ref[(ref["human_a"] == 1) | (ref["human_b"] == 1)]
    both = ref[(ref["human_a"] == 1) & (ref["human_b"] == 1)]
    return {"union": union[["sentence_id", "start", "end", "code"]],
            "consensus": both[["sentence_id", "start", "end", "code"]]}


def cache_usage(models: list, requests: list) -> dict:
    """{model: (requests answered, input, output, cache read, seconds)} for these requests."""
    keys = {}
    for m in models:
        for r in requests:
            keys[hybrid.cache_key(m, r, llm_coder.PROMPT_VERSION)] = m
    out = {m: [0, 0, 0, 0, 0.0] for m in models}
    if not llm_coder.CACHE.exists():
        return out
    for line in llm_coder.CACHE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        m = keys.get(row["key"])
        if m is None:
            continue
        u = row["answer"].get("usage", {})
        o = out[m]
        o[0] += 1
        o[1] += u.get("input", 0)
        o[2] += u.get("output", 0)
        o[3] += u.get("cache_read", 0)
        o[4] += u.get("seconds", 0) or 0
    return out


def cost(model: str, i: int, o: int, c: int) -> float:
    pin, pout, pcache = PRICES.get(model, (float("nan"),) * 3)
    return (i * pin + o * pout + c * pcache) / 1e6


def main() -> None:
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--models", nargs="+", default=TEST_MODELS, help="test models (IA method)")
    ap.add_argument("--reference", default=REFERENCE, help="reference model, read from the cache only")
    ap.add_argument("--articles", nargs="+", default=list(methods_mod.ARTICLES))
    ap.add_argument("--plan", action="store_true", help="only count what a run would send; no call")
    ap.add_argument("--offline", action="store_true", help="no API call: cached answers only")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    if args.reference in args.models:
        sys.exit(f"{args.reference} is the reference: it is read from the cache, do not list it in --models")

    v3 = kc.load_list()
    v4 = kc.load_list(ROOT / "schema" / "keyword_list_v4.yaml")
    upgrade_plus = bm.upgrade_plus_list(v3, v4)
    articles = {a: s for a, s in methods_mod.load_articles().items() if a in args.articles}
    requests = {a: [r for _, r in llm_coder.build_requests(s, a)] for a, s in articles.items()}
    all_requests = [r for rs in requests.values() for r in rs]

    # The reference must be fully cached: it is never called.
    ref_coder = llm_coder.make_coder(v3, args.reference, cache=llm_coder.CACHE, offline=True)
    missing = {a: sum(not ref_coder.has(r) for r in rs) for a, rs in requests.items()}
    if any(missing.values()):
        sys.exit(f"reference {args.reference} is not fully cached ({missing}); pull the latest "
                 f"data/llm/llm_coder_answers.jsonl. It is never re-run by this script.")

    if args.plan:
        system = len(llm_coder.system_prompt(v3)) // 4
        n_ref, _, out_ref, _, _ = cache_usage([args.reference], all_requests)[args.reference]
        out_per_request = out_ref / n_ref if n_ref else 1500
        print(f"prompt {llm_coder.PROMPT_VERSION}, batches of {llm_coder.BATCH} sentences, "
              f"articles {', '.join(articles)} ({len(all_requests)} requests per model)")
        print(f"reference {args.reference}: fully cached, 0 calls")
        for m in args.models:
            coder = llm_coder.make_coder(v3, m, cache=llm_coder.CACHE, offline=True)
            todo = [r for r in all_requests if not coder.has(r)]
            tok_in = sum(system + len(json.dumps(r, ensure_ascii=False)) // 4 for r in todo)
            tok_out = int(out_per_request * len(todo))
            c = cost(m, tok_in, tok_out, 0)
            print(f"  {m:<20} {len(todo):>4} of {len(all_requests)} requests to send  "
                  f"~{tok_in:>9,} in  ~{tok_out:>8,} out  "
                  + (f"~${c:.2f}" if c == c else "cost: set the price in PRICES"))
        print("Estimates only: about 4 characters per token in; output = the reference model's average per request.")
        return

    rows, status = [], {}
    for article, sentences in articles.items():
        print(f"\n== {article} ({len(sentences)} sentences)")
        ref_spans, _, _ = llm_coder.code_article(sentences, ref_coder, article, args.workers)
        algo = kc.code_sentences(sentences, upgrade_plus, "a_form")
        humans = human_spans(sentences) if article == "Courchaton" else {}
        coders = {args.reference: ref_spans}
        for m in args.models:
            coder = llm_coder.make_coder(v3, m, cache=llm_coder.CACHE, offline=args.offline)
            try:
                spans, st, lost = llm_coder.code_article(sentences, coder, article, args.workers)
            except (hybrid.MissingAnswers, hybrid.JudgeUnavailable) as e:
                print(f"  {m}: not run ({e})")
                status[(article, m)] = str(e)
                continue
            status[(article, m)] = f"batches {dict(st)}, {lost} spans not located"
            print(f"  {m}: {len(spans)} spans; {status[(article, m)]}")
            coders[m] = spans
        for m, spans in coders.items():
            base = {"article": article, "model": m, "role": "reference" if m == args.reference else "test"}
            if m != args.reference:
                for part, codes in PARTS.items():
                    rows.append({**base, "against": args.reference, "part": part, **versus(spans, ref_spans, codes)})
                rows.append({**base, "against": args.reference, "part": "PID cells", **pid_versus(spans, ref_spans)})
            for name, h in humans.items():
                for part in ("all", "env", "resp"):
                    rows.append({**base, "against": f"humans ({name})", "part": part,
                                 **versus(spans, h, PARTS[part])})
            for part in ("all", "env"):
                rows.append({**base, "against": "Upgrade+", "part": part, **versus(spans, algo, PARTS[part])})

    df = pd.DataFrame(rows)
    usage = cache_usage([args.reference] + args.models, all_requests)
    df["status"] = [status.get((a, m), "") for a, m in zip(df["article"], df["model"])]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.out, index=False, float_format="%.3f", encoding="utf-8")

    # Summary on screen
    pd.set_option("display.width", 200)
    print("\nF1 against", args.reference)
    t = df[df["against"] == args.reference].pivot_table(index="model", columns=["article", "part"], values="f1")
    keep = [c for c in t.columns if c[1] in ("all", "env", "resp", "PID cells")]
    print(t[keep].round(2).to_string())
    h = df[df["against"].str.startswith("humans")]
    if len(h):
        print("\nF1 against the human coders (Courchaton)")
        print(h.pivot_table(index="model", columns=["against", "part"], values="f1").round(2).to_string())
    print("\nCost and time (answers in the cache for these articles)")
    for m, (n, i, o, c, s) in usage.items():
        k = cost(m, i, o, c)
        print(f"  {m:<20} {n:>4} answers  in {i:>9,}  out {o:>8,}  cache {c:>9,}  "
              f"{'$%.2f' % k if k == k else '$ n/a (price not set)'}  {s:,.0f} s API time")
    print(f"\nwritten: {args.out}")


if __name__ == "__main__":
    main()
