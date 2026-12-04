import json

import pytest

from scripts.prepare_vercel import prepare


def test_vercel_stages_only_frontend_and_rewrites_api(tmp_path):
    prepare(tmp_path)
    html = tmp_path / "public" / "index.html"
    assert "policypilot-frontend-preview" in html.read_text(encoding="utf-8")
    assert len(list(tmp_path.rglob("*.*"))) == 4
    prepare(tmp_path, "https://example.test")
    assert "policypilot-frontend-preview" not in html.read_text(encoding="utf-8")
    config = json.loads((tmp_path / "vercel.json").read_text(encoding="utf-8"))
    assert config["rewrites"][0]["destination"] == "https://example.test/api/:path*"
    prepare(tmp_path, "https://example.test/server/policypilot_api/")
    config = json.loads((tmp_path / "vercel.json").read_text(encoding="utf-8"))
    assert config["rewrites"][0]["destination"] == "https://example.test/server/policypilot_api/api/:path*"
    with pytest.raises(ValueError):
        prepare(tmp_path, "https://user:secret@example.test")
