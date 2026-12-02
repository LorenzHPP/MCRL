"""Repair Loom's content-addressed asset cache from the official downloaded index."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
from urllib.request import urlopen


def repair(assets, local_roots):
    indexes = sorted((assets / "indexes").glob("1.21.1-*.json"))
    if len(indexes) != 1:
        raise ValueError(f"Expected one Minecraft 1.21.1 asset index in {assets / 'indexes'}")
    objects = json.loads(indexes[0].read_text(encoding="utf-8"))["objects"]
    hashes = {entry["hash"] for entry in objects.values()}
    if not all(re.fullmatch(r"[a-f0-9]{40}", digest) for digest in hashes):
        raise ValueError("Invalid asset hash")

    def get(digest):
        relative = Path(digest[:2]) / digest
        target = assets / "objects" / relative
        for root in [assets, *local_roots]:
            candidate = root / "objects" / relative
            if candidate.is_file():
                data = candidate.read_bytes()
                if hashlib.sha1(data).hexdigest() == digest:
                    if candidate == target:
                        return "verified"
                    source = "copied"
                    break
        else:
            url = f"https://resources.download.minecraft.net/{digest[:2]}/{digest}"
            with urlopen(url, timeout=30) as reply:
                data = reply.read()
            if hashlib.sha1(data).hexdigest() != digest:
                raise ValueError(f"Asset checksum failed for {digest}")
            source = "downloaded"
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".mcrl-part")
        temporary.write_bytes(data)
        temporary.replace(target)
        return source

    with ThreadPoolExecutor(max_workers=4) as executor:
        return dict(Counter(executor.map(get, hashes)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("assets", type=Path)
    parser.add_argument("local", nargs="*", type=Path)
    args = parser.parse_args()
    print(json.dumps(repair(args.assets,args.local)))
