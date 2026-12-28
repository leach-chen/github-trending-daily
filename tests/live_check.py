"""Opt-in live check: public pages only; all generated files use a temporary directory."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import update_trending as trending
from common import request, write_local


def main():
    with tempfile.TemporaryDirectory(prefix="trending-live-") as directory:
        root = Path(directory)
        readme = (ROOT / "README.md").read_bytes()
        for period, language in (("daily", ""), ("weekly", "python"), ("monthly", "typescript")):
            url = trending.source_url(period, language)
            repos = trending.parse_trending(request(url), period, 25)
            outputs = trending.build_outputs({"README.md": readme}, repos, period, language, 25, 10, datetime.now(timezone.utc))
            write_local(root, outputs)
            data = json.loads((root / "trending/data/latest.json").read_bytes())
            assert 0 < len(data["repositories"]) <= 25
            assert [r["rank"] for r in repos] == list(range(1, len(repos) + 1))
            assert len({r["name"].casefold() for r in repos}) == len(repos)
            assert readme.split(trending.START.encode())[0] == outputs["README.md"].split(trending.START.encode())[0]
            assert readme.split(trending.END.encode())[1] == outputs["README.md"].split(trending.END.encode())[1]
            print(json.dumps({"source": url, "count": len(repos), "first": repos[0], "updated_at": data["updated_at"], "result": "PASS"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
