"""Download a seeded sample of the AIForge-Doc v1 test split.

Pulls N forged test images (TestingSet/images) with their masks, plus the
authentic (unforged) page with the same file name as each forged image, so the
genuine set is the controlled pair of the forged set. Never downloads the full
dataset: only the sampled files and metadata.jsonl are fetched.

Usage:  python scripts/fetch_aiforge.py
Output: data/external/aiforge/{forged,masks,genuine}/ and metadata.jsonl
"""
import argparse
import random
import shutil
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download

REPO = "Scam-AI/AIForge-Doc-v1"
SEED = 42
N = 25
ROOT = Path(__file__).resolve().parents[1] / "data" / "external" / "aiforge"


def fetch(filename: str, dest: Path) -> None:
    """Download one file from the dataset repo into dest (skips if present)."""
    if dest.exists():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    cached = hf_hub_download(REPO, filename=filename, repo_type="dataset")
    shutil.copy2(cached, dest)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--out", help="output folder (default data/external/aiforge)")
    ap.add_argument("--exclude", help="file with names to leave out of the sample (e.g. the seed-42 sample)")
    a = ap.parse_args()
    root = Path(a.out) if a.out else ROOT
    api = HfApi()
    listing = api.list_repo_tree(REPO, path_in_repo="TestingSet/images", repo_type="dataset")
    names = sorted(Path(e.path).name for e in listing if e.path.endswith(".png"))
    if a.exclude:
        taken = set(Path(a.exclude).read_text(encoding="utf-8").split())
        names = [n for n in names if n not in taken]
    print(f"TestingSet/images: {len(names)} forged test images available")

    rng = random.Random(a.seed)
    sample = sorted(rng.sample(names, N))
    print(f"seed={a.seed} sample size={N}")

    for i, name in enumerate(sample, 1):
        fetch(f"TestingSet/images/{name}", root / "forged" / name)
        fetch(f"TestingSet/masks/{name}", root / "masks" / name)
        fetch(f"TestingSet/authentic/{name}", root / "genuine" / name)
        print(f"[{i:2d}/{N}] {name}")

    fetch("metadata.jsonl", root / "metadata.jsonl")

    (root / "sample_names.txt").write_text("\n".join(sample) + "\n", encoding="utf-8")
    for sub in ("forged", "masks", "genuine"):
        count = len(list((root / sub).glob("*.png")))
        print(f"{sub:8s}: {count} files in {root / sub}")


if __name__ == "__main__":
    main()
