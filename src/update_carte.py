"""Update the interactive map (carte/) with the results of this project.

Copies the two outputs of src/map_files.py into carte/data/raw/, removes the standard
sentences (src/standard_sentences.py), then runs carte/build_data.py:
    communes_carte_corrige.json -> carte/data/raw/communes_carte.json
    mots_communes.csv           -> carte/data/raw/mots_communes.csv

They are read from data/processed/all_communes/map/ (last local run of map_files.py) or, if
this folder does not exist, from data/results/map_data.zip (versioned results).
Nothing is downloaded or coded again; these source files are not changed.

Usage:
    python src/update_carte.py
    python src/update_carte.py --keep-standard    # without the correction (the page still says it is applied)
"""

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import standard_sentences        # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / "data" / "processed" / "all_communes" / "map"
ARCHIVE = ROOT / "data" / "results" / "map_data.zip"
SPANS = ROOT / "data" / "results" / "spans_fr.csv.gz"
CARTE = ROOT / "carte"
FILES = {"communes_carte_corrige.json": "communes_carte.json", "mots_communes.csv": "mots_communes.csv"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--keep-standard", action="store_true", help="keep the standard sentences")
    args = ap.parse_args()
    raw = CARTE / "data" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    if LOCAL.exists():
        missing = [name for name in FILES if not (LOCAL / name).exists()]
        if missing:
            sys.exit(f"Missing in {LOCAL}: {', '.join(missing)}. Run src/map_files.py again.")
        print(f"Source: {LOCAL.relative_to(ROOT)}", flush=True)
        for name, target in FILES.items():
            shutil.copyfile(LOCAL / name, raw / target)
    elif ARCHIVE.exists():
        print(f"Source: {ARCHIVE.relative_to(ROOT)}", flush=True)
        with zipfile.ZipFile(ARCHIVE) as z:
            for name, target in FILES.items():
                with z.open(name) as src, open(raw / target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    else:
        sys.exit(f"No results: neither {LOCAL} nor {ARCHIVE}. Run src/map_files.py first.")
    if not args.keep_standard:
        standard_sentences.correct(raw, LOCAL.parent / "spans" if LOCAL.exists() else SPANS)
    # build_data.py stops by itself if the words do not give the totals
    sys.exit(subprocess.run([sys.executable, str(CARTE / "build_data.py")]).returncode)


if __name__ == "__main__":
    main()
