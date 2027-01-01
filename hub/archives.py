"""The archives a campaign's two sides come from, and the version each of them names.

Criterion 11 asked for the two versions to be **known before anything runs**, and for a person to type neither.  A
campaign says "this pull request against that baseline"; what it means in a run is two version strings, and each of
them is published by a vendor archive rather than decided here:

* the **candidate** is a staging build.  Pop publishes one directory per branch under
  ``http://apt.pop-os.org/staging/<branch>/``, and a pull request that is built gets a directory of its own;
* the **baseline** is whatever the official release archive carries for the box's release, under
  ``http://apt.pop-os.org/release/``.

Measured on 2026-12-31, from the workstation against the vendor's own index: a branch directory lists its own
``dists/``, which holds exactly one codename (``resolute`` at the time of writing), and the package list is where
apt expects it - ``dists/<codename>/main/binary-amd64/Packages`` with ``.gz`` and ``.xz`` beside it.  A branch that
has been rebuilt or left to age out **404s**, which is the normal life of a staging branch rather than an error: a
branch is a moving label, and the hub has to say which of these happened rather than show an empty field.

The version tail is what makes this worth reading at all.  A Pop version is ``1.12.0~1798041764~26.04~93fdf5e``:
epoch, build stamp, the release it was built for, and the short commit.  ``hub.builds.version_tail`` already reads
that tail out of a version the box reported, and it reads the same tail out of a version this module found in an
index - so a resolved version is a proposal about a specific set of bytes, and the run still has to prove the box
was on it (``hub.builds.compare``).  Nothing here claims a box is running anything; it claims what an archive offers.

The rules this module holds to, and why:

* **The codename comes from the box, not from a guess at "current".**  The store already records each box's OS
  (``machine.os``), and a version is only meaningful for the release that box runs.  The branch's own ``dists/``
  listing is checked against it: a branch published for another release is refused with both names, because a 26.04
  build measured against a 24.04 baseline is not a comparison.
* **The index is parsed here, not by asking apt on the box.**  Criterion 11 wants the answer before a box is
  dialled, and a parse of a streamed ``Packages.gz`` is testable with a fixture instead of needing a machine.
* **Freshness is declared per archive, and a stale answer is still an answer with a date on it.**  A staging branch
  is rebuilt whenever the branch moves, so an hour; the release archive moves slowly, so a day.  When the fetch
  fails and a cached copy exists, the cached copy is returned *with its age and a warning*, never as a fresh fact.
* **Every failure is a sentence naming what was asked for and what was seen** - see :data:`FAILURES`.  An empty
  version field is the shape that makes a person guess, and guessing is how a wrong baseline gets into a campaign.
"""
from __future__ import annotations

import gzip
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from hub import builds, qareport
from hub.store import Store

#: The two archives, by the name a record uses.  `base` is the vendor's own index, not a lab service: nothing here
#: is private, and nothing here is a credential.
BASES = {"staging": "http://apt.pop-os.org/staging", "release": "http://apt.pop-os.org/release"}

#: How long a fetched package list may be reused before the archive is asked again.  Stated per archive because the
#: two move at different speeds, and a rule that is wrong in the optimistic direction is a hub that quietly runs a
#: build the branch no longer publishes.
FRESH_SECONDS = {"staging": 3600, "release": 24 * 3600}

#: The architecture a run's packages come from - the same one every lab box installs.
ARCHITECTURE = "amd64"

#: The four ways resolution fails, each with the sentence the page prints.  They are listed here so the wording is
#: one list a reviewer can read, and so a failure that is not in the list is impossible: every failure path in
#: `resolve` names one of these keys.
FAILURES = {
    "no branch": ("the staging archive has no directory for this branch: {what}.  Staging branches age out and are "
                  "rebuilt under new names, so the pull request may need a fresh build before the hub can name a "
                  "version for it."),
    "release mismatch": ("this branch is published for {theirs}, but the box is on {ours}.  A version built for one "
                         "release is not a version for the other, so this campaign has no baseline or no candidate "
                         "until a box and a branch agree."),
    "no package": ("the package list for this branch holds {count} packages and none of them is {package}.  The "
                   "branch builds something else; a campaign needs the judged package to be in it."),
    "unreachable": ("the archive could not be read: {what}.  Nothing was resolved, and no version was guessed in "
                    "its place."),
}

#: A codename as Pop spells it: lowercase letters, sometimes two words joined by a hyphen.
_CODENAME = re.compile(r"^[a-z]+(?:-[a-z]+)?$")

#: Words that sit at the end of an OS string without naming a release.  `Pop!_OS 24.04 LTS` has no codename in it
#: at all, and answering "lts" would send the next step looking for a `dists/lts` that has never existed - the
#: honest answer is that the box's answer did not name a release.
_NOT_A_CODENAME = {"lts", "os", "pop", "linux", "ubuntu", "pop-os"}

#: Where a fetched list is kept between runs, relative to the hub's store.
CACHE_DIRNAME = "cache/archives"

#: An http fetch, injected so the pins answer with a fixture instead of dialling the vendor.  The shape mirrors
#: `hub.worker.run_command`: a status, the body, and an error string when there is one.
Getter = Callable[[str], dict[str, Any]]

#: The process-wide seam, the sibling of `hub.worker.run_command`: set this to a fixture and every read of the
#: archives goes through it, whether or not the caller remembered to hand one over.
#:
#: It lives here, in the module that owns fetching, rather than on the hub's server, for a reason measured the hard
#: way: a knob a caller has to remember to pass is a knob that silently falls back to the real network, and the first
#: version of these pins did exactly that while claiming to be offline.
GETTER: Getter | None = None


def default_getter(url: str) -> dict[str, Any]:
    """GET a URL and return ``{"status", "body", "error"}`` without raising.

    The body comes back as bytes because the useful form of a package list is ``Packages.gz``: decoding it here
    would turn a streaming read into a several-megabyte string, and a fetch that half-reads a gzip stream is the
    hub's problem to report, not to hide.
    """
    try:
        with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - the vendor's own public archive
            return {"status": response.status, "body": response.read(), "error": ""}
    except urllib.error.HTTPError as error:
        return {"status": error.code, "body": error.read() if error.fp else b"",
                "error": f"HTTP {error.code} {error.reason}"}
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return {"status": 0, "body": b"", "error": str(error)}


def os_codename(os_answer: str) -> str:
    """The release codename out of what the box said it runs.

    Measured on both lab boxes: `machine.os` is `Pop!_OS 24.04 LTS noble` and `Pop!_OS 26.04 noble`.  The codename
    is the last word, and it is the only part that names the archive to read - the version number alone would make
    the hub guess which suite of package lists the box can install.  Anything that does not look like a codename
    returns "" rather than a plausible guess, because the caller's next step is a fetch.
    """
    words = [word for word in str(os_answer or "").split() if word]
    if not words:
        return ""
    candidate = words[-1].strip().lower()
    if candidate in _NOT_A_CODENAME or not _CODENAME.match(candidate):
        return ""
    return candidate


def branch_dists(branch: str, *, getter: Getter | None = None, archive: str = "staging") -> dict[str, Any]:
    """Which releases a branch is published for, read from its own ``dists/`` listing.

    The branch directory is self-describing, and this is the check that stops a cross-release campaign: the answer
    is a list, because a branch could in principle carry two, and an empty list with a status of 404 is the aged-out
    case the page has to name.
    """
    get = getter or GETTER or default_getter
    url = f"{BASES[archive]}/{branch}/dists/" if archive == "staging" else f"{BASES['release']}/dists/"
    answer = get(url)
    status = int(answer.get("status") or 0)
    body = str(answer.get("body") or b"")
    found = [match.group(1) for match in re.finditer(r'href="([^"/]+)/"', body) if _CODENAME.match(match.group(1))]
    return {"url": url, "status": status, "codenames": sorted(set(found)),
            "error": str(answer.get("error") or "")}


def packages_url(archive: str, branch: str, codename: str) -> str:
    """Where apt would find the list, in the compressed form this module reads."""
    where = f"{BASES[archive]}/{branch}" if archive == "staging" else BASES["release"]
    return f"{where}/dists/{codename}/main/binary-{ARCHITECTURE}/Packages.gz"


def parse_packages(text: str, package: str) -> dict[str, Any]:
    """The first stanza for `package` in a Packages index, or ``{}``.

    Stanzas are blank-line separated and field-per-line, which is the whole of the format needed here: the version,
    the source package it was built from, and the pool path - whose directory is the full 40-character commit, a
    second witness beside the version's own commit tail.
    """
    wanted = str(package or "").strip()
    for block in str(text or "").split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.splitlines():
            if not line or line.startswith(" "):
                continue
            name, _, value = line.partition(":")
            fields[name.strip()] = value.strip()
        if fields.get("Package") == wanted:
            version = fields.get("Version", "")
            return {"package": wanted, "version": version, "source": fields.get("Source", ""),
                    "architecture": fields.get("Architecture", ""), "filename": fields.get("Filename", ""),
                    "commit": qareport.commit_of(version),
                    "pool_commit": _pool_commit(fields.get("Filename", ""))}
    return {}


def _pool_commit(filename: str) -> str:
    """The 40-character commit the pool directory is named after, when the path has one.

    Measured in the staging index: ``pool/resolute/installer/0d991c75…c14052/pkg_...deb`` - the directory is the
    full 40-character commit of the build.
    It is recorded because when it disagrees with the version's own tail, the hub has seen two different claims
    about the same file, and that is worth saying out loud rather than resolving silently.
    """
    for part in str(filename or "").split("/"):
        if re.fullmatch(r"[0-9a-f]{40}", part):
            return part
    return ""


def _cache_paths(cache_dir: Path, archive: str, branch: str, codename: str) -> tuple[Path, Path]:
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", f"{archive}-{branch or 'none'}-{codename}")
    return cache_dir / f"{stem}.Packages.gz", cache_dir / f"{stem}.stamp.json"


def read_cached(cache_dir: Path, archive: str, branch: str, codename: str, *, now: float | None = None) -> dict[str, Any]:
    """A previously fetched list, with its age - and no claim that it is current."""
    body_path, stamp_path = _cache_paths(cache_dir, archive, branch, codename)
    if not body_path.is_file() or not stamp_path.is_file():
        return {}
    try:
        stamp = json.loads(stamp_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    fetched = float(stamp.get("fetched") or 0)
    age = int((now or time.time()) - fetched)
    try:
        text = gzip.decompress(body_path.read_bytes()).decode("utf-8", "replace")
    except OSError:  # a half-written or corrupt cache file is a missing cache file, not a crash
        return {}
    return {"text": text, "age": age, "url": str(stamp.get("url") or ""), "fresh": age <= FRESH_SECONDS[archive]}


def write_cached(cache_dir: Path, archive: str, branch: str, codename: str, url: str, raw: bytes,
                 *, now: float | None = None) -> None:
    """Keep what was fetched, so a later read can answer with an age instead of with nothing."""
    body_path, stamp_path = _cache_paths(cache_dir, archive, branch, codename)
    cache_dir.mkdir(parents=True, exist_ok=True)
    if not raw.startswith(b"\x1f\x8b"):
        raw = gzip.compress(raw)
    body_path.write_bytes(raw)
    stamp_path.write_text(json.dumps({"fetched": now or time.time(), "url": url, "archive": archive,
                                      "branch": branch, "codename": codename}), encoding="utf-8")


def packages_text(archive: str, branch: str, codename: str, *, getter: Getter | None = None,
                  cache_dir: Path | None = None, now: float | None = None,
                  force: bool = False) -> dict[str, Any]:
    """The package list for one archive, one branch and one release, fresh if the archive will answer.

    Returns the text plus where it came from: ``from`` is `fetched`, `cached` or `failed`.  A failed fetch that has
    a cached copy returns the cached copy and says so - the hub is offline or the vendor is, and a reviewer still
    deserves the answer, with its age on it.

    `force` skips the short-circuit to a still-fresh cached copy: a person who asked to read the versions again wants
    what the archive publishes **now**, and a fresh-in-TTL copy would answer them with the answer they already have.
    The failure fallback to the cache is kept, because "ask again" is not "throw away what we measured".
    """
    url = packages_url(archive, branch, codename)
    if cache_dir and not force:
        held = read_cached(Path(cache_dir), archive, branch, codename, now=now)
        if held.get("fresh"):
            return {"text": held["text"], "from": "cached", "age": held["age"], "url": held["url"], "status": 200}
    answer = (getter or GETTER or default_getter)(url)
    status = int(answer.get("status") or 0)
    if status == 200:
        raw = answer.get("body") or b""
        text = gzip.decompress(raw).decode("utf-8", "replace") if raw.startswith(b"\x1f\x8b") \
            else str(raw, "utf-8", "replace")
        if cache_dir:
            write_cached(Path(cache_dir), archive, branch, codename, url, raw, now=now)
        return {"text": text, "from": "fetched", "age": 0, "url": url, "status": status}
    if cache_dir:
        held = read_cached(Path(cache_dir), archive, branch, codename, now=now)
        if held:
            return {"text": held["text"], "from": "cached", "age": held["age"], "url": held["url"], "status": status,
                    "warning": f"the archive did not answer ({answer.get('error') or f'HTTP {status}'}); this list "
                               f"is {held['age']} s old and may not name the current build"}
    return {"text": "", "from": "failed", "age": 0, "url": url, "status": status,
            "error": str(answer.get("error") or f"HTTP {status}")}


def resolve(store: Store, *, box: str, suite: str, archive: str, branch: str = "",
            getter: Getter | None = None, cache_dir: Path | None = None,
            now: float | None = None, force: bool = False) -> dict[str, Any]:
    """What a side's version is, for this box's release - or the sentence for why it is not known.

    `archive` is `staging` (the candidate: a branch build) or `release` (the baseline: what the box's own release
    carries).  The box is not dialled: its recorded ``machine.os`` decides the release, and the branch's own
    ``dists/`` listing has to agree.  A resolved version is a proposal: the campaign offers it, a run still has to
    match it on the machine, and nothing here says the box is on it.

    `force` asks the archive even when a cached list is still inside its freshness window - what an explicit "read the
    versions again" means, as distinct from a resolution that happens as a side effect of something else.
    """
    package = builds.subject_for(suite)
    machine = store.machine(box) if hasattr(store, "machine") else {}
    codename = os_codename(str(machine.get("os") or ""))
    if not codename:
        return {"ok": False, "failure": "release mismatch", "package": package, "what": "",
                "reason": f"this hub has not asked {box} what release it runs, so there is no archive to read for "
                          "it. Ask the box (the box page collects it) before resolving a version."}
    if archive not in BASES:
        return {"ok": False, "failure": "unreachable", "package": package,
                "what": f"no such archive {archive!r}", "reason": ""}
    if archive == "staging":
        dists = branch_dists(branch, getter=getter, archive="staging")
        if dists["status"] == 404 or (dists["status"] and not dists["codenames"]):
            return {"ok": False, "failure": "no branch", "package": package, "branch": branch,
                    "what": f"{BASES['staging']}/{branch}/ 404",
                    "reason": FAILURES["no branch"].format(what=f"{BASES['staging']}/{branch}/ said 404")}
        if not dists["codenames"]:
            return {"ok": False, "failure": "unreachable", "package": package,
                    "what": dists["error"] or f"{dists['url']} answered {dists['status']}",
                    "reason": FAILURES["unreachable"].format(what=dists["error"] or dists["url"])}
        if codename not in dists["codenames"]:
            return {"ok": False, "failure": "release mismatch", "package": package, "branch": branch,
                    "ours": codename, "theirs": ", ".join(dists["codenames"]),
                    "reason": FAILURES["release mismatch"].format(theirs=", ".join(dists["codenames"]),
                                                                  ours=codename)}
    listed = packages_text(archive, branch, codename, getter=getter, cache_dir=cache_dir, now=now, force=force)
    if listed["from"] == "failed":
        return {"ok": False, "failure": "unreachable", "package": package, "branch": branch,
                "what": listed.get("error") or listed["url"],
                "reason": FAILURES["unreachable"].format(what=listed.get("error") or listed["url"])}
    stanza = parse_packages(listed["text"], package)
    if not stanza:
        count = len(re.findall(r"(?m)^Package: ", listed["text"]))
        return {"ok": False, "failure": "no package", "package": package, "branch": branch, "codename": codename,
                "count": count, "what": listed["url"],
                "reason": FAILURES["no package"].format(count=count, package=package)}
    mismatch = ""
    if stanza.get("pool_commit") and stanza.get("commit") and \
            not stanza["pool_commit"].startswith(stanza["commit"]):
        mismatch = (f"the pool path names {stanza['pool_commit'][:12]} while the version's own tail says "
                    f"{stanza['commit']}; the two disagree about which commit this file came from")
    return {"ok": True, "package": package, "version": stanza["version"], "commit": stanza["commit"],
            "source": stanza["source"], "filename": stanza["filename"], "pool_commit": stanza["pool_commit"],
            "codename": codename, "archive": archive, "branch": branch, "url": listed["url"],
            "from": listed["from"], "age": listed["age"],
            "warning": listed.get("warning", ""), "conflict": mismatch}
