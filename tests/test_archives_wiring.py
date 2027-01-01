"""Criterion 11 wired up: resolve both versions, show them, store them, and never dial the vendor from a page.

`tests/test_archives.py` pins the reader.  These pins hold the wiring: the create-campaign form asks which box's
release decides the archives, the hub reads both sides and shows them **before anything is stored**, and the campaign
record carries the answer with the stamp of when it was read.

Three rules these pins exist to keep:

* **a person never types a version.**  The form's only version-adjacent control is a box, because the release - and
  therefore which package lists mean anything - is something the hub already asked that box;
* **the reading happens before the record exists.**  A confirmation step is not ceremony: a wrong branch name or a box
  on another release is cheaper to fix here than after a box has been dialled;
* **no page render fetches.**  Resolution happens when a campaign is named; the campaign page prints what is stored.
  A page that refreshed the archive on view would make a page load depend on the vendor's uptime and would quietly
  change what a stored campaign meant between two views of it.

And one rule that makes the other three worth anything: **the resolved version is what the run is judged against.**  It
travels from the campaign record into the job, into the job's id, into the build check and onto the run page - with the
source named, because "matched" and "mismatched" are sentences about a promise, and a reader needs to know whose.
"""
from __future__ import annotations

import gzip
import pathlib

import pytest

from hub import archives, builds, campaign_export, campaigns, render, serve, worker
from hub.store import Store

from tests.test_archives import CODENAME, HOST, PACKAGES, POOL_SHA, Answers, gzipped, listing

REPO = pathlib.Path(__file__).resolve().parents[1]
CHECKLISTS = REPO / "checklists"

BRANCH = "pr-2378"
SUITE = "cosmic-settings"

#: The version in the fixture package list `tests/test_archives.py` publishes, and its commit tail: the two ways a
#: version names one build, both of which have to reach the page.
VERSION = "1.12.0~1798469446~26.04~081599f"
COMMIT = "081599f"

#: The same branch after it was rebuilt - a new build stamp and a new commit.  This is the ordinary life of a staging
#: branch, and the reason a campaign's two versions have to be readable again rather than frozen at creation.  The
#: pool path moves with it: a version whose second witness disagrees is a `conflict`, and a pin about a moved branch
#: should be about the move, not about a fixture that contradicts itself.
MOVED_VERSION = "1.12.0~1799000000~26.04~b7c2211"
MOVED_COMMIT = "b7c2211"
MOVED_PACKAGES = PACKAGES.replace(VERSION, MOVED_VERSION).replace(POOL_SHA, MOVED_COMMIT + "5" * 33)


def answers(codenames: list[str] | None = None, candidate_packages: str = PACKAGES) -> Answers:
    """A vendor that has this branch, published for one release, with the judged package in it.

    The staging URL is keyed apart from the release one so a pin can move a branch build while the release archive keeps
    answering what it answered.  That is the ordinary case - the vendor's release does not move when a PR is updated -
    and a re-read that cannot tell the two apart cannot say which side moved.
    """
    return Answers({
        "/dists/": listing(codenames or [CODENAME]),
        f"staging/{BRANCH}/dists/{CODENAME}/main/binary-amd64/Packages.gz": gzipped(candidate_packages),
        "/Packages.gz": gzipped(PACKAGES),
    })


class SeededStore:
    """A hub that has asked one box what it runs, and carries a checklist for one repository.

    Declared on the class because the offline pin runner resolves `store` by looking at the test class; a module-level
    fixture would hand the pins an empty store and every resolution would fail at the first step for a reason nobody
    wrote.
    """

    @pytest.fixture
    def store(self, tmp_path):
        hub_store = Store(pathlib.Path(tmp_path) / "store")
        hub_store.save_box({"host": HOST, "user": "system76", "state": "ready",
                            "added": "2026-12-31T09:00:00+0000"})
        hub_store.save_machine(HOST, {"host": HOST, "model": "oryp14", "product": "Darter Pro",
                                      "vendor": "System76", "hostname": "lab-box",
                                      "os": "Pop!_OS 26.04 noble",
                                      "command": "the machine question",
                                      "collected": "2026-12-31T10:00:00+0000"})
        return hub_store


class Asked:
    """The create-campaign handler with its transport stubbed, because these pins want the page and the record.

    `Handler.__init__` binds a socket and `_send`/`_redirect` answer a connection; neither is needed to see what the
    two-step form writes, so both are replaced and no socket is opened.
    """

    def __init__(self, store: Store):
        self.handler = serve.Handler.__new__(serve.Handler)
        self.handler.hub = serve.Hub(REPO, store)
        self.pages: list[tuple[int, str]] = []
        self.redirects: list[str] = []

    def _capture(self, status: int, body, _content_type: str = "") -> None:
        self.pages.append((status, body.decode("utf-8", "replace") if isinstance(body, bytes) else str(body)))

    def create(self, fields: dict[str, str]) -> None:
        """One POST to `/campaigns/new`, as far as the handler is concerned."""
        self.handler._send = self._capture
        self.handler._redirect = self.redirects.append
        self.handler._campaign_new(fields)

    def enqueue(self, fields: dict[str, str], *, campaign: str = "") -> dict:
        """One run asked for through a campaign, as far as the queue is concerned - no socket, no box."""
        self.handler._send = self._capture
        self.handler._redirect = self.redirects.append
        return self.handler._enqueue(fields, campaign=campaign)

    def reread(self, campaign_ident: str) -> None:
        """One POST to `/campaigns/<id>/re-read`: the person asking what the archives publish now."""
        self.handler._send = self._capture
        self.handler._redirect = self.redirects.append
        self.handler._campaign_reread(campaign_ident)

    @property
    def page(self) -> str:
        assert self.pages, "the handler answered nothing"
        return self.pages[-1][1]


def with_getter(getter, call):
    """Run `call` with the archive seam pointed at a fixture, and put it back after it.

    The seam is `hub.archives.GETTER`, not a knob on the server: every path that reads the archives honours it, so a pin
    cannot reach the vendor by forgetting to pass a getter.
    """
    archives.GETTER = getter
    try:
        return call()
    finally:
        archives.GETTER = None


class TestTheCreateFormAsksForABoxNotAVersion(SeededStore):
    def test_the_form_offers_the_boxes_the_hub_has_asked(self, store):
        """The release is chosen by pointing at a machine, and the machine's recorded answer is shown with it."""
        html = render.campaign_new_form(store, CHECKLISTS)
        assert "name=release_box" in html, "the form's only version-adjacent control is a box"
        assert HOST in html and "oryp14" in html and "Pop!_OS 26.04 noble" in html, \
            "the choice is shown as what the hub knows about that box, not as an address alone"
        assert "You type no version anywhere on this form" in html

    def test_a_box_the_hub_has_never_asked_is_offered_with_its_gap(self, store):
        """A box with no recorded release is not hidden: choosing it produces a sentence, not a guess."""
        store.save_box({"host": "10.17.99.9", "user": "system76", "state": "new",
                        "added": "2026-12-31T09:00:00+0000"})
        html = render.campaign_new_form(store, CHECKLISTS)
        assert "10.17.99.9" in html
        assert "never asked this box what release it runs" in html, \
            "the form says what is missing, so the resolution failure that follows is not a surprise"

    def test_no_field_on_the_form_takes_a_version(self, store):
        """Criterion 11's negative half: nothing to type, so nothing to type wrongly."""
        html = render.campaign_new_form(store, CHECKLISTS)
        for name in ("version", "expected_version", "commit"):
            assert f"name={name}" not in html and f'name="{name}"' not in html, name


class TestTheConfirmStepComesBeforeAnythingIsStored(SeededStore):
    def test_the_hub_reads_both_sides_and_creates_nothing_yet(self, store):
        """A first submit resolves and shows; the campaign record is written by the confirm step."""
        getter = answers()

        def attempt():
            asked = Asked(store)
            asked.create({"repo": "pop-os/cosmic-settings", "branch": BRANCH, "release_box": HOST})
            return asked

        asked = with_getter(getter, attempt)
        assert store.campaigns() == [], "nothing was stored, and the page says so"
        assert any("/staging/" in url for url in getter.asked), getter.asked
        assert any("/release/" in url for url in getter.asked), \
            "both archives, in one step: the candidate's branch and the release the box runs"
        page = asked.page
        assert "Nothing has been stored and no box has been contacted" in page
        assert VERSION in page, "the candidate's version, read from the branch"
        assert COMMIT in page, "and its commit tail, which is what makes a version one build"
        assert "name=confirm" in page, "and the way to say yes, carrying the same answers forward"

    def test_a_branch_that_has_aged_out_is_named_and_the_campaign_can_still_be_started(self, store):
        """A 404 branch is a normal event, and the confirmation page says which of the failures happened."""
        getter = Answers({"/dists/": {"status": 404, "body": b"", "error": "HTTP 404 Not Found"},
                          "/Packages.gz": {"status": 200, "body": gzip.compress(PACKAGES.encode()), "error": ""}})

        def attempt():
            asked = Asked(store)
            asked.create({"repo": "pop-os/cosmic-settings", "branch": BRANCH, "release_box": HOST})
            return asked

        page = with_getter(getter, attempt).page
        assert "the staging archive has no directory for this branch" in page, page[:1400]
        assert "not resolved" in page and "name=confirm" in page, \
            "creating anyway is allowed, with the failure printed: a campaign for a branch whose build has aged out " \
            "is still that branch's campaign, and the run's own build check is what refuses a wrong box"

    def test_a_box_on_another_release_refuses_the_pair_with_both_names(self, store):
        """A branch published for one release and a box on another do not make a comparison."""
        getter = answers(["resolute"])

        def attempt():
            asked = Asked(store)
            asked.create({"repo": "pop-os/cosmic-settings", "branch": BRANCH, "release_box": HOST})
            return asked

        page = with_getter(getter, attempt).page
        assert "published for resolute" in page and "the box is on noble" in page, page[:1400]

    def test_confirming_stores_the_versions_on_the_campaign(self, store):
        """The second submit creates the campaign and keeps what was read with it."""
        def attempt():
            asked = Asked(store)
            asked.create({"repo": "pop-os/cosmic-settings", "branch": BRANCH, "release_box": HOST,
                          "confirm": "1"})
            return asked

        asked = with_getter(answers(), attempt)
        assert len(store.campaigns()) == 1, store.campaigns()
        record = store.campaign(store.campaigns()[0]["id"])
        expectation = record["expectation"]
        assert expectation["candidate"]["version"] == VERSION, expectation
        assert expectation["baseline"]["ok"], expectation
        assert expectation["box"] == HOST, "the release a version belongs to, named"
        assert any("version read from the archives" in event["text"] for event in record["events"]), record["events"]
        assert asked.redirects and asked.redirects[0].startswith("/campaigns/"), asked.redirects

    def test_a_campaign_started_without_a_box_says_no_versions_were_read(self, store):
        """The absence is stated on the record and on the page, and nothing is fetched to fill it."""
        getter = answers()

        def attempt():
            asked = Asked(store)
            asked.create({"repo": "pop-os/cosmic-settings", "branch": BRANCH, "release_box": "", "confirm": "1"})
            return asked

        asked = with_getter(getter, attempt)
        assert getter.asked == [], "no box named, so no release to read lists for - and no fetch attempted"
        record = store.campaign(store.campaigns()[0]["id"])
        assert record["expectation"] == {}
        html = render.campaign_page(store, record["id"], checklists=CHECKLISTS)
        assert "No versions were read from the archives for this campaign" in html
        assert "judged against the build this hub declares for that suite and side" in html, \
            "the page says what a run from here is actually judged against instead"


class TestTheCampaignCarriesWhatWasRead(SeededStore):
    def expectation(self, store, *, candidate_ok: bool = True) -> dict:
        resolution = campaigns.resolve_sides(store, box=HOST, suite=SUITE, branch=BRANCH, getter=answers())
        if not candidate_ok:
            resolution["candidate"] = {"ok": False, "failure": "no branch", "branch": BRANCH,
                                       "reason": "the staging archive has no directory for this branch: "
                                                 "staging/pr-2378/ said 404"}
        return resolution

    def started(self, store, expectation: dict) -> dict:
        return campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch=BRANCH,
                                        checklists=CHECKLISTS, expectation=expectation)["campaign"]

    def test_the_page_shows_both_versions_with_the_stamp_they_were_read(self, store):
        record = self.started(store, self.expectation(store))
        html = render.campaign_page(store, record["id"], checklists=CHECKLISTS)
        assert VERSION in html and COMMIT in html, "both ways a version names a build, on the page"
        assert "Read from the archives" in html and f"<code>{HOST}</code>" in html, \
            "and the date of the answer, because a staging branch moves"

    def test_the_page_shows_a_side_the_archives_could_not_answer(self, store):
        record = self.started(store, self.expectation(store, candidate_ok=False))
        html = render.campaign_page(store, record["id"], checklists=CHECKLISTS)
        assert "not resolved" in html and "no directory for this branch" in html, \
            "the gap is on the campaign, where a run would be started from, not only in a log"

    def test_rendering_a_campaign_page_never_fetches(self, store):
        """The page prints what is stored.  A view that refreshed the archive would make the vendor part of a load."""
        record = self.started(store, self.expectation(store))
        getter = answers()
        with_getter(getter, lambda: (render.campaign_page(store, record["id"], checklists=CHECKLISTS),
                                     render.campaigns_home(store, checklists=CHECKLISTS)))
        assert getter.asked == [], getter.asked

    def test_a_resolved_version_is_a_proposal_not_a_build_claim(self, store):
        """The wording keeps the archive answer and the run's own check apart."""
        record = self.started(store, self.expectation(store))
        html = render.campaign_page(store, record["id"], checklists=CHECKLISTS)
        assert "asked to install" in html and "still has to prove it ran them" in html
        block = html.split('<h2>The two sides</h2>')[1].split("<dl")[0]
        for word in ("proven", "regression", "passed"):
            assert word not in block, f"{word} in the expectation block: a version nobody has run earns no verdict"


class TestReadingTheVersionsAgain(SeededStore):
    """A branch is rebuilt when it moves, so a campaign's two versions have a shelf life (criterion 11).

    The refresh has to be something a person asks for - a campaign page that re-resolved on view would tie reading a
    record to the vendor's uptime and would change what the record means between two views.  These pins hold what the
    asking does: the campaign's answer moves, the event names both versions, a run queued afterwards is judged against
    the new one, and an archive that did not answer destroys nothing.
    """

    moved_packages = PACKAGES.replace(VERSION, MOVED_VERSION)

    def opened(self, store) -> dict:
        """A campaign as criterion 11 creates it: both versions read from the fixture vendor at creation."""
        resolution = with_getter(answers(), lambda: campaigns.resolve_sides(store, box=HOST, suite=SUITE,
                                                                           branch=BRANCH))
        record = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch=BRANCH,
                                          checklists=CHECKLISTS, expectation=resolution)["campaign"]
        assert record["expectation"]["candidate"]["version"] == VERSION, record["expectation"]
        return record

    def test_a_re_read_moves_the_campaign_and_says_which_side_moved(self, store):
        record = self.opened(store)
        outcome = with_getter(answers(candidate_packages=MOVED_PACKAGES),
                              lambda: campaigns.re_read(store, record["id"]))
        assert outcome["ok"] and outcome["changed"] == ["candidate"], outcome
        stored = store.campaign(record["id"])["expectation"]
        assert stored["candidate"]["version"] == MOVED_VERSION, stored
        assert stored["candidate"]["commit"] == MOVED_COMMIT, stored
        assert "conflict" not in stored["candidate"] or not stored["candidate"]["conflict"], stored["candidate"]
        assert stored["baseline"]["version"] == VERSION, "the release archive did not move, and that is said too"
        events = [event["text"] for event in store.campaign(record["id"])["events"]]
        label = builds.SIDE_LABEL["candidate"]
        assert any(f"{label} moved" in text and MOVED_VERSION in text and VERSION in text for text in events), events

    def test_a_side_the_archives_could_not_answer_keeps_its_previous_answer(self, store):
        """A vendor that will not answer is a network fact, not a licence to forget what was read yesterday."""
        record = self.opened(store)
        getter = Answers({"/dists/": {"status": 404, "body": b"", "error": "HTTP 404 Not Found"},
                          "/Packages.gz": gzipped(MOVED_PACKAGES)})
        outcome = with_getter(getter, lambda: campaigns.re_read(store, record["id"]))
        assert not outcome["ok"] and outcome["failed"] == ["candidate"], outcome
        stored = store.campaign(record["id"])["expectation"]
        assert stored["candidate"]["version"] == VERSION, "the version the last run was measured against survives"
        assert "404" in str(stored["candidate"].get("warning")), stored["candidate"]
        html = render.campaign_page(store, record["id"], checklists=CHECKLISTS)
        assert "no directory for this branch" in html, html[:1400]
        assert "its previous answer is kept" in html, "the page says the old version survives, and why"

    def test_a_run_queued_after_a_re_read_is_judged_against_the_new_version(self, store):
        """The point of refreshing: the next job, not the last one."""
        record = self.opened(store)
        with_getter(answers(candidate_packages=MOVED_PACKAGES), lambda: campaigns.re_read(store, record["id"]))
        asked = Asked(store)
        asked.enqueue({"host": HOST, "suite": SUITE, "build": "candidate"}, campaign=record["id"])
        job = store.job(store.jobs()[0]["id"])
        assert job["expected"]["version"] == MOVED_VERSION, job
        assert MOVED_COMMIT in job["id"], "and the job's own id names the build it will be judged against"

    def test_the_notice_never_promises_nothing_changed_when_an_archive_refused(self, store):
        """A side the vendor would not answer is not evidence that the vendor published the same thing.

        Caught on the live hub rather than offline: a campaign whose branch had aged out came back from a re-read
        reading "nothing the archives publish has changed", over a side whose package list the vendor had refused.
        The hub had fallen back to its own cached copy - which is the right thing to keep and the wrong thing to
        report as current - so the answer it printed was a cache, and the sentence called it an agreement.
        """
        record = self.opened(store)
        getter = Answers({"/dists/": listing([CODENAME]),
                          f"staging/{BRANCH}/dists/{CODENAME}/main/binary-amd64/Packages.gz":
                              {"status": 404, "body": b"", "error": "HTTP 404 Not Found"},
                          "release/dists/noble/main/binary-amd64/Packages.gz": gzipped(PACKAGES)})

        def attempt():
            asked = Asked(store)
            asked.reread(record["id"])
            return asked

        asked = with_getter(getter, attempt)
        page = asked.page
        assert "nothing the archives publish has changed" not in page, \
            "the hub was refused for one side, so it may not report agreement for it"
        # The apostrophe in "the hub's cached list" is escaped by `hub.theme.esc`, so the needle stops after it - the
        # same trap the other page needles document.
        assert "cached list, not from the archive" in page, page[:1400]
        assert "404" in page, "the refusal itself stays on the page, beside the side it belongs to"
        stored = store.campaign(record["id"])["expectation"]
        assert stored["candidate"]["version"] == VERSION and stored["candidate"].get("warning"), stored["candidate"]
        assert stored["baseline"]["version"] == VERSION, "the side that did answer is unchanged, and said as such"

    def test_the_re_read_sentence_names_what_the_archives_actually_did(self, store):
        """The three shapes a re-read can come back with, each said in its own words.

        `re_read_notice` is where the difference between "it moved", "the vendor refused" and "the vendor refused and
        we answered from our own cache" has to survive: all three leave a version on the page, and only the first one
        means the hub knows what the archive publishes today.
        """
        label = builds.SIDE_LABEL["candidate"]
        answered = {"baseline": {"ok": True, "version": VERSION}, "candidate": {"ok": True, "version": VERSION}}
        assert campaigns.re_read_notice({"changed": ["candidate"], "failed": []}, answered) == \
            f"The two versions were read again: {label} moved"
        quiet = campaigns.re_read_notice({"changed": [], "failed": []}, answered)
        assert "nothing the archives publish has changed" in quiet, \
            "a re-read the archives answered in full is allowed to say nothing moved"
        refused = {"baseline": {"ok": True, "version": VERSION}, "candidate": {"ok": True, "version": VERSION,
                                                                             "warning": "the archive did not answer"}}
        assert f"{label} could not be re-read; its previous answer is kept" in \
            campaigns.re_read_notice({"changed": [], "failed": ["candidate"]}, refused)
        cached = campaigns.re_read_notice({"changed": [], "failed": []}, refused)
        assert f"{label} came from the hub's cached list, not from the archive" in cached, \
            "the shape the live hub actually produced: an answer that came from the hub's own cache, not from the vendor"
        assert "nothing the archives publish has changed" not in cached
        gone = {"baseline": {"ok": True, "version": VERSION}}
        notice = campaigns.re_read_notice({"changed": [], "failed": ["candidate"]}, gone)
        assert f"{label} could not be re-read" in notice and "previous answer is kept" not in notice, \
            "a side with no previous answer has nothing to keep, and must not be said to have one"

    def test_the_campaign_page_offers_the_reading_to_campaigns_that_have_an_answer(self, store):
        record = self.opened(store)
        html = render.campaign_page(store, record["id"], checklists=CHECKLISTS)
        assert f'"/campaigns/{record["id"]}/re-read"' in html
        assert "Read the two versions again" in html
        assert "keeps the build it was judged against" in html, "the past is not rewritten, and the page says so"

    def test_a_campaign_that_named_no_box_is_refused_and_offers_nothing(self, store):
        record = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2402",
                                          checklists=CHECKLISTS)["campaign"]
        getter = answers()
        outcome = with_getter(getter, lambda: campaigns.re_read(store, record["id"]))
        assert not outcome["ok"] and "without naming a box" in outcome["reason"], outcome
        assert getter.asked == [], "a refusal does not fetch"
        html = render.campaign_page(store, record["id"], checklists=CHECKLISTS)
        assert "/re-read" not in html, "no control that cannot work"

    def test_the_handler_answers_with_the_page_and_what_moved(self, store):
        """The result is shown, not redirected away: 'nothing has changed' is worth having on screen."""
        record = self.opened(store)

        def attempt():
            asked = Asked(store)
            asked.reread(record["id"])
            return asked

        asked = with_getter(answers(candidate_packages=MOVED_PACKAGES), attempt)
        assert asked.pages and asked.pages[-1][0] == 200, asked.pages
        page = asked.page
        assert "The two versions were read again" in page and f"{builds.SIDE_LABEL['candidate']} moved" in page, \
            page[:1400]
        assert MOVED_VERSION in page, "and the new answer is on the page, not only in the notice"


class TestAFreshCopyNeverAnswersAnExplicitAsk(SeededStore):
    """`force` is the difference between a resolution and a refresh, and it has to be real.

    The freshness windows are what stop a hub re-fetching a few megabytes on every page, and they are also what would
    make "read the versions again" answer with the answer the person already has.  A pin that could not see the fetch
    could not tell those two apart.
    """

    def test_a_fresh_cached_copy_answers_without_re_reading_the_package_list(self, store):
        getter = answers()
        cache = pathlib.Path(store.root) / "archives"
        first = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch=BRANCH,
                                 getter=getter, cache_dir=cache)
        assert first["ok"] and first["from"] == "fetched", first
        lists = [url for url in getter.asked if url.endswith("Packages.gz")]
        again = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch=BRANCH,
                                 getter=getter, cache_dir=cache)
        assert again["from"] == "cached", again
        assert [url for url in getter.asked if url.endswith("Packages.gz")] == lists, \
            "the megabyte list is the thing the cache exists to avoid re-reading; the small `dists/` listing is " \
            "still asked, because which releases a branch publishes is exactly what can change"

    def test_an_explicit_ask_fetches_even_inside_the_window(self, store):
        getter = answers()
        cache = pathlib.Path(store.root) / "archives"
        archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch=BRANCH,
                         getter=getter, cache_dir=cache)
        asked_after_first = len(getter.asked)
        forced = archives.resolve(store, box=HOST, suite=SUITE, archive="staging", branch=BRANCH,
                                  getter=getter, cache_dir=cache, force=True)
        assert forced["from"] == "fetched", forced
        assert len(getter.asked) > asked_after_first, "the archive was asked again, which is what was asked for"
class TestTheVersionsTravelToTheRun(SeededStore):
    """Criterion 11's second half: a version that was read has to be the version the run is judged against.

    A resolution that only decorates the campaign page would be a description, not a rule.  These pins follow the
    version from the campaign record into the job, into the id, into the build check, and onto the run page - because
    the sentence "this run matched" means nothing unless everyone involved agrees what it matched against.
    """

    def expectation(self, store) -> dict:
        return campaigns.resolve_sides(store, box=HOST, suite=SUITE, branch=BRANCH, getter=answers())

    def started(self, store, expectation: dict) -> dict:
        return campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch=BRANCH,
                                        checklists=CHECKLISTS, expectation=expectation)["campaign"]

    def test_the_queued_job_carries_the_campaigns_answer(self, store):
        """The job is where the answer stops being a page detail: it is what the worker will judge against."""
        record = self.started(store, self.expectation(store))
        asked = Asked(store)
        asked.enqueue({"host": HOST, "suite": SUITE, "build": "candidate"}, campaign=record["id"])
        job = store.job(store.jobs()[0]["id"])
        assert job["expected"]["version"] == VERSION, job
        assert job["expected"]["commit"] == COMMIT, "the two halves of what makes this version one build"
        assert job["expected_from"] == "archives", "and where it came from, on the record"

    def test_a_job_for_a_campaign_with_no_archive_answer_carries_none(self, store):
        """No resolved version, nothing attached - and the build check then falls back, which it says out loud."""
        record = self.started(store, {})
        asked = Asked(store)
        asked.enqueue({"host": HOST, "suite": SUITE, "build": "candidate"}, campaign=record["id"])
        job = store.job(store.jobs()[0]["id"])
        assert "expected" not in job, job

    def test_the_job_id_names_the_version_the_run_will_be_judged_against(self, store):
        """An id naming the Settings declaration would describe a judgement this job is not going to make."""
        settings_only = builds.job_slug(store.load_config(), {"suite": SUITE, "build": "candidate", "host": HOST})
        with_archive = builds.job_slug(store.load_config(), {"suite": SUITE, "build": "candidate", "host": HOST,
                                                            "expected": {"version": VERSION, "commit": COMMIT}})
        assert "no-version-declared" in settings_only, settings_only
        assert "no-version-declared" not in with_archive and COMMIT in with_archive, with_archive

    def test_the_build_check_prefers_the_jobs_version(self, store):
        """One expectation wins, and the record says which: the job's, because it is the one shown before the run.

        The Settings page here declares a different version on purpose.  If the check used it, the run would be
        refused for running the build its own campaign asked for - the mistake this whole slice exists to prevent.
        """
        box_answer = {"cosmic-settings": {"installed": VERSION, "candidate": VERSION, "commit": COMMIT}}
        result = worker.build_check(store, HOST, SUITE, "candidate",
                                    expected={"version": VERSION, "commit": COMMIT},
                                    expected_from="archives", evidence=("the box's policy answer", box_answer))
        assert result["verdict"] == "matched", result
        assert result["expected_from"] == "archives", result
        assert result["expected"]["version"] == VERSION, result

    def test_the_same_box_answer_against_the_declaration_is_a_different_fact(self, store):
        """The fallback still works, and it is labelled as the fallback."""
        box_answer = {"cosmic-settings": {"installed": VERSION, "candidate": VERSION, "commit": COMMIT}}
        result = worker.build_check(store, HOST, SUITE, "candidate",
                                    evidence=("the box's policy answer", box_answer))
        assert result["expected_from"] == "settings", result
        assert result["verdict"] == "not declared", \
            "this hub declares nothing for this suite, so nothing validated the box's answer - which is a different " \
            "fact from the campaign's, and the two records have to say which is which"

    def test_the_run_page_says_where_the_expectation_came_from(self, store):
        """A reader weighing `mismatched` needs to know which promise to go and fix."""
        run_id = "20261231T120000Z-archive"
        store.save_run(HOST, run_id, {
            "host": HOST, "run_id": run_id, "suite": SUITE, "run_status": "finished",
            "started": "2026-12-31T12:00:00+0000",
            "build": {"side": "candidate", "verdict": "matched", "subject": "cosmic-settings",
                      "expected": {"version": VERSION, "commit": COMMIT}, "expected_from": "archives",
                      "found": {"cosmic-settings": {"installed": VERSION, "commit": COMMIT}}, "detail": []}})
        html = render.run(store, HOST, run_id)
        assert "read from the archives when the campaign was named" in html, html.count("<table")
        older = "20261231T120001Z-older"
        store.save_run(HOST, older, {
            "host": HOST, "run_id": older, "suite": SUITE, "run_status": "finished",
            "started": "2026-12-31T12:00:01+0000",
            "build": {"side": "candidate", "verdict": "matched", "subject": "cosmic-settings",
                      "expected": {"version": VERSION}, "found": {}, "detail": []}})
        page = render.run(store, HOST, older)
        assert "read from the archives when the campaign was named" not in page, \
            "a record that does not say where its expectation came from is not narrated into one"

    def test_the_box_page_shows_what_a_queued_run_will_be_judged_against(self, store):
        """Before a job has a build check, the queue row still has to answer what it is a claim about."""
        record = self.started(store, self.expectation(store))
        asked = Asked(store)
        asked.enqueue({"host": HOST, "suite": SUITE, "build": "candidate"}, campaign=record["id"])
        html = render.box(store, HOST)
        assert VERSION in html and "read from the archives when the campaign was named" in html, html[:1200]

    def test_an_unmeasured_side_names_the_build_it_is_waiting_for(self, store):
        """Criterion 11's last gap: "not measured" says something is missing, the version says what would count."""
        record = self.started(store, self.expectation(store))
        html = render.campaign_page(store, record["id"], checklists=CHECKLISTS)
        assert "a run from this campaign would be asked to install" in html
        assert f"<code>{VERSION} (commit {COMMIT})</code>" in html, "the version and its commit, in a machine fact"
        line = campaign_export.side_line("candidate", {"candidate": None}, lambda host: {},
                                         record["expectation"])
        assert "not measured" in line and VERSION in line and COMMIT in line, line
        assert "would be asked to install" in line, line
        bare = campaign_export.side_line("candidate", {"candidate": None}, lambda host: {})
        assert "not measured" in bare and VERSION not in bare, bare

    def test_a_side_the_archives_could_not_answer_promises_nothing(self, store):
        """The absence keeps its own sentence; a failed resolution must not become a version with no source."""
        expectation = self.expectation(store)
        expectation["candidate"] = {"ok": False, "failure": "no branch", "reason": "no directory for this branch"}
        record = self.started(store, expectation)
        html = render.campaign_page(store, record["id"], checklists=CHECKLISTS)
        assert html.count("would be asked to install") == 1, \
            "the resolved side names the build it waits for, the failed side names nothing - one cell each"
        assert "no run picked for this side yet" in html and "no directory for this branch" in html
        line = campaign_export.side_line("candidate", {"candidate": None}, lambda host: {}, expectation)
        assert line.count("—") == 2 and VERSION not in line, line
        baseline_line = campaign_export.side_line("baseline", {"baseline": None}, lambda host: {}, expectation)
        assert VERSION in baseline_line and "would be asked to install" in baseline_line, baseline_line
