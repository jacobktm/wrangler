"""The route table, walked over a real socket on the loopback interface.

Acceptance criterion 8 of issue #1 is about the address bar: a page's title is not an ip address or a bare timestamp,
and the label a person clicks in the nav is the page the URL resolves to.  That cannot be pinned by calling a render
function - a render function has no URL - so this module starts the hub's own handler on `127.0.0.1` with an ephemeral
port and asks it for pages, the way a browser would.

No box and no lab network: the only socket here is the hub talking to itself.  The worker thread is not started, so
nothing can reach a machine; the store is built in a temporary directory.
"""
from __future__ import annotations

import json
import pathlib
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from hub import campaigns, render
from hub.serve import Handler, Hub
from hub.store import Store
from hub.theme import BRAND, NAV

REPO = pathlib.Path(__file__).resolve().parents[1]
CHECKLISTS = REPO / "checklists"
SUITE = "cosmic-settings"
HOST_A = "10.17.91.235"
CURRENT_DIGEST = "e384a4b3a81e"


def seed(store: Store) -> str:
    """One campaign with one measured run on one box, and the bundle that backs it."""
    campaign = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                         checklists=CHECKLISTS)
    verdicts = {"bluetooth.pairing": "passed"}
    store.save_run(HOST_A, "20261230T211807Z-baseaaaa", {
        "host": HOST_A, "run_id": "20261230T211807Z-baseaaaa", "suite": SUITE,
        "started": "2026-12-30T21:18:07+0000", "run_status": "finished",
        "build": {"side": "baseline", "verdict": "matched", "found": {SUITE: {"installed":
                  "1.12.0~1798041764~26.04~93fdf5e"}}},
        "checklist": {"digest": CURRENT_DIGEST, "suites": {SUITE: {"items": 40, "added": 4}}}})
    bundle = store.run_dir(HOST_A, "20261230T211807Z-baseaaaa") / "bundle"
    (bundle / "items" / "bluetooth.pairing").mkdir(parents=True, exist_ok=True)
    (bundle / "items" / "bluetooth.pairing" / "run.log").write_text("witness said so\n", encoding="utf-8")
    (bundle / "manifest.json").write_text(json.dumps(
        {"created": "2026-12-30T21:18:07Z", "status": "finished",
         "tests": [{"id": name, "status": status} for name, status in verdicts.items()]}), encoding="utf-8")
    store.save_machine(HOST_A, {"host": HOST_A, "model": "oryp14", "product": "", "vendor": "System76",
                                "hostname": "lab", "os": "Pop!_OS 26.04", "collected": "2026-12-30T21:18:07+0000"})
    campaigns.choose_baseline(store, campaign["id"], host=HOST_A, run_id="20261230T211807Z-baseaaaa",
                              current_digest=CURRENT_DIGEST)
    return campaign["id"]


class Served:
    """The hub, on a port the operating system chose, with no worker behind it."""

    def __enter__(self):
        import tempfile

        self.store = Store(pathlib.Path(tempfile.mkdtemp(prefix="hub-routes-")) / "store")
        self.campaign = seed(self.store)
        Handler.hub = Hub(REPO, self.store)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        return self

    def __exit__(self, *_exception):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def get(self, path: str) -> tuple[int, str]:
        with urllib.request.urlopen(self.base + path, timeout=10) as response:  # noqa: S310 - loopback only
            return response.status, response.read().decode("utf-8", "replace")

    def post(self, path: str, fields: dict[str, str]) -> tuple[int, str, str]:
        payload = "&".join(f"{key}={value}" for key, value in fields.items()).encode()
        request = urllib.request.Request(  # noqa: S310 - loopback only
            self.base + path, data=payload, headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read().decode("utf-8", "replace"), response.url
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8", "replace"), ""


class TestTheAddressBar:
    def test_the_front_door_is_the_campaigns_page_and_the_old_one_redirects_to_it(self):
        """One front door.  A bookmark and a nav link must not end up on two different dashboards."""
        with Served() as hub:
            status, html = hub.get("/campaigns")
            assert status == 200 and "Campaigns" in html
            status, html = hub.get("/")
            assert status == 200, "the redirect was followed"
            assert 'href="/campaigns"' in html and "Latest campaign" in html or "No campaigns yet" in html

    def test_every_nav_label_resolves_to_a_page_that_is_about_that_thing(self):
        """Criterion 8, the half about the nav: the words in the bar are the pages, not aliases for them.

        A nav entry that 404s is worse than no nav entry, because it teaches a person to stop trusting the bar.
        """
        with Served() as hub:
            for href, label in NAV:
                status, html = hub.get(href)
                assert status == 200, f"the nav offers {label!r} at {href}, which does not answer"
                assert label.lower() in html.lower(), f"{href} does not read as {label!r}"
            href, name = BRAND
            status, _html = hub.get(href)
            assert status == 200, f"the brand link {href} does not answer"
            assert name, "the brand has a name"

    def test_a_page_title_is_a_thing_and_never_an_address_or_a_bare_stamp(self):
        """Criterion 8, the other half: `<title>` says what the page is.

        An ip address in a title makes two pages indistinguishable in a browser's tab strip, and a timestamp makes a
        page about a moment rather than about a run.
        """
        import re

        with Served() as hub:
            for path in ("/campaigns", f"/campaigns/{hub.campaign}", "/glossary", "/checklists",
                         "/boxes", "/history", "/runs/20261230T211807Z-baseaaaa"):
                _status, html = hub.get(path)
                title = re.search(r"<title>(.*?)</title>", html, flags=re.DOTALL)
                assert title, f"{path} has no title"
                text = title.group(1).strip()
                assert text and not re.search(r"\d{1,3}(\.\d{1,3}){3}", text), f"{path} titles an address: {text!r}"
                assert not re.fullmatch(r"[\d:TZ+-]+", text), f"{path} titles a timestamp: {text!r}"

    def test_the_new_routes_answer_and_the_old_ones_are_still_reachable(self):
        """Section 8's migration rule in one pin: the new pages are here, and nothing is unreachable yet."""
        with Served() as hub:
            for path in ("/campaigns", f"/campaigns/{hub.campaign}", f"/campaigns/{hub.campaign}/checklist.md",
                         "/glossary", "/checklists", "/checklists/cosmic-settings", "/boxes", "/history",
                         "/runs/20261230T211807Z-baseaaaa",
                         "/coverage", "/items", "/jobs", "/running", "/start", "/export", "/settings"):
                status, _html = hub.get(path)
                assert status == 200, f"{path} answered {status}"

    def test_the_export_route_returns_the_document_not_a_page_around_it(self):
        """A reviewer pastes this into a pull request, so it arrives as markdown and nothing else."""
        with Served() as hub:
            status, text = hub.get(f"/campaigns/{hub.campaign}/checklist.md")
            assert status == 200
            assert text.startswith("# Regression checklist:"), text[:80]
            assert "<html" not in text, "the export is a document, not chrome with a document in it"

    def test_a_run_addressed_by_its_own_id_lands_on_that_run(self):
        """`/runs/<id>` is how a campaign and a comparison name a run; the address has to resolve."""
        with Served() as hub:
            status, html = hub.get("/runs/20261230T211807Z-baseaaaa")
            assert status == 200 and "20261230T211807Z-baseaaaa" in html
            status, html = hub.get("/runs/20310101T000000Z-nothing")
            assert "No run with that id" in html, "a missing run says so, and says where to look instead"


class TestPostingACampaign:
    def test_naming_a_pull_request_creates_a_page_that_exists(self):
        """The create flow ends at the campaign, because the next question is about that campaign."""
        with Served() as hub:
            status, _html, url = hub.post("/campaigns/new", {"repo": "pop-os/cosmic-settings",
                                                             "branch": "pr-2400"})
            assert status == 200, status
            assert "/campaigns/pop-os_cosmic-settings-pr-2400" in url, url
            assert hub.store.campaign("pop-os_cosmic-settings-pr-2400").get("id")

    def test_a_campaign_for_an_unknown_package_is_refused_on_the_page_not_in_a_log(self):
        """The refusal is the interface: it has to be where the person is, with the alternative named."""
        with Served() as hub:
            status, html, _url = hub.post("/campaigns/new", {"repo": "pop-os/cosmic-applets", "branch": "pr-1"})
            assert status == 400, status
            assert "no checklist for" in html and "cosmic-settings" in html

    def test_a_run_requested_for_a_campaign_ties_the_job_to_that_campaign(self):
        """Criterion 3 over HTTP: after this POST, the campaign page shows the run it asked for."""
        with Served() as hub:
            status, _html, _url = hub.post(f"/campaigns/{hub.campaign}/start",
                                           {"host": HOST_A, "user": "system76", "side": "candidate",
                                            "password": "not-a-real-password"})
            assert status == 200, status
            jobs = hub.store.jobs_for(hub.campaign)
            assert len(jobs) == 1 and jobs[0]["build"] == "candidate", jobs
            assert jobs[0]["suite"] == SUITE, "the suite came from the campaign"
            _status, html = hub.get(f"/campaigns/{hub.campaign}")
            assert "job-" in html, "the campaign page names the run it started"

    def test_a_run_requested_for_a_box_outside_the_lab_range_is_refused(self):
        """The redesign does not relax the one rule that keeps the hub from sshing anywhere."""
        with Served() as hub:
            status, html, _url = hub.post(f"/campaigns/{hub.campaign}/start",
                                          {"host": "192.168.1.1", "user": "system76", "side": "candidate"})
            assert status == 400, status
            assert "not in the lab range" in html
            assert hub.store.jobs_for(hub.campaign) == [], "a refused run leaves nothing queued"

    def test_the_glossary_defines_every_word_the_site_uses_and_the_pages_point_at_it(self):
        """Criterion 5: one vocabulary, defined in one place, and a page that links to it instead of re-explaining.

        Checked the honest way.  The glossary has to spell every term the vocabulary module knows; a campaign page may
        use only words from that set; and a page that uses them links to where they mean something.  The second half is
        what catches the actual failure mode - a page inventing a sixteenth spelling of absence, which by construction
        is not in the glossary.
        """
        import re

        from hub import vocabulary as words

        with Served() as hub:
            _status, glossary = hub.get("/glossary")
            for term in (words.PASSED, words.FAILED, words.UNKNOWN, words.NOT_RUN,
                         words.NO_TEST_YET, words.MANUAL_PENDING, words.NEEDS_STAND_IN, words.DESELECTED,
                         words.PROVEN, words.REGRESSION, words.FIXED, words.FAILING_BOTH,
                         words.CANDIDATE_ONLY, words.BASELINE_ONLY, words.NO_VERDICT):
                assert term in glossary, f"the glossary does not define {term!r}"
            _status, page = hub.get(f"/campaigns/{hub.campaign}")
            known = set(words.VERDICTS) | set(words.ABSENCE_REASONS) | set(words.COMPARISON_ORDER) \
                | set(words.CAMPAIGN_STATES)
            used = set(re.findall(r'<span class="badge b-[a-z-]+">([^<]+)</span>', page))
            unknown = {word for word in used if word not in known}
            assert not unknown, f"the campaign page uses words the glossary has never heard of: {unknown}"
            assert 'href="/glossary"' in page, "a page that shows a status word links to where it is defined"
