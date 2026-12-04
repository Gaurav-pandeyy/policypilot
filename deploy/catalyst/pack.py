"""Build a Stratus runtime artifact and a small Catalyst function package."""

import argparse
import hashlib
import json
from pathlib import Path
from shutil import copytree
from zipfile import ZIP_DEFLATED, ZipFile


def pack(bundle: Path, target: Path, archive: Path, bucket: str) -> None:
    """Stage the function and pin the exact artifact stored in the private bucket."""
    if not archive.is_file():
        archive.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(archive, "x", compression=ZIP_DEFLATED, compresslevel=6) as zipped:
            for name in ("model", "vendor"):
                for entry in (bundle / name).rglob("*"):
                    if entry.is_file() and entry.suffix != ".pyc":
                        zipped.write(entry, entry.relative_to(bundle))
    with archive.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    adapter = Path(__file__).resolve().parent
    target.mkdir(parents=True)
    (target / "main.py").write_bytes((adapter / "main.py").read_bytes())
    (target / "requirements.txt").write_text("zcatalyst-sdk\n", encoding="utf-8")
    config = json.loads((adapter / "catalyst-config.json").read_text(encoding="utf-8"))
    config["deployment"]["env_variables"].update(
        POLICYPILOT_RUNTIME_BUCKET=bucket,
        POLICYPILOT_RUNTIME_OBJECT=archive.name,
        POLICYPILOT_RUNTIME_SHA256=digest,
    )
    (target / "catalyst-config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    for name in ("app", "samples"):
        copytree(bundle / name, target / name)
    omit = {"fitz", "onnxruntime", "pymupdf", "pytesseract", "hf_xet"}

    def ignore(path, names):
        folder = Path(path)
        skip = {name for name in names if name in {"__pycache__", "tests"} or name.endswith(".pyc")}
        if folder == bundle / "vendor":
            skip.update(name for name in names if name.lower() in omit)
        return skip

    copytree(bundle / "vendor", target / "vendor", ignore=ignore)
    print(f"Artifact: {archive} ({archive.stat().st_size / 1024**2:.1f} MiB)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--bucket", required=True)
    args = parser.parse_args()
    pack(args.bundle, args.target, args.archive, args.bucket)
