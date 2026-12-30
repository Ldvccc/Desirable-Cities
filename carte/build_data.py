"""Prepare la carte : data/raw + data/geo -> web/data

Usage : python build_data.py [--raw data/raw] [--out web/data]
Lit communes_carte.json et mots_communes.csv (formats : LISEZMOI.txt et FORMAT_CARTE.md).
"""
import argparse, csv, gzip, json, math, sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CODES = ["N", "C", "B", "E", "A", "R"]
CELLS = [e + "x" + r for e in "NCB" for r in "EAR"]  # phrases qui relient un environnement et une reponse
OVERSEAS = ["01", "02", "03", "04", "06"]  # Guadeloupe, Martinique, Guyane, Reunion, Mayotte
COM = {"975", "977", "978", "984", "986", "987", "988", "989"}  # hors des 34 875 communes
ARR = ({str(c) for c in range(75101, 75121)} | {str(c) for c in range(69381, 69390)}
       | {str(c) for c in range(13201, 13217)})
# Mise en page du dessin : une colonne de cartouches a gauche, la metropole a droite.
HEIGHT, BOX_W, BOX_H, LABEL_H, MAIN_X, MAIN_W = 880, 150, 168, 46, 175, 885


def load(name):
    with gzip.open(ROOT / "data/geo" / name, "rt", encoding="utf-8") as f:
        return json.load(f)["features"]


def rows(path):
    if path.suffix == ".json":
        yield from json.loads(path.read_text(encoding="utf-8"))
        return
    with open(path, encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def js(path, start, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(start + json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")


def rings(geometry):
    polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    return [[(math.radians(x), -math.log(math.tan(math.pi / 4 + math.radians(y) / 2))) for x, y, *_ in ring]
            for p in polygons for ring in p]


def frame(shapes, x, y, w, h):
    """Transformation commune qui place plusieurs regions dans un rectangle."""
    pts = [p for rs in shapes for r in rs for p in r]
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    k = min(w / (x1 - x0), h / (y1 - y0))
    dx, dy = x + (w - k * (x1 - x0)) / 2 - k * x0, y + (h - k * (y1 - y0)) / 2 - k * y0
    return lambda rs: [[(dx + k * a, dy + k * b) for a, b in r] for r in rs]


def centre(ring):
    ox, oy = ring[0]  # origine locale : evite les erreurs d'arrondi sur les petites communes
    area = cx = cy = 0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
        x0, y0, x1, y1 = x0 - ox, y0 - oy, x1 - ox, y1 - oy
        c = x0 * y1 - x1 * y0
        area += c; cx += (x0 + x1) * c; cy += (y0 + y1) * c
    if not area:
        return 0, round(ox, 2), round(oy, 2)
    return abs(area), round(ox + cx / (3 * area), 2), round(oy + cy / (3 * area), 2)


def shape(rs, digits):
    """Trace SVG et position de l'etiquette (centre du plus grand morceau)."""
    d = "".join("M" + "L".join(f"{x:.{digits}f},{y:.{digits}f}" for x, y in r[:-1]) + "Z" for r in rs)
    return [d, *max(centre(r) for r in rs)[1:]]


def size_class(pop):
    """Classes de l'article : <500, <2 000, <10 000, <50 000, 50 000 et plus ; 5 = inconnue."""
    return 5 if pop is None else sum(pop >= x for x in (500, 2000, 10000, 50000))


def read_words(path, communes):
    """Mots par commune {insee: {(case, mot, type): nombre}} ; case = N..R ou NxE..BxR."""
    words, found = defaultdict(Counter), defaultdict(Counter)
    for r in rows(path):
        word = "°C value" if r["mot"].startswith("any value in °C") else r["mot"]
        words[r["insee"]][r["case"], word, r["type"]] += int(r["nombre"])
        found[r["insee"]][r["case"]] += int(r["nombre"])
    unknown = set(words) - set(communes)
    if unknown:
        sys.exit(f"{len(unknown)} communes ont des mots mais sont absentes de communes_carte.json : {sorted(unknown)[:5]}")
    wrong = [i for i, c in communes.items() if any(found[i][k] != c[k] for k in CODES)]
    if wrong:
        sys.exit(f"Mots et totaux differents pour {len(wrong)} communes, les deux fichiers ne viennent pas du meme calcul : {wrong[:5]}")
    return words


def word_places(words, communes, index):
    """Pour chaque mot d'une famille : nombre de communes, puis les 10 premieres par nombre et par taux."""
    seen = defaultdict(list)
    for insee, counter in words.items():
        for key, n in counter.items():
            if len(key[0]) == 1:
                seen[key].append((insee, n))
    out = {}
    for key, found in seen.items():
        rate = lambda x: x[1] / communes[x[0]]["phrases"]
        most = sorted(found, key=lambda x: (-x[1], -rate(x)))[:10]
        dense = sorted((x for x in found if x[1] >= 3 and communes[x[0]]["phrases"] >= 20), key=lambda x: -rate(x))[:10]
        out[index[key]] = [len(found), most, dense]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, default=ROOT / "data/raw")
    ap.add_argument("--out", type=Path, default=ROOT / "web/data")
    a = ap.parse_args()
    source, source_words = a.raw / "communes_carte.json", a.raw / "mots_communes.csv"
    for p in (source, source_words):
        if not p.exists():
            sys.exit(f"Fichier introuvable : {p}")

    geo_dept = {f["properties"]["code"]: f for f in load("departements-1000m.geojson.gz") if f["properties"]["code"] not in COM}
    geo_region = {f["properties"]["code"]: f for f in load("regions-1000m.geojson.gz") if len(f["properties"]["code"]) == 2}
    region_of = {d: f["properties"]["region"] for d, f in geo_dept.items()}

    communes = {}
    for r in rows(source):
        if r["dept"] not in region_of:
            sys.exit(f"Departement inconnu : {r['dept']!r} ({r['insee']} {r['name']})")
        if r["insee"] in communes:
            sys.exit(f"Commune en double : {r['insee']} {r['name']}")
        if int(r["phrases"]) <= 0:
            sys.exit(f"Commune sans phrase : {r['insee']} {r['name']}")
        communes[r["insee"]] = r
    geo_commune = load("communes-1000m.geojson.gz")
    official = {f["properties"]["code"]: f["properties"]["nom"] for f in geo_commune}
    unnamed = [i for i, r in communes.items() if not (r["name"] or "").strip()]
    for i in unnamed:
        communes[i]["name"] = official.get(i, i)
    if unnamed:
        print(f"{len(unnamed)} communes sans nom dans le resume, nom pris dans les contours : {', '.join(unnamed)}")
    words = read_words(source_words, communes)
    index = {}

    def pack(counter):
        return [x for key, n in counter.most_common() for x in (index.setdefault(key, len(index)), n)]

    # Les regions de metropole partagent un repere, chaque DROM a son cartouche.
    raw_region = {c: rings(f["geometry"]) for c, f in geo_region.items()}
    metropole = frame([s for c, s in raw_region.items() if c not in OVERSEAS], MAIN_X, 10, MAIN_W, HEIGHT - 20)
    place, boxes = dict.fromkeys(raw_region, metropole), []
    for i, c in enumerate(OVERSEAS):
        y = 6 + i * (BOX_H + 7)
        boxes.append({"code": c, "x": 1, "y": y, "w": BOX_W, "h": BOX_H})
        place[c] = frame([raw_region[c]], 12, y + 10, BOX_W - 22, BOX_H - LABEL_H - 16)

    region_count, table, dept_words = defaultdict(lambda: defaultdict(Counter)), [], defaultdict(dict)
    dept_count = defaultdict(lambda: defaultdict(Counter))  # mots des familles seulement : colore la France par mot
    for insee, r in communes.items():
        pop = int(float(r["pop"])) if r["pop"] not in ("", None) else None
        table.append([insee, r["name"], r["dept"], pop, int(r["phrases"])] + [int(r[c]) for c in CODES + CELLS])
        region_count[region_of[r["dept"]]][size_class(pop)].update(words[insee])
        dept_count[r["dept"]][size_class(pop)].update({k: n for k, n in words[insee].items() if len(k[0]) == 1})
        dept_words[r["dept"]][insee] = pack(words[insee])

    shapes = defaultdict(dict)
    for f in geo_commune:
        p = f["properties"]
        if p["code"] not in ARR and p.get("departement") in geo_dept:
            shapes[p["departement"]][p["code"]] = [p["nom"]] + shape(place[region_of[p["departement"]]](rings(f["geometry"])), 2)
    for old in a.out.glob("dept_*.js"):
        old.unlink()
    for d in geo_dept:
        js(a.out / f"dept_{d}.js", f'(window.DEPT??={{}})["{d}"]=', {"shapes": shapes[d], "words": dept_words[d]})
    region_words = {c: {k: pack(w) for k, w in sizes.items()} for c, sizes in region_count.items()}
    dept_totals = {d: {k: pack(w) for k, w in sizes.items()} for d, sizes in dept_count.items()}
    js(a.out / "main.js", "window.DATA=", {
        "width": MAIN_X + MAIN_W + 5, "height": HEIGHT, "boxes": boxes,
        "regions": [[c, f["properties"]["nom"]] + shape(place[c](raw_region[c]), 1) for c, f in geo_region.items()],
        "depts": [[c, f["properties"]["nom"], region_of[c]] + shape(place[region_of[c]](rings(f["geometry"])), 2) for c, f in geo_dept.items()],
        "communes": table, "words": [list(k) for k in index], "regionWords": region_words, "deptWords": dept_totals, "wordPlaces": word_places(words, communes, index)})

    drawn = {c for s in shapes.values() for c in s}
    lost = [i for i in communes if i not in drawn]
    print(f"Source : {source.name}\n{len(communes)} communes avec donnees, {len(drawn)} contours, {len(drawn) - len(communes) + len(lost)} sans donnees")
    if lost:
        print(f"ATTENTION : {len(lost)} communes sans contour, absentes du dessin : {lost[:10]}")


if __name__ == "__main__":
    main()
