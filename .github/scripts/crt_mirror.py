"""Copies the profile's third-party images with the CRT look of its other cards (crt.py), for the `crt` branch.

shields.io (the technology and contact badges) and the streak card's service draw their own SVGs and take no option for the
look, so this copies them: it downloads each source listed in crt_sources.json, adds the CRT layer and writes
<name>.svg. The README shows https://raw.githubusercontent.com/<owner>/<repo>/crt/<name>.svg instead of the source.

- A badge never changes by itself: it is downloaded again only when its address changes or its copy is missing.
- A source marked "live" (the streak) is downloaded on every run.
- A source with "expect" must contain that text; otherwise the service sent an error card, which is not copied.
- When a download fails, the copy from the last run stays. The run fails only when an image has no copy at all.
- The README and crt_sources.json must list the same images, so none is shown without its copy.

Usage: python crt_mirror.py <out_dir> [README.md]
out_dir starts with the previous copies (the workflow fills it from the crt branch) and ends with the new ones."""
import json, re, sys, time, urllib.request
from pathlib import Path

import crt

SOURCES = Path(__file__).with_name("crt_sources.json")
COPIED = "sources.json"          # in out_dir: the address each copy was made from
IN_README = re.compile(r"https://raw\.githubusercontent\.com/[^/\s\"']+/[^/\s\"']+/crt/([\w-]+)\.svg")


def download(url, tries=3):
    for attempt in range(1, tries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "profile-crt-copies"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8")
        except Exception as e:  # network errors and HTTP errors alike: try again, then give up on this one
            if attempt == tries:
                raise
            print(f"  retrying after: {e}")
            time.sleep(2 * attempt)


def looks_right(svg, expect):
    body = svg.lstrip()
    return (body.startswith("<svg") or body.startswith("<?xml")) and "</svg>" in body and (not expect or expect in svg)


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    out = Path(sys.argv[1])
    readme = Path(sys.argv[2] if len(sys.argv) == 3 else "README.md").read_text(encoding="utf-8")
    sources = json.loads(SOURCES.read_text(encoding="utf-8"))

    shown = set(IN_README.findall(readme))
    if shown != set(sources):
        sys.exit(f"README and {SOURCES.name} differ. Only in the README: {sorted(shown - set(sources)) or 'none'}; "
                 f"only in {SOURCES.name}: {sorted(set(sources) - shown) or 'none'}")

    out.mkdir(parents=True, exist_ok=True)
    record = out / COPIED
    copied = json.loads(record.read_text(encoding="utf-8")) if record.exists() else {}
    fresh, kept, missing = 0, [], []
    for name, source in sources.items():
        path = out / f"{name}.svg"
        if path.exists() and copied.get(name) == source["url"] and not source.get("live"):
            continue
        try:
            svg = download(source["url"])
            if not looks_right(svg, source.get("expect")):
                raise ValueError("the answer is not the expected SVG")
            path.write_text(crt.apply(svg), encoding="utf-8")
            copied[name] = source["url"]
            fresh += 1
        except Exception as e:
            (kept if path.exists() else missing).append(name)
            print(f"{name}: {e}")
    # Copies of images the README no longer shows are removed.
    for name in set(copied) - set(sources):
        (out / f"{name}.svg").unlink(missing_ok=True)
        del copied[name]
    record.write_text(json.dumps(copied, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{len(sources)} images: {fresh} copied now, {len(sources) - fresh - len(kept) - len(missing)} unchanged, "
          f"{len(kept)} kept from the last run{': ' + ', '.join(kept) if kept else ''}.")
    if missing:
        sys.exit(f"No copy at all of: {', '.join(missing)}")


if __name__ == "__main__":
    main()
