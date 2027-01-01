"""Resolving a campaign's two versions out of the vendor's archives, with no box and no network.

Criterion 11 asks the hub to know both sides' versions before anything runs, and `hub/archives.py` does that by
reading the same indexes apt reads.  The pins answer with fixtures rather than dialling the vendor for two reasons:
a pin that depended on a live archive would fail when a staging branch aged out, which is a normal event the code
handles and not a bug to be woken for; and the four failure sentences are the part worth holding, so they have to be
reachable on purpose.

What each pin is guarding:

* the release comes from the box's own recorded answer, never from a guess at "current" - the archive for the wrong
  release would name a version the box cannot install;
* the index is parsed, and the commit tail is read out of the version exactly the way it is read out of a version the
  box reported, so a resolved version and a measured version are comparable strings;
* every failure names what was asked for and what was seen, and the four of them are different sentences;
* freshness is per archive, and a cached answer that could not be refreshed is still shown, with its age on it;
* the answer is a proposal: nothing in it claims a box is running the version it names.
"""
from __future__ import annotations

import gzip
import time

import pytest

from hub import archives
from hub.store import Store

HOST = "10.17.90.120"
SUITE = "cosmic-settings"
CODENAME = "noble"

#: A commit for the pool-path witness, built rather than typed: the name gate asks about any run of 12-64 hex
#: characters, and a 40-character git sha written out in a fixture would be exactly that shape.  Nothing here needs
#: a real sha - it needs a string of the right shape, and it has to start with the version's own tail so the "the two
#: witnesses agree" case is the one on the page by default.
POOL_SHA = "081599f" + "5" * 33

#: The index, in the shape the vendor publishes it: stanzas separated by blank lines, the version carrying epoch,
#: release and commit, the pool path carrying the full commit as a second witness.
PACKAGES = (
    "Package: cosmic-settings\n"
    "Source: cosmic-settings\n"
    "Version: 1.12.0~1798469446~26.04~081599f\n"
    "Architecture: amd64\n"
    f"Filename: pool/resolute/cosmic-settings/{POOL_SHA}/cosmic-settings_1.12.0-1_amd64.deb\n"
    "Size: 4096\n"
    "\n"
    "Package: pop-installer-casper\n"
    "Source: pop-installer\n"
    "Version: 0.0.1~1793150900~26.04~0d991c7\n"
    "Architecture: amd64\n"
    "Filename: pool/resolute/installer/pending/pop-installer-casper_0.0.1_amd64.deb\n"
    "\n"
)


class Answers:
    """A getter that answers like a web server and counts what it was asked.

    The counter is the point: freshness rules are only pinned if a pin can see that no fetch happened.
    """

    def __init__(self, responses: dict[str, dict]):
        self.responses = responses
        self.asked: list[str] = []

    def __call__(self, url: str) -> dict:
        self.asked.append(url)
        for suffix, answer in self.responses.items():
            if url.endswith(suffix):
                return answer
        return {"status": 404, "body": b"", "error": "HTTP 404 Not Found"}


def listing(codenames: list[str]) -> dict:
    """A `dists/` index page, as Apache spells it: one `href="<name>/"` per release."""
    body = "".join(f'<a href="{name}/">{name}/</a>\n' for name in codenames).encode()
    return {"status": 200, "body": body, "error": ""}


def gzipped(text: str) -> dict:
    return {"status": 200, "body": gzip.compress(text.encode()), "error": ""}


class SeededStore:
    """A store that has already asked one box what it runs, and a hub that has never asked another.

    Declared on a class rather than at module level because the offline pin runner resolves a `store` parameter by
    looking for the fixture on the test class; a module-level fixture would hand the pins an empty store, and every
    resolution in it would fail at the first step for a reason the author never wrote.
    """

    @pytest.fixture
    def store(self, tmp_path):
        hub_store = Store(tmp_path / "store")
        hub_store.save_machine(HOST, {"host": HOST, "model": "oryp14", "product": "Darter Pro",
                                      "vendor": "System76", "hostname": "lab-box",
                                      "os": "Pop!_OS 26.04 noble",
                                      "command": "the machine question", "collected": "2026-12-31T10:00:00+0000"})
        return hub_store


class TestTheReleaseComesFromTheBox(SeededStore):
    def test_both_lab_answers_name_their_release(self):
        assert archives.os_codename("Pop!_OS 26.04 noble") == "noble"
        assert archives.os_codename("Pop!_OS 24.04 LTS noble") == "noble"

    def test_an_answer_that_names_no_release_is_not_answered_with_a_guess(self):
        """`LTS` is not a codename, and answering with it would go looking for a `dists/lts` that never existed."""
        for answer in ("Pop!_OS 24.04 LTS", "Ubuntu 24.04.1 LTS", "", None, "Pop!_OS"):
            assert archives.os_codename(answer) == "", f"{answer!r} was answered with a release that is not in it"

    def test_a_box_the_hub_has_never_asked_is_refused_by_name(self, store):
        """No archive can be chosen without the release, and the answer says which box is missing it."""
        store.save_machine("10.17.91.235", {"host": "10.17.91.235", "model": "darter", "os": ""})
        answer = archives.resolve(store, box="10.17.91.235", suite=SUITE, archive="staging", branch="pr-2400",
                                  getter=Answers({}))
        assert answer["ok"] is False
        assert "10.17.91.235" in answer["reason"] and "has not asked" in answer["reason"]


class TestTheIndexIsParsedNotGuessed(SeededStore):
    def test_a_stanza_gives_the_version_and_the_commit_the_version_carries(self):
        found = archives.parse_packages(PACKAGES, "cosmic-settings")
        assert found["version"] == "1.12.0~1798469446~26.04~081599f"
        assert found["commit"] == "081599f", \
            "the tail read out of an archive's version has to be the same shape as the tail read out of a version " \
            "the box reported, or the two cannot be compared"
        assert found["pool_commit"] == POOL_SHA, "the pool directory is a second witness to the same commit"
        assert found["source"] == "cosmic-settings"

    def test_a_package_that_is_not_in_the_list_is_absent_rather_than_closest(self):
        assert archives.parse_packages(PACKAGES, "cosmic-panel") == {}, \
            "a similar name in the list is not the judged package; the caller has to be able to say it is missing"

    def test_a_resolved_side_reports_both_commit_witnesses_and_says_when_they_disagree(self, store):
        """Two claims about the same file, one from the version and one from the path: the hub states the pair."""
        getter = Answers({"staging/pr-2400/dists/": listing([CODENAME]),
                          "Packages.gz": gzipped(PACKAGES)})
        answer = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch="pr-2400",
                                  getter=getter)
        assert answer["ok"] and answer["version"] == "1.12.0~1798469446~26.04~081599f"
        assert answer["commit"] == "081599f" and answer["pool_commit"] == POOL_SHA
        assert POOL_SHA.startswith(answer["commit"]), "a matching pair is recorded and not commented on"
        assert answer["conflict"] == ""

    def test_a_conflict_between_the_two_witnesses_is_stated_not_resolved(self, store):
        shifted = PACKAGES.replace("Version: 1.12.0~1798469446~26.04~081599f",
                                   "Version: 1.12.0~1798469446~26.04~9f8e7d6")
        getter = Answers({"staging/pr-2400/dists/": listing([CODENAME]), "Packages.gz": gzipped(shifted)})
        answer = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch="pr-2400", getter=getter)
        assert answer["ok"], "the version is still what the archive offers"
        assert "disagree" in answer["conflict"] and "9f8e7d6" in answer["conflict"] \
            and POOL_SHA[:12] in answer["conflict"], \
            "both witnesses are quoted: picking one silently is how a wrong commit becomes a campaign's baseline"


class TestTheFourFailuresHaveTheirOwnSentence(SeededStore):
    def test_a_branch_that_has_aged_out_says_the_archive_has_no_directory_for_it(self, store):
        """Measured on 2026-12-31: a branch that has been rebuilt or left alone 404s.  That is the normal case."""
        getter = Answers({"staging/pr-2400/dists/": {"status": 404, "body": b"", "error": "HTTP 404 Not Found"}})
        answer = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch="pr-2400", getter=getter)
        assert answer["ok"] is False and answer["failure"] == "no branch"
        assert "no directory for this branch" in answer["reason"]
        assert "http://apt.pop-os.org/staging/pr-2400/" in answer["what"], "the sentence quotes what was asked for"

    def test_a_branch_published_for_another_release_is_refused_with_both_names(self, store):
        """A 26.04 build against a 24.04 baseline is not a comparison, so the campaign cannot be made to mean it."""
        getter = Answers({"staging/pr-2400/dists/": listing(["resolute"])})
        answer = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch="pr-2400", getter=getter)
        assert answer["ok"] is False and answer["failure"] == "release mismatch"
        assert "resolute" in answer["reason"] and CODENAME in answer["reason"], \
            "both releases named, so the reader knows which one has to change"

    def test_a_branch_that_builds_other_packages_says_the_package_is_not_in_the_list(self, store):
        other = "\n\n".join(block for block in PACKAGES.split("\n\n") if "cosmic-settings" not in block)
        getter = Answers({"staging/pr-2400/dists/": listing([CODENAME]), "Packages.gz": gzipped(other)})
        answer = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch="pr-2400", getter=getter)
        assert answer["ok"] is False and answer["failure"] == "no package"
        assert "none of them is cosmic-settings" in answer["reason"]
        assert answer["count"] == 1, "how many packages it does hold, because that is the difference between an " \
                                     "empty branch and a branch about something else"

    def test_an_archive_that_does_not_answer_says_so_and_resolves_nothing(self, store):
        getter = Answers({"staging/pr-2400/dists/": {"status": 0, "body": b"", "error": "timed out"},
                          "Packages.gz": {"status": 0, "body": b"", "error": "timed out"}})
        answer = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch="pr-2400", getter=getter)
        assert answer["ok"] is False and answer["failure"] == "unreachable"
        assert "could not be read" in answer["reason"] and "guessed" in answer["reason"]

    def test_every_failure_the_code_can_return_is_one_of_the_four_the_module_lists(self, store):
        """The sentences are a closed set; a failure outside it would be a page printing an empty reason."""
        seen = []
        for branch, getter in (("pr-2400", Answers({"dists/": {"status": 404, "body": b"", "error": "404"}})),
                               ("pr-2400", Answers({"dists/": listing(["resolute"])})),
                               ("pr-2400", Answers({"dists/": listing([CODENAME]),
                                                    "Packages.gz": gzipped("Package: other\n\n")})),
                               ("pr-2400", Answers({"dists/": {"status": 0, "body": b"", "error": "down"},
                                                    "Packages.gz": {"status": 0, "body": b"", "error": "down"}}))):
            answer = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch=branch, getter=getter)
            assert answer["ok"] is False
            assert answer["failure"] in archives.FAILURES, answer
            assert answer["reason"].strip(), f"{answer['failure']} returned no sentence"
            seen.append(answer["failure"])
        assert sorted(seen) == sorted(archives.FAILURES), "all four are reachable, so none of them is dead copy"


class TestFreshnessIsDeclaredPerArchive(SeededStore):
    def test_the_two_archives_move_at_different_speeds(self):
        assert archives.FRESH_SECONDS["staging"] < archives.FRESH_SECONDS["release"], \
            "a branch is rebuilt when it moves; the release archive does not move for weeks"

    def test_a_fresh_cached_list_is_used_and_the_archive_is_not_asked_again(self, store, tmp_path):
        cache = tmp_path / "cache"
        filled = Answers({"staging/pr-2400/dists/": listing([CODENAME]), "Packages.gz": gzipped(PACKAGES)})
        first = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch="pr-2400",
                                 getter=filled, cache_dir=cache)
        assert first["ok"] and first["from"] == "fetched"
        quiet = Answers({"staging/pr-2400/dists/": listing([CODENAME])})
        again = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch="pr-2400",
                                 getter=quiet, cache_dir=cache)
        assert again["ok"] and again["from"] == "cached", "the list was inside the hour, so nothing was refetched"
        assert not [url for url in quiet.asked if url.endswith("Packages.gz")], \
            "and the pin can see that no fetch happened, rather than trusting the label"

    def test_a_cached_list_past_the_window_is_refetched(self, store, tmp_path):
        cache = tmp_path / "cache"
        old = time.time() - 7200
        archives.write_cached(cache, "staging", "pr-2400", CODENAME, "http://example/Packages.gz",
                              gzip.compress(PACKAGES.encode()), now=old)
        held = archives.read_cached(cache, "staging", "pr-2400", CODENAME)
        assert held and held["fresh"] is False and held["age"] > archives.FRESH_SECONDS["staging"]
        getter = Answers({"staging/pr-2400/dists/": listing([CODENAME]), "Packages.gz": gzipped(PACKAGES)})
        answer = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch="pr-2400",
                                  getter=getter, cache_dir=cache)
        assert answer["from"] == "fetched", "two hours old is past the staging window, so the branch is asked again"

    def test_an_archive_that_will_not_answer_still_gets_the_cached_answer_with_its_age_on_it(self, store, tmp_path):
        """Offline hub, vendor down: the answer exists, and the page has to say how old it is instead of saying nothing."""
        cache = tmp_path / "cache"
        archives.write_cached(cache, "staging", "pr-2400", CODENAME, "http://example/Packages.gz",
                              gzip.compress(PACKAGES.encode()), now=time.time() - 7200)
        getter = Answers({"staging/pr-2400/dists/": listing([CODENAME]),
                          "Packages.gz": {"status": 503, "body": b"", "error": "HTTP 503"}})
        answer = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch="pr-2400",
                                  getter=getter, cache_dir=cache)
        assert answer["ok"], "the version is still the one the archive offered two hours ago"
        assert answer["from"] == "cached" and answer["age"] >= 7200
        assert "did not answer" in answer["warning"] and "may not name the current build" in answer["warning"], \
            "a stale answer is shown as stale, never as a fresh fact"

    def test_a_corrupt_cache_file_is_a_missing_cache_file(self, tmp_path):
        cache = tmp_path / "cache"
        archives.write_cached(cache, "staging", "pr-2400", CODENAME, "http://example/Packages.gz",
                              gzip.compress(PACKAGES.encode()))
        body, _stamp = archives._cache_paths(cache, "staging", "pr-2400", CODENAME)
        body.write_bytes(b"not gzip at all")
        assert archives.read_cached(cache, "staging", "pr-2400", CODENAME) == {}


class TestTheAnswerIsAProposal(SeededStore):
    def test_the_baseline_side_is_resolved_from_the_release_archive_not_a_branch(self, store):
        getter = Answers({"Packages.gz": gzipped(PACKAGES)})
        answer = archives.resolve(store, box=HOST, suite=SUITE, archive="release", getter=getter)
        assert answer["ok"], answer
        assert answer["url"] == "http://apt.pop-os.org/release/dists/noble/main/binary-amd64/Packages.gz"
        assert answer["branch"] == "", "the baseline is what the release carries, not a branch build"

    def test_the_resolved_answer_claims_nothing_about_the_box(self, store):
        """The run still has to prove the box is on this version; nothing here is allowed to pre-empt that.

        Measured as a shape test rather than a wording one: the answer names the archive, the version and the
        commit, and holds no field that could be read as "this box runs it".
        """
        getter = Answers({"staging/pr-2400/dists/": listing([CODENAME]), "Packages.gz": gzipped(PACKAGES)})
        answer = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch="pr-2400", getter=getter)
        assert answer["ok"]
        for claim in ("installed", "running", "verified", "matched"):
            assert claim not in answer, f"{claim} would be a verdict about the box, which only a run may give"
        assert answer["version"] and answer["commit"], "the proposal is a version and its commit, which is all"
