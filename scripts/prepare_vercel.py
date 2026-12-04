"""Stage a static Vercel frontend with an optional external API rewrite."""

import argparse
import json
import os
import re
from pathlib import Path
from shutil import copyfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"


def prepare(output: Path, backend: str | None = None) -> None:
    """Stage only browser assets and configuration for Vercel."""
    config = {"framework": None, "outputDirectory": "public"}
    if backend:
        origin = urlsplit(backend)
        if (origin.scheme != "https" or not origin.hostname or origin.username or origin.password
                or not re.fullmatch(r"(?:/[a-zA-Z0-9._~-]+)*/?", origin.path)
                or any(part in {".", ".."} for part in origin.path.split("/"))
                or origin.query or origin.fragment):
            raise ValueError("Use an HTTPS backend URL without credentials, a query, or a fragment.")
        config["rewrites"] = [
            {"source": "/api/:path*", "destination": backend.rstrip("/") + "/api/:path*"},
        ]
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    if not backend:
        marker = '  <meta name="policypilot-frontend-preview" content="true">\n'
        html = html.replace("</head>", marker + "</head>")
    public = output / "public"
    assets = public / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (public / "index.html").write_text(html, encoding="utf-8")
    for name in ("app.js", "styles.css"):
        copyfile(STATIC / name, assets / name)
    (output / "vercel.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    """Prepare the Vercel deployment project."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", default=os.getenv("POLICYPILOT_BACKEND_URL"))
    parser.add_argument("--out", type=Path, default=ROOT / ".data" / "vercel-frontend")
    args = parser.parse_args()
    try:
        prepare(args.out, args.backend)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Frontend staged in {args.out}")


if __name__ == "__main__":
    main()
