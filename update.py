"""Refresh release metadata in payloads.json without installing or running assets."""
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen

CATALOG = Path(__file__).with_name("payloads.json")
PROJECTS = ("ps5-discord-ng", "ps5-broadcast-ng")
LIMIT = 64 * 1024 * 1024


def choose(releases, *, beta=False):
    published = [r for r in releases if not r["draft"] and r.get("published_at")]
    if beta:
        candidates = [r for r in published if r["prerelease"] and
                      re.search(r"(^|[._+-])beta([._+-]|[0-9]|$)", r["tag_name"], re.I)]
        if not candidates:
            raise ValueError("No published beta release; keeping current entry")
        return max(candidates, key=lambda r: r["published_at"])
    stable = [r for r in published if not r["prerelease"]]
    return max(stable or published, key=lambda r: r["published_at"])


def metadata(project, release, current):
    tag = release["tag_name"]
    if not re.fullmatch(r"[a-zA-Z0-9._+-]{1,63}", tag):
        raise ValueError("Unexpected release tag")
    filename = project + ".elf"
    asset, = [a for a in release["assets"] if a["name"] == filename]
    url = f"https://github.com/geodox/{project}/releases/download/{tag}/{filename}"
    if asset["browser_download_url"] != url or not 0 < asset["size"] <= LIMIT:
        raise ValueError("Unexpected asset URL or size")
    digest = asset.get("digest") or ""
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("Missing or invalid GitHub SHA-256")
    checksum = digest[7:]
    if current.get("url") != url or current.get("checksum") != checksum:
        with urlopen(url, timeout=60) as response:
            data = response.read(asset["size"] + 1)
        if len(data) != asset["size"] or not data.startswith(b"\x7fELF"):
            raise ValueError("Not the expected ELF file")
        if hashlib.sha256(data).hexdigest() != checksum:
            raise ValueError("SHA-256 mismatch")
    return dict(version=tag, last_update=release["published_at"][:10],
                filename=filename, url=url, checksum=checksum)


def main():
    catalog = json.loads(CATALOG.read_bytes())
    errors = []
    changed = False
    for project in PROJECTS:
        try:
            item, = [p for p in catalog["payloads"] if p.get("id") == project]
            headers = {"User-Agent": "ps5-payloads-catalog"}
            token = os.environ.get("GH_TOKEN")
            if token:
                headers["Authorization"] = f"Bearer {token}"
            req = Request(f"https://api.github.com/repos/geodox/{project}/releases?per_page=100",
                          headers=headers)
            with urlopen(req, timeout=30) as response:
                release = choose(json.load(response), beta=project == "ps5-discord-ng")
            fields = metadata(project, release, item)
            print(project, fields["version"], fields["checksum"])
            if any(item.get(k) != v for k, v in fields.items()):
                item.update(fields)
                changed = True
        except Exception as exc:
            print(f"{project}: keeping previous entry ({exc})", file=sys.stderr)
            errors.append(project)
    if changed:
        CATALOG.write_bytes((json.dumps(catalog, indent=2, ensure_ascii=False) + "\n").encode())
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
