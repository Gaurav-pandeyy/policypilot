"""Download owner-specified public sample documents from a local CSV."""

import csv
import sys
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1] / "samples"
MAX_BYTES = 10 * 1024**2


def fetch_samples(root: Path = ROOT) -> int:
    """Read filename,url rows and download supported documents."""
    source = root / "sources.csv"
    if not source.exists():
        print("Create samples/sources.csv with the header filename,url and approved URLs.")
        print("Record document provenance and terms in samples/SOURCES.md.")
        return 0
    try:
        with source.open(encoding="utf-8-sig", newline="") as manifest:
            rows = csv.DictReader(manifest)
            if not {"filename", "url"}.issubset(rows.fieldnames or ()):
                raise ValueError("Expected filename,url columns.")
            for row in rows:
                name = (row["filename"] or "").strip()
                url = (row["url"] or "").strip()
                target = root / name
                if (name != Path(name).name or "/" in name or "\\" in name or ":" in name
                        or target.suffix.lower() not in {".pdf", ".docx", ".txt", ".md"}
                        or name.casefold() in {"readme.md", "sources.md"}):
                    raise ValueError("Choose a supported filename without a directory.")
                parsed = urlsplit(url)
                if parsed.scheme not in {"https", "http"} or not parsed.hostname:
                    raise ValueError(f"{name} requires an HTTP or HTTPS URL.")
                with urlopen(url, timeout=30) as response:
                    data = response.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise ValueError(f"{name} exceeds the 10 MB sample limit.")
                temp = target.with_suffix(target.suffix + ".part")
                temp.write_bytes(data)
                temp.replace(target)
                print(f"Downloaded {name}")
    except (OSError, ValueError) as exc:
        print(f"Sample download failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(fetch_samples())
