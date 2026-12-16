"""Algorithm "Upgrade new": Upgrade (list v3 + rules v2) with five filters on the response spans.

Upgrade finds almost every response of the reference (recall 0.96 on the 39 big
cities) but half of its response spans are wrong (precision 0.53): it codes every
response word, whatever its sense. Upgrade new keeps all its environment spans
(N, C, B) unchanged and removes response spans (E, A, R) with five filters:

  F1  entries the algorithm almost always codes wrongly (learned on the
      development cities: e.g. "projet", "proposition"): not coded by the algorithm.
      The keyword list v3 itself is NOT changed.
  F2  "célèbre", "réputé": a reflection only when it is about the place, not
      "tristement célèbre", not "célébrités", not the verb "célébrer", not a person.
  F3  fixed expressions that are not responses: "d'inspiration parisienne",
      "inspiré par la Renaissance" (a style), financial or administrative
      "actions", "conduire à / vers" (= lead to).
  F4  an action expressed by a verb needs a human subject: "les
      habitants se promènent" is kept, "les rues qui conduisent vers" is not.
  F5  for some entries one grammatical form is almost always wrong (e.g. the noun
      and not the verb); these (entry, form) pairs are learned on the development
      cities, like F1.

F2-F4 are fixed rules. F1 and F5 are learned from the reference (Opus) on the
development cities only and saved in schema/upgrade_new_filter.json, so that the
test cities stay unseen. Without that file, F1 and F5 do nothing.

F4 and F5 use spaCy and its French model (free, runs locally):
    pip install spacy
    python -m spacy download fr_core_news_md

Usage in code:
    import upgrade_new
    spans = upgrade_new.code_sentences(sentences, kw)            # same columns as keyword_coder
    spans = upgrade_new.code_sentences(sentences, kw, explain=True)  # + the dropped spans and why
    upgrade_new.learn(sentences_dev, kw, opus_spans_dev)          # writes the F1/F5 file
Demo:
    python src/upgrade_new.py --demo
"""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

import pandas as pd

import keyword_coder as kc

ROOT = kc.ROOT
FILTER_FILE = ROOT / "schema" / "upgrade_new_filter.json"
SPACY_MODEL = "fr_core_news_md"
RESPONSE = set(kc.RESPONSE_CODES)

# F1 / F5 learning thresholds: an entry (or entry + form) is dropped when it has at
# least MIN_N response spans on the development cities and at most MAX_PRECISION of
# them are confirmed by the reference.
MIN_N = 5
MAX_PRECISION = 0.2

# --- F2: reflections of fame --------------------------------------------------------------
FAME_ENTRIES = {"célèbre", "réputé"}
PERSON_NOUNS = {
    "homme", "femme", "personne", "personnage", "personnalité", "figure", "artiste", "écrivain", "auteur",
    "poète", "peintre", "sculpteur", "architecte", "musicien", "compositeur", "chanteur", "acteur", "actrice",
    "cinéaste", "réalisateur", "photographe", "philosophe", "savant", "scientifique", "médecin", "inventeur",
    "ingénieur", "industriel", "banquier", "commerçant", "marchand", "roi", "reine", "prince", "princesse",
    "duc", "duchesse", "comte", "comtesse", "seigneur", "évêque", "archevêque", "cardinal", "pape", "saint",
    "sainte", "moine", "prêtre", "abbé", "général", "maréchal", "soldat", "officier", "résistant", "héros",
    "héroïne", "maire", "ministre", "député", "président", "homme politique", "sportif", "joueur", "joueuse",
    "athlète", "champion", "championne", "entraîneur", "chef", "cuisinier", "famille", "dynastie", "fils",
    "fille", "père", "mère", "frère", "sœur", "enfant", "habitant", "native", "natif",
}
TRISTEMENT = re.compile(r"tristement\s*$", re.IGNORECASE)
CELEBRATE = re.compile(r"célèbre(?:nt)?\s+(?:le|la|les|l['’]|un|une|des|du|sa|son|ses|leur|leurs|chaque|cette|ce|ces)\b",
                       re.IGNORECASE)

# --- F3: fixed expressions ---------------------------------------------------------------
# (entry, regex on the text around the span; {w} is the span itself)
FIXED = {
    "inspiration": [r"d['’]\s*{w}",                                   # d'inspiration parisienne
                    r"{w}\s+(?:par|de|du|des|d['’])"],                 # inspiré par / de la Renaissance
    "action": [r"{w}\s+publiques?",                                     # l'action publique
               r"\d[\d\s.  ]*{w}",                                    # 24 000 actions
               r"{w}\s+(?:de|à)\s+\d",                                  # actions de 500 francs
               r"{w}\s+(?:en|de)\s+bourse",
               r"{w}\s+(?:des?|du|de\s+la|de\s+l['’])\s+(?:juges?|tribunal|tribunaux|justice)"],
    "conduire": [r"{w}\s+(?:à|au|aux|vers|jusqu)"],                    # conduire à, qui conduisent vers
}

# --- F4: who acts or feels -----------------------------------------------------------------
HUMAN_PRONOUNS = {"on", "nous", "vous", "je", "tu", "il", "elle", "ils", "elles", "chacun", "chacune",
                  "personne", "quiconque", "certains", "certaines", "beaucoup", "plusieurs", "tous", "toutes",
                  "celui", "celle", "ceux", "celles", "lui", "eux"}
HUMAN_NOUNS = PERSON_NOUNS | {
    "gens", "habitant", "population", "résident", "riverain", "citoyen", "citadin", "visiteur", "touriste",
    "voyageur", "promeneur", "passant", "randonneur", "pèlerin", "fidèle", "croyant", "public", "spectateur",
    "foule", "jeune", "adolescent", "étudiant", "élève", "écolier", "lycéen", "enseignant", "professeur",
    "ouvrier", "travailleur", "salarié", "employé", "artisan", "paysan", "agriculteur", "vigneron", "pêcheur",
    "chasseur", "marin", "pilote", "conducteur", "usager", "client", "consommateur", "amateur", "passionné",
    "supporter", "supporteur", "équipe", "club", "association", "communauté", "groupe", "troupe", "orchestre",
    "chorale", "bande", "membre", "bénévole", "militant", "manifestant", "émigré", "immigré", "réfugié",
    "lyonnais", "parisien", "marseillais", "nombre", "majorité", "partie", "moitié", "millier", "centaine",
    "dizaine", "tiers", "quart", "chercheur", "urbaniste", "ville", "cité", "commune", "municipalité",
    "stade", "rugby", "racing", "olympique", "football", "basket", "handball", "volley", "hockey", "sporting",
    "union", "entente", "ensemble", "compagnie", "ballet", "chœur", "confrérie", "corporation", "guilde",
}
PROFESSION = re.compile(r"(?:eur|euse|rice|iste|ier|ière|ien|ienne|ant|ante|logue|graphe)s?$")
GENTILE = re.compile(r"^[A-ZÉÈ][\w-]+(?:ais|aise|ois|oise|ien|ienne|ain|aine|in|ine|ais|on|onne)s?$")
NOUN_POS = {"NOUN", "PROPN"}

# F5: grammatical form classes
def form_class(token) -> str:
    if token is None:
        return "OTHER"
    return {"VERB": "VERB", "AUX": "VERB", "NOUN": "NOUN", "PROPN": "NOUN", "ADJ": "ADJ"}.get(token.pos_, "OTHER")


# --- spaCy ---------------------------------------------------------------------------------
_NLP = None


def nlp():
    global _NLP
    if _NLP is None:
        try:
            import spacy
        except ImportError:
            sys.exit("Upgrade new needs spaCy: pip install spacy && python -m spacy download " + SPACY_MODEL)
        try:
            _NLP = spacy.load(SPACY_MODEL, disable=["textcat"])
        except OSError:
            sys.exit(f"spaCy model missing: python -m spacy download {SPACY_MODEL}")
    return _NLP


def span_token(doc, start: int, end: int):
    """The token of `doc` that carries the span: the verb if there is one, else the first overlapping token."""
    toks = [t for t in doc if t.idx < end and start < t.idx + len(t.text)]
    if not toks:
        return None
    verbs = [t for t in toks if t.pos_ in ("VERB", "AUX")]
    return verbs[0] if verbs else toks[0]


# --- the filters ---------------------------------------------------------------------------

def is_person(token) -> bool:
    if token is None:
        return False
    if token.ent_type_ == "PER":
        return True
    return token.lemma_.lower() in PERSON_NOUNS


def f2_fame(text: str, s: dict, tok) -> str:
    if s["entry"] not in FAME_ENTRIES:
        return ""
    word = s["text"].lower()
    if word.startswith("célébrit"):
        return "F2 célébrité(s) is a person"
    if TRISTEMENT.search(text[:s["start"]]):
        return "F2 tristement célèbre"
    if s["entry"] == "célèbre" and CELEBRATE.match(text[s["start"]:]):
        return "F2 verb célébrer"
    if tok is None:
        return ""
    if s["entry"] == "célèbre" and (tok.pos_ == "VERB" or tok.lemma_.lower() == "célébrer"):
        return "F2 verb célébrer"
    # what is famous: the noun it qualifies, or the subject of "X est célèbre"
    target = None
    if tok.dep_ in ("amod", "acl") and tok.head.pos_ in NOUN_POS:
        target = tok.head
    else:
        subj = [c for c in tok.children if c.dep_.startswith("nsubj")]
        target = subj[0] if subj else None
    # "le célèbre architecte X": the following noun
    if target is None and tok.i + 1 < len(tok.doc) and tok.doc[tok.i + 1].pos_ in NOUN_POS:
        target = tok.doc[tok.i + 1]
    if is_person(target):
        return f"F2 about a person ({target.text})"
    return ""


def f3_fixed(text: str, s: dict) -> str:
    patterns = FIXED.get(s["entry"])
    if not patterns:
        return ""
    w = re.escape(s["text"])
    window = text[max(0, s["start"] - 40):s["end"] + 60]
    offset = s["start"] - max(0, s["start"] - 40)
    for p in patterns:
        for m in re.finditer(p.replace("{w}", w), window, re.IGNORECASE):
            if m.start() <= offset < m.end():
                return f"F3 fixed expression ({m.group(0).strip()})"
    return ""


def subject_of(verb):
    """The subject of a verb, through relative pronouns ("les rues qui conduisent": rues)."""
    subj = [c for c in verb.children if c.dep_ in ("nsubj", "expl:subj")]
    if subj:
        s = subj[0]
        if s.lemma_.lower() in ("qui", "que", "lequel", "laquelle", "lesquels", "lesquelles") and \
                verb.dep_ == "acl:relcl":
            return verb.head
        return s
    if verb.dep_ == "acl:relcl":
        return None
    return None                                   # infinitive ("permet de découvrir"): agent unknown, keep


def is_human(tok) -> bool:
    if tok is None:
        return True                               # no subject found: keep (conservative)
    lemma = tok.lemma_.lower()
    if tok.pos_ == "PRON":
        return lemma in HUMAN_PRONOUNS or tok.text.lower() in HUMAN_PRONOUNS
    if tok.ent_type_ == "PER":
        return True
    if tok.pos_ == "PROPN":
        return tok.ent_type_ not in ("LOC", "GPE", "FAC")    # a club, a group, a person: keep
    if tok.ent_type_ == "ORG":
        return True
    if lemma in HUMAN_NOUNS or tok.text.lower() in HUMAN_NOUNS or GENTILE.match(tok.text) or \
            PROFESSION.search(lemma):
        return True
    # "les habitants de Lyon", "une partie de la population": look at the complement
    for c in tok.children:
        if c.dep_ == "nmod" and (c.lemma_.lower() in HUMAN_NOUNS or GENTILE.match(c.text)):
            return True
    return tok.pos_ not in NOUN_POS


def f4_subject(s: dict, tok) -> str:
    if s["code"] != "A" or tok is None or tok.pos_ not in ("VERB", "AUX"):
        return ""
    if any(c.dep_ in ("nsubj:pass", "aux:pass") for c in tok.children):
        return ""                                 # passive: the subject is not the one who acts
    subj = subject_of(tok)
    if is_human(subj):
        return ""
    return f"F4 subject is not a person ({subj.text})"


def load_filter(path: Path = FILTER_FILE) -> dict:
    if not path.exists():
        return {"drop_entries": [], "drop_entry_forms": []}
    return json.loads(path.read_text(encoding="utf-8"))


# --- coding ------------------------------------------------------------------------------

def code_sentences(sentences: pd.DataFrame, kw: dict, filt: dict = None, explain: bool = False,
                   rules: tuple = ("F1", "F2", "F3", "F4", "F5")) -> pd.DataFrame:
    """One row per span, like keyword_coder.code_sentences(..., "a_form"), with the response filters.
    With explain=True, dropped spans are kept with their reason in column `dropped` (empty = kept)."""
    filt = load_filter() if filt is None else filt
    drop_entries = set(filt.get("drop_entries", []))
    drop_forms = {tuple(x) for x in filt.get("drop_entry_forms", [])}
    spans = kc.code_sentences(sentences, kw, "a_form").copy()
    spans["method"] = "upgrade_new"
    texts = dict(zip(sentences["sentence_id"], sentences["text"]))
    resp = spans[spans["code"].isin(RESPONSE)]
    needs_parse = sorted(set(resp["sentence_id"]))
    docs = {}
    if needs_parse and any(r in rules for r in ("F2", "F4", "F5")):
        for sid, doc in zip(needs_parse, nlp().pipe([texts[s] for s in needs_parse], batch_size=64)):
            docs[sid] = doc
    reasons = []
    for s in spans.to_dict("records"):
        if s["code"] not in RESPONSE:
            reasons.append("")
            continue
        text = texts[s["sentence_id"]]
        doc = docs.get(s["sentence_id"])
        tok = span_token(doc, s["start"], s["end"]) if doc is not None else None
        why = ""
        if not why and "F1" in rules and s["entry"] in drop_entries:
            why = "F1 entry rarely a response"
        if not why and "F2" in rules:
            why = f2_fame(text, s, tok)
        if not why and "F3" in rules:
            why = f3_fixed(text, s)
        if not why and "F4" in rules:
            why = f4_subject(s, tok)
        if not why and "F5" in rules and (s["entry"], form_class(tok)) in drop_forms:
            why = f"F5 {form_class(tok).lower()} form of {s['entry']} rarely a response"
        reasons.append(why)
    spans["dropped"] = reasons
    if explain:
        return spans
    return spans[spans["dropped"] == ""].drop(columns="dropped").reset_index(drop=True)


# --- learning F1 and F5 on the development cities ------------------------------------------

def _confirmed(spans: pd.DataFrame, ref: pd.DataFrame) -> list:
    idx = {}
    for r in ref.itertuples(index=False):
        idx.setdefault((r.sentence_id, r.code), []).append((r.start, r.end))
    return [any(s < e and s2 < en for s2, e in idx.get((sid, c), []))
            for sid, c, s, en in zip(spans["sentence_id"], spans["code"], spans["start"], spans["end"])]


def learn(sentences: pd.DataFrame, kw: dict, reference: pd.DataFrame, path: Path = FILTER_FILE,
          min_n: int = MIN_N, max_precision: float = MAX_PRECISION, cities: list = None) -> dict:
    """Learn F1 and F5 from the reference spans (Opus) on development sentences, after the fixed
    rules F2-F4, and write them to `path`. Returns the filter."""
    spans = code_sentences(sentences, kw, filt={}, explain=True, rules=("F2", "F3", "F4"))
    resp = spans[(spans["code"].isin(RESPONSE)) & (spans["dropped"] == "")].copy()
    resp["ok"] = _confirmed(resp, reference)
    texts = dict(zip(sentences["sentence_id"], sentences["text"]))
    docs = {sid: d for sid, d in zip(sorted(set(resp["sentence_id"])),
                                     nlp().pipe([texts[s] for s in sorted(set(resp["sentence_id"]))]))}
    resp["form"] = [form_class(span_token(docs[sid], s, e)) for sid, s, e in
                    zip(resp["sentence_id"], resp["start"], resp["end"])]
    by_entry = resp.groupby("entry")["ok"].agg(["sum", "count"])
    drop_entries = sorted(e for e, r in by_entry.iterrows() if r["count"] >= min_n and r["sum"] / r["count"] <= max_precision)
    rest = resp[~resp["entry"].isin(drop_entries)]
    by_form = rest.groupby(["entry", "form"])["ok"].agg(["sum", "count"])
    drop_forms = sorted([e, f] for (e, f), r in by_form.iterrows()
                        if r["count"] >= min_n and r["sum"] / r["count"] <= max_precision)
    filt = {
        "learned": date.today().isoformat(), "min_n": min_n, "max_precision": max_precision,
        "development_cities": cities or [], "drop_entries": drop_entries, "drop_entry_forms": drop_forms,
        "stats_entries": {e: [int(r["sum"]), int(r["count"])] for e, r in by_entry.iterrows()},
        "stats_entry_forms": {f"{e}|{f}": [int(r["sum"]), int(r["count"])] for (e, f), r in by_form.iterrows()},
    }
    path.write_text(json.dumps(filt, ensure_ascii=False, indent=1), encoding="utf-8")
    return filt


DEMO = [
    "Les habitants se promènent le long des quais le dimanche.",
    "Les rues qui conduisent vers le quartier de la gare sont étroites.",
    "La ville est célèbre pour sa gastronomie.",
    "L'arrestation tristement célèbre de Jean Moulin eut lieu en 1943.",
    "Lyon est le lieu de naissance de nombreuses célébrités.",
    "La communauté juive célèbre le culte selon le rite séfarade.",
    "Le célèbre architecte Tony Garnier y construisit des abattoirs.",
    "Sa façade est inspirée par la Renaissance française.",
    "Une architecture bourgeoise, en partie d'inspiration parisienne.",
    "La loi de modernisation de l'action publique territoriale.",
    "La société plaça 24 000 actions de 500 francs.",
    "Chaque été, les visiteurs découvrent la vieille ville à pied.",
    "Le marché attire les touristes qui découvrent les produits locaux.",
    "La croissance urbaine va conduire à la création de zones d'activité.",
]


def main() -> None:
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--demo", action="store_true", help="show the filters on example sentences")
    args = ap.parse_args()
    if args.demo:
        s = pd.DataFrame({"sentence_id": [f"demo-s{i}" for i in range(len(DEMO))], "text": DEMO})
        spans = code_sentences(s, kc.load_list(), explain=True)
        spans = spans[spans["code"].isin(RESPONSE)]
        for r in spans.itertuples(index=False):
            print(f"{'DROP' if r.dropped else 'keep'} {r.code} {r.text:<14} {r.dropped:<45} | {DEMO[int(r.sentence_id[6:])]}")
        f = load_filter()
        print(f"\nF1/F5 file: {FILTER_FILE.name} " + ("(not learned yet: F1 and F5 inactive)" if not f["drop_entries"]
                                                     and not f["drop_entry_forms"] else "(learned)"))


if __name__ == "__main__":
    main()
