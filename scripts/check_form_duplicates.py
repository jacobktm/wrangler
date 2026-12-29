#!/usr/bin/env python3
"""Find a setting that two forms on one page can submit into the **same** document.

Why this exists: `hub.config.apply_fields` treats a present-and-blank field as *remove this setting*, which is how
a person turns a setting off in a form that shows all of them.  That rule is only safe when one form owns one
setting.  On 2026-12-29 the deployed hub rendered the eight `targets.*` inputs twice on `/settings` - in the A/B
block and in the universal-defaults form - and both forms post to `/settings`, so saving the defaults form with
those boxes blank would have deleted the builds the hub had been told to expect.  The next run would then have
said "not declared", and the page would have been telling the truth about a thing it had just forgotten.

The rule is per destination, not per name: a defaults field and the same field in a box's form legitimately share
a name, because one writes `defaults` and the other writes `hosts.<box>`.  So a form's destination is its action
plus the hidden `host` it carries.

Reads live pages (http(s) URLs) or saved HTML files, and prints one line per page.  Exits 1 on a finding, so it
can gate a deploy.  It is not in `hooks/pre-commit`, because it needs a running hub; the same rule is pinned
offline by `tests/test_hub_render.py`.

    scripts/check_form_duplicates.py http://127.0.0.1:8080/settings \
        "http://127.0.0.1:8080/settings?host=10.17.90.120"
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib import request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from hub import config as hubconfig
except Exception:  # a checker that cannot import the field list still checks, and says what it could not use
    hubconfig = None

FORM_RE = re.compile(r"<form\b.*?</form>", re.S)
ACTION_RE = re.compile(r'action="?([^ >"]+)')
HOST_RE = re.compile(r'name=host value="?([^ >"]+)')
NAME_RE = re.compile(r'name="([^"]+)"')


def destinations(html: str) -> dict[str, list[set[str]]]:
    """Every form's destination (action + hidden host) and the field names it submits."""
    out: dict[str, list[set[str]]] = {}
    for form in FORM_RE.findall(html):
        action = ACTION_RE.search(form)
        host = HOST_RE.search(form)
        dest = f"{action.group(1) if action else '?'}::{host.group(1) if host else '-'}"
        names = set(NAME_RE.findall(form))
        if hubconfig is not None:
            names = {name for name in names if hubconfig.field(name)}
        out.setdefault(dest, []).append(names)
    return out


def collisions(html: str) -> dict[str, list[str]]:
    """Settings a page can submit twice into one document, keyed by that document."""
    found: dict[str, list[str]] = {}
    for dest, forms in destinations(html).items():
        if len(forms) < 2:
            continue
        shared = set.intersection(*forms)
        if shared:
            found[dest] = sorted(shared)
    return found


def read(source: str) -> str:
    if source.startswith(("http://", "https://")):
        with request.urlopen(source, timeout=20) as response:
            return response.read().decode("utf-8", "replace")
    return Path(source).read_text(encoding="utf-8", errors="replace")


def main(sources: list[str]) -> int:
    if not sources:
        print(__doc__)
        return 2
    bad = 0
    for source in sources:
        try:
            html = read(source)
        except Exception as error:
            print(f"ERR {source}: {type(error).__name__}: {error}")
            bad += 1
            continue
        found = collisions(html)
        if found:
            bad += 1
            print(f"BAD {source}")
            for dest, names in found.items():
                print(f"      into {dest}: {', '.join(names)}")
        else:
            note = "" if hubconfig is not None else "  (hub.config not importable: every name counted)"
            print(f"OK  {source}  {len(destinations(html))} form destination(s){note}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
