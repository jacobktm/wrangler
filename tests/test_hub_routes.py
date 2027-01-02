"""The route table, walked over a real socket on the loopback interface.

Acceptance criterion 8 of issue #1 is about the address bar: a page's title is not an ip address or a bare timestamp,
and the label a person clicks in the nav is the page the URL resolves to.  That cannot be pinned by calling a render
function - a render function has no URL - so this module starts the hub's own handler on `127.0.0.1` with an ephemeral
port and asks it for pages, the way a browser would.

No box and no lab network: the only socket here is the hub talking to itself.  The worker thread is not started, so
nothing can reach a machine; the store is built in a temporary directory.  Where a route would shell out - adding a
box, which is three ssh calls and a deploy - `Hub.run_command` is replaced with something that answers like a box,
so the pins can watch the hub's own state change without a machine being dialled.
"""
from __future__ import annotations

import json
import pathlib
import re
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import ThreadingHTTPServer

from hub import campaigns, render
from hub import vocabulary as words
from hub.checklist import digest as checklist_digest
from hub.serve import Handler, Hub
from hub.store import Store
from hub.theme import BRAND, NAV


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse to chase a redirect, so a pin can read the Location header the hub sent.

    urllib's default handler turns a 303 into a fetch of the destination; a pin about **where a bookmark lands**
    has to see the header itself, or it would pass on a wrong Location that happens to lead to a live page.
    """

    def redirect_request(self, request, fp, code, msg, headers, newurl):  # noqa: ARG002 - harness signature
        return None

REPO = pathlib.Path(__file__).resolve().parents[1]
CHECKLISTS = REPO / "checklists"
SUITE = "cosmic-settings"
HOST_A = "10.17.91.235"
#: A second address for the pins that need two boxes - adding one, filtering runs by campaign.  It is a fixture,
#: and these pins dial nothing: `Hub.run_command` is replaced, so no ssh leaves the process.
HOST_B = "10.17.90.120"
#: The three runs `seed` writes: a baseline, a candidate that found something, and the newer candidate that
#: superseded it.  Named because criterion 10's pins and criterion 5's pins both have to cite them exactly.
RUN_BASE = "20261229T100000Z-baseaaaa"
RUN_OLDER = "20261230T080000Z-olderbbb"
RUN_NEWEST = "20261230T211807Z-candcccc"
#: The revision this checkout's checklists actually are.  A fixture that invented one would make every campaign in
#: these pins internally consistent and externally wrong: the hub refuses a baseline measured against a different
#: revision, and that refusal is only testable against the revision the hub really stands on.
CURRENT_DIGEST = checklist_digest(CHECKLISTS)


def _run(store: Store, run_id: str, *, verdict: str, version: str, started: str,
         side: str, campaign: str = "", host: str = HOST_A) -> None:
    """One collected run: the meta a worker would have written, and the bundle behind it."""
    store.save_run(host, run_id, {
        "host": host, "run_id": run_id, "suite": SUITE, "started": started, "run_status": "finished",
        "campaign": campaign, "campaign_side": side,
        "build": {"side": side, "verdict": "matched", "found": {SUITE: {"installed": version}}},
        "checklist": {"digest": CURRENT_DIGEST, "suites": {SUITE: {"items": 40, "added": 4}}}})
    bundle = store.run_dir(host, run_id) / "bundle"
    (bundle / "items" / "bluetooth.pairing").mkdir(parents=True, exist_ok=True)
    (bundle / "items" / "bluetooth.pairing" / "run.log").write_text("witness said so\n", encoding="utf-8")
    (bundle / "manifest.json").write_text(json.dumps(
        {"created": started.replace(" ", "T"), "status": "finished",
         "tests": [{"id": "bluetooth.pairing", "status": verdict}]}), encoding="utf-8")


def seed(store: Store) -> str:
    """A campaign with a baseline and two candidate runs - one of which found something and was superseded.

    Three runs, deliberately.  One campaign with one run cannot express acceptance criterion 10, which is about
    putting the run that found a regression back on the table beside the baseline after the fix lands.
    """
    campaign = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                         checklists=CHECKLISTS)
    ident = campaign["id"]
    store.save_machine(HOST_A, {"host": HOST_A, "model": "oryp14", "product": "", "vendor": "System76",
                                "hostname": "lab", "os": "Pop!_OS 26.04", "collected": "2026-12-30T21:18:07+0000"})
    _run(store, "20261229T100000Z-baseaaaa", verdict="passed", version="1.12.0~1798041764~26.04~93fdf5e",
         started="2026-12-29T10:00:00+0000", side="baseline")
    _run(store, "20261230T080000Z-olderbbb", verdict="failed", version="1.12.0~1798469446~26.04~081599f",
         started="2026-12-30T08:00:00+0000", side="candidate", campaign=ident)
    _run(store, "20261230T211807Z-candcccc", verdict="passed", version="1.12.0~1798900000~26.04~aabbccd",
         started="2026-12-30T21:18:07+0000", side="candidate", campaign=ident)
    campaigns.choose_baseline(store, ident, host=HOST_A, run_id="20261229T100000Z-baseaaaa",
                              current_digest=CURRENT_DIGEST)
    campaigns.add_candidate(store, ident, host=HOST_A, run_id="20261230T080000Z-olderbbb")
    campaigns.add_candidate(store, ident, host=HOST_A, run_id="20261230T211807Z-candcccc")
    return ident


class Served:
    """The hub, on a port the operating system chose, with no worker behind it."""

    def __enter__(self):
        import tempfile

        self.store = Store(pathlib.Path(tempfile.mkdtemp(prefix="hub-routes-")) / "store")
        self.campaign = seed(self.store)
        Handler.hub = Hub(REPO, self.store)
        self.hub = Handler.hub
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

    def get_status(self, path: str) -> int:
        """The status code of a GET, without urllib raising on the error codes.

        A pin that wants to say "this route answers 404" needs the number, and `get` turning 404 into an exception is
        urllib's choice, not the hub's.
        """
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as response:  # noqa: S310 - loopback only
                return response.status
        except urllib.error.HTTPError as error:
            return error.code

    def redirect_to(self, path: str) -> tuple[int, str]:
        """The status and Location of a redirect, without urllib following it.

        The claim being pinned is **where a bookmark lands**, and urllib chasing the 303 to its destination would
        answer a different question - a wrong Location that happens to land on a live page would pass.
        """
        request = urllib.request.Request(self.base + path,  # noqa: S310 - loopback only
                                         method="GET")
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(request, timeout=10) as response:
                return response.status, response.headers.get("Location", "")
        except urllib.error.HTTPError as error:
            return error.code, error.headers.get("Location", "")

    def post(self, path: str, fields: dict[str, str]) -> tuple[int, str, str]:
        payload = "&".join(f"{key}={value}" for key, value in fields.items()).encode()
        request = urllib.request.Request(  # noqa: S310 - loopback only
            self.base + path, data=payload, headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read().decode("utf-8", "replace"), response.url
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8", "replace"), ""


class TestAddingABoxOverHttp:
    """Criterion 2 through the address bar: one form, and a named state whatever the box does.

    The hub is served for real here; the box is not.  `Hub.run_command` is the seam that lets a pin answer like a
    machine without dialling one - a pin that ssh'd to a lab box would be a product test, and this project does not
    run those on the workstation.
    """

    MODEL_ANSWER = ("model=oryp14\nproduct=Darter Pro\nvendor=System76\nhostname=lab-box\n"
                    "os=Pop!_OS 26.04 noble\n")

    class Fake:
        """Answers the three steps in order, and remembers what it was asked."""

        def __init__(self, *, unreachable: bool = False):
            self.unreachable = unreachable
            self.asked: list[list[str]] = []

        def __call__(self, argv: list[str], **_kwargs) -> dict:
            joined = " ".join(str(part) for part in argv)
            self.asked.append([str(part) for part in argv])
            if self.unreachable and "ssh" in joined:
                return {"argv": list(argv), "rc": 255, "output": "ssh: connect: No route to host"}
            if "product_version" in joined:
                return {"argv": list(argv), "rc": 0, "output": TestAddingABoxOverHttp.MODEL_ANSWER}
            return {"argv": list(argv), "rc": 0, "output": ""}

    def settled(self, hub, host: str, timeout: float = 5.0) -> dict:
        """Wait for the provisioning thread to finish, because the whole point of the thread is that it does not block."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            record = hub.store.box(host)
            if record.get("state") and record["state"] != "provisioning":
                return record
            time.sleep(0.05)
        raise AssertionError(f"the box never left provisioning: {hub.store.box(host)}")

    def test_a_box_added_by_form_ends_up_on_the_page_by_model_with_a_state(self):
        with Served() as hub:
            hub.hub.run_command = self.Fake()
            status, _html, url = hub.post("/boxes/add", {"host": HOST_B, "user": "system76", "password": "pw"})
            assert status == 200 and "/boxes" in url, url
            record = self.settled(hub, HOST_B)
            assert record["state"] == "ready", record
            _status, page = hub.get("/boxes")
            assert "oryp14" in page and "ready" in page, "listed by model, in a named state"
            assert "boxes configured" in page and "boxes that have reported" in page, \
                "a configured box that has never reported is counted as itself, not hidden"

    def test_a_box_that_could_not_be_reached_is_listed_with_that_state_and_its_log(self):
        """Criterion 2's "including on failure", over the route that produced the failure."""
        with Served() as hub:
            hub.hub.run_command = self.Fake(unreachable=True)
            hub.post("/boxes/add", {"host": HOST_B, "user": "system76", "password": "pw"})
            record = self.settled(hub, HOST_B)
            assert record["state"] == "unreachable", record
            _status, page = hub.get("/boxes")
            assert "unreachable" in page and HOST_B in page and "No route to host" in page

    def test_an_address_the_hub_will_not_dial_is_refused_before_anything_is_written(self):
        """The refusal is a page, not a row with a bad state in it."""
        with Served() as hub:
            hub.hub.run_command = self.Fake()
            status, html, _url = hub.post("/boxes/add", {"host": "10.17.90.120;reboot", "user": "system76",
                                                          "password": "pw"})
            assert status == 400, status
            assert "address" in html
            assert hub.store.all_boxes() == {}, "a refused address leaves no box behind"

    def test_a_box_the_hub_never_added_cannot_be_retried(self):
        with Served() as hub:
            status, html, _url = hub.post("/boxes/10.17.99.99/retry", {"password": "pw"})
            assert status == 404, status
            assert "Add it with the form" in html

    def test_the_state_a_box_reports_is_one_of_the_glossary_states(self):
        """Criterion 9 applied to the new column: the state cell may only spell the words the glossary defines."""
        with Served() as hub:
            hub.hub.run_command = self.Fake(unreachable=True)
            hub.post("/boxes/add", {"host": HOST_B, "user": "system76", "password": "pw"})
            self.settled(hub, HOST_B)
            for row in hub.store.boxes():
                assert row["state"] in words.BOX_STATES or row["state"] == "", row
            _status, glossary = hub.get("/glossary")
            assert "unreachable" in glossary and "provisioning" in glossary

    def test_the_boxes_page_is_a_page_and_not_a_route_that_404s_on_its_subpaths(self):
        """`/boxes/add` is a POST target; getting it is nobody's destination."""
        with Served() as hub:
            assert hub.get_status("/boxes") == 200
            assert hub.get_status("/boxes/add") == 404, "a GET on a POST target answers 404, not the page"


class TestManualSessionsOverHttp:
    """Criterion 4 through the address bar: the campaign asks, a session records, the comparison changes.

    These are the pins for the part of criterion 4 a render function cannot show - that the campaign page's control
    reaches the handler, that the handler's receipt comes back to the person who posted it, and that the export a
    reviewer pastes into a pull request carries the same check mark the table does.
    """

    HAND_KEY = "touchpad.click_behaviour"

    #: The build the campaign's baseline run measured, and the answer this fixture's box gives when the hub asks what
    #: it is running.  A session may only open on a box that is on the build its side measured
    #: (`tests/test_session_build_gate.py` pins the refusals); these pins are about the address bar - the form
    #: reaching its handler and the receipt coming back - so their box answers the question with the matching version.
    BASELINE_BUILD = "1.12.0~1798041764~26.04~93fdf5e"
    CANDIDATE_BUILD = "1.12.0~1798900000~26.04~aabbccd"

    @classmethod
    def policy(cls, installed: str) -> str:
        """One package's `apt-cache policy` block, in the shape `parse_apt_policy` reads from measured bytes."""
        return ("cosmic-settings:\n"
                f"  Installed: {installed}\n"
                f"    Candidate: {installed}\n"
                "    Version table:\n"
                f" *** {installed} 1001\n"
                "      1001 http://apt.pop-os.org/release resolute/main amd64 Packages\n"
                "       100 /var/lib/dpkg/status\n")

    class BoxAnswers:
        """`Hub.run_command` for this class: it answers the version question and nothing else.

        Registered rather than ssh'd because a pin that dialled a lab box would be a product test, and this project
        does not run those on the workstation.
        """

        def __init__(self, installed: str) -> None:
            self.installed = installed
            self.asked: list[str] = []

        def __call__(self, argv: list, **_kwargs) -> dict:
            joined = " ".join(str(part) for part in argv)
            self.asked.append(joined)
            if "apt-cache policy" in joined:
                return {"argv": list(argv), "rc": 0, "output": TestManualSessionsOverHttp.policy(self.installed)}
            return {"argv": list(argv), "rc": 0, "output": ""}

    @contextmanager
    def served(self, side: str = "baseline"):
        """The hub, with a box the hub knows how to dial and a box that answers the build question.

        The box has to be in the registry: a hub that does not know a user for an address cannot ask it anything, and
        the session gate then refuses as unattributable.  That refusal is real and pinned elsewhere; here it would
        make these pins pass about nothing.
        """
        build = {"baseline": self.BASELINE_BUILD, "candidate": self.CANDIDATE_BUILD}[side]
        with Served() as hub:
            hub.store.save_box({"host": HOST_A, "user": "tester", "state": words.BOX_READY})
            hub.hub.run_command = self.BoxAnswers(build)
            yield hub


    @staticmethod
    def receipt(html: str) -> str:
        """The banner the hub answered with, for an assertion message worth reading.

        Slicing on the word `banner` alone lands in the stylesheet's `.banner` rule, which tells you nothing about
        what the page said.
        """
        place = html.find('class="banner')
        return html[place:place + 400] if place >= 0 else html[:400]

    def open_session(self, hub, side: str) -> str:
        """Start a session through the campaign page's own form and return the session id.

        The hub asks the box what it is running before a session opens, so this moves the fixture box onto the build
        *that* side measured first.  A session opened on a box that is on another build is refused, and that refusal is
        `tests/test_session_build_gate.py`'s subject; left in here it would hide the route these pins are about.
        """
        hub.hub.run_command.installed = {"baseline": self.BASELINE_BUILD, "candidate": self.CANDIDATE_BUILD}[side]
        _status, _html, url = hub.post(f"/campaigns/{hub.campaign}/manual", {"side": side})
        assert "/sessions/manual-" in url, url
        return url.split("/sessions/")[1]

    def test_the_campaign_page_asks_for_the_lines_the_checklist_declares(self):
        with self.served() as hub:
            _status, html = hub.get(f"/campaigns/{hub.campaign}")
            assert "Manual checkboxes (2)" in html, "the two hand lines the checklist's decisions file declares"
            assert "Start a manual session for this side" in html
            assert self.HAND_KEY in html, "the line id a hand verdict joins by is on the page that asks for it"
            assert "libinput debug-events" in html, "and it says what gets captured for it"

    def test_a_side_with_no_run_is_told_on_the_page_rather_than_given_a_form(self):
        with self.served() as hub:
            fresh = campaigns.new_campaign(hub.store, repo="pop-os/cosmic-settings", branch="pr-9999", suite=SUITE)
            status, html, _url = hub.post(f"/campaigns/{fresh['id']}/manual", {"side": "candidate"})
            assert status == 400, "a refusal is an answer, and it belongs on the page that asked"
            assert "no run on that side yet" in html, html[:400]

    def test_starting_a_session_lands_on_that_session(self):
        with self.served() as hub:
            session_id = self.open_session(hub, "baseline")
            _status, html = hub.get(f"/sessions/{session_id}")
            assert "All click behavior settings work as expected." in html
            assert "Nothing recorded in an open session is a verdict on the campaign yet" in html, \
                "an open session must not read like an answer"
            assert f'verdict:{self.HAND_KEY}' in html, "the form posts the field names the handler reads"

    def test_recording_a_row_comes_back_with_the_receipt_for_that_row(self):
        with self.served() as hub:
            session_id = self.open_session(hub, "baseline")
            _status, html, _url = hub.post(f"/sessions/{session_id}/record",
                                     {f"verdict:{self.HAND_KEY}": "passed", f"note:{self.HAND_KEY}": "it followed"})
            assert "recorded 1 line(s)" in html and "passed" in html, html[html.find("banner"):][:400]

    def test_a_refused_word_is_named_on_the_page_that_asked(self):
        with self.served() as hub:
            session_id = self.open_session(hub, "baseline")
            _status, html, _url = hub.post(f"/sessions/{session_id}/record", {f"verdict:{self.HAND_KEY}": "looks fine"})
            assert "refused" in html and "looks fine" in html

    def test_sealing_both_sides_makes_the_line_proven_on_the_campaign_page(self):
        """The criterion, stated as the criterion states it: completed on both sides, and the table says proven."""
        with self.served() as hub:
            for side in ("baseline", "candidate"):
                session_id = self.open_session(hub, side)
                hub.post(f"/sessions/{session_id}/record", {f"verdict:{self.HAND_KEY}": "passed"})
                _status, html, _url = hub.post(f"/sessions/{session_id}/end", {})
            assert "Session sealed" in html
            _status, page = hub.get(f"/campaigns/{hub.campaign}")
            assert "recorded by hand on both sides" in page, \
                "the class is proven and the page says a person, not a test, settled it"

    def test_the_export_checks_the_same_line_the_table_marks(self):
        """Criterion 4's "exports as checked and proven", against the same campaign the page shows."""
        with self.served() as hub:
            for side in ("baseline", "candidate"):
                session_id = self.open_session(hub, side)
                hub.post(f"/sessions/{session_id}/record", {f"verdict:{self.HAND_KEY}": "passed"})
                hub.post(f"/sessions/{session_id}/end", {})
            _status, markdown = hub.get(f"/campaigns/{hub.campaign}/checklist.md")
            assert "[x] All click behavior settings work as expected." in markdown, markdown[:600]
            assert "a person recorded this line by hand" in markdown

    def test_a_hand_verdict_reaches_its_evidence_in_one_click(self):
        """Criterion 6 for the new kind of verdict: the table cell links the session that made it."""
        with self.served() as hub:
            session_id = self.open_session(hub, "baseline")
            hub.post(f"/sessions/{session_id}/record", {f"verdict:{self.HAND_KEY}": "passed"})
            hub.post(f"/sessions/{session_id}/end", {})
            _status, page = hub.get(f"/campaigns/{hub.campaign}")
            assert f'/sessions/{session_id}' in page, "the verdict links to the session it came from"

    def test_the_campaign_page_lists_its_sessions_with_their_state(self):
        with self.served() as hub:
            session_id = self.open_session(hub, "baseline")
            _status, html = hub.get(f"/campaigns/{hub.campaign}")
            assert session_id in html and words.SESSION_OPEN in html
            hub.post(f"/sessions/{session_id}/end", {})
            _status, html = hub.get(f"/campaigns/{hub.campaign}")
            assert words.SESSION_SEALED in html

    def test_capture_started_and_collected_over_http_lands_beside_the_run(self):
        """The capture flow, with the box answered by the same seam adding a box uses.

        The capture is already running by the time this route is used - the session's start started it - so what is
        being exercised here is the recovery half: starting one again, and filing one early.
        """
        asked: list[list[str]] = []

        answers = self.BoxAnswers(self.BASELINE_BUILD)

        def fake(argv, **_kwargs):
            """Capture output from the box, and a real answer to the build question.

            Answering both is the point: the capture lines are what this pin follows, and without the version answer
            the session would never open to start them.
            """
            joined = " ".join(str(part) for part in argv)
            if "apt-cache policy" in joined:
                return answers(argv)
            asked.append(list(argv))
            return {"argv": argv, "rc": 0, "output": "event9 - BUTTON_DOWN\nevent9 - BUTTON_UP\n"}

        with self.served() as hub:
            hub.hub.run_command = fake
            session_id = self.open_session(hub, "baseline")
            assert any("setsid nohup" in " ".join(argv) for argv in asked), \
                "opening the session dialled the box and started the capture the line declares"
            _status, html, _url = hub.post(f"/sessions/{session_id}/capture", {"id": self.HAND_KEY, "action": "start"})
            assert "is running on tester@" in html, self.receipt(html)
            _status, html, _url = hub.post(f"/sessions/{session_id}/capture", {"id": self.HAND_KEY, "action": "collect"})
            assert "capture for" in html and "kept: 2 line(s)" in html, self.receipt(html)
            stored = hub.store.run_dir(HOST_A, RUN_BASE) / "manual" / session_id
            assert (stored / "capture-touchpad.click_behaviour.log").is_file()
            _status, html = hub.get(f"/sessions/{session_id}")
            assert f"/bundle/{HOST_A}/{RUN_BASE}/manual/{session_id}/capture-touchpad.click_behaviour.log" in html, \
                "the capture is one click from the session that made it"
            assert "kept - 2 line(s)" in html, "the line that was collected says it was collected"
            assert "being captured now" in html, "the line that was not collected is still described as running"
            _status, html, _url = hub.post(f"/sessions/{session_id}/end", {})
            assert "Session sealed" in html, self.receipt(html)
            sealed = hub.store.find_session(session_id)
            assert all(entry["file"] for entry in sealed["captures"]), \
                f"ending the session stopped and filed both captures: {sealed['captures']}"

    def test_a_capture_the_box_refused_is_said_on_the_page_and_changes_nothing(self):
        """The common real case: a finished run drops its sudoers grant, so `sudo -n` says no.

        That is this project's tooling, and the hub says so out loud - on the page, in the session's log, and in the
        campaign's - without letting it touch what the person actually observed.
        """
        answers = self.BoxAnswers(self.BASELINE_BUILD)

        def fake(argv, **_kwargs):
            """A box that answers the version question and refuses every capture.

            The first half is not incidental: a session cannot open unless the hub can read the build, and a capture
            the box refuses is the fact this pin is about.
            """
            joined = " ".join(str(part) for part in argv)
            if "apt-cache policy" in joined:
                return answers(argv)
            return {"argv": argv, "rc": 1, "output": "sudo: a password is required\n"}

        with self.served() as hub:
            hub.hub.run_command = fake
            session_id = self.open_session(hub, "baseline")
            _status, html = hub.get(f"/sessions/{session_id}")
            assert "did not start on tester@" in html, self.receipt(html)
            assert "being captured now" not in html, "a capture the box refused is not described as running"
            _status, html, _url = hub.post(f"/sessions/{session_id}/capture", {"id": self.HAND_KEY, "action": "collect"})
            assert "produced nothing" in html, self.receipt(html)
            hub.post(f"/sessions/{session_id}/record", {f"verdict:{self.HAND_KEY}": "passed"})
            _status, html, _url = hub.post(f"/sessions/{session_id}/end", {})
            assert "Session sealed" in html and "1 of 2 line(s) recorded, 0 capture(s) kept" in html, \
                "the receipt counts the lines the session was opened for, and says the witness is missing"
            _status, page = hub.get(f"/campaigns/{hub.campaign}")
            assert "1 of 2 line(s) recorded, 0 capture(s) kept" in page, \
                "the campaign's own record of this session says the capture did not happen"

    def test_every_form_on_the_session_page_posts_to_a_real_url(self):
        """A form whose action the page never filled in, pinned where it was actually found.

        The bug was this slice's own: `session_page` built its "end this session" form out of a string that was never
        substituted, so the button posted to a literal `/sessions/{esc(str(session.get("id")))}/end` and the hub
        answered 404 - and the page still looked used, because everything above the form was real.  Checking the
        rendered actions rather than the source catches that class wherever it appears: an un-substituted brace or an
        id that belongs to somebody else both fail here, on the page a browser would have posted.
        """
        with self.served() as hub:
            session_id = self.open_session(hub, "baseline")
            _status, html = hub.get(f"/sessions/{session_id}")
            actions = [value for _quote, value in re.findall(r'action=("?)([^"\s>]+)\1', html)]
            assert actions, "the session page has forms; a page with none would pass this pin by accident"
            for action in actions:
                assert "{" not in action and session_id in action, f"a form posts to {action!r}"

    def test_an_unknown_session_address_says_so_rather_than_showing_an_empty_page(self):
        with self.served() as hub:
            assert hub.get_status("/sessions/manual-20310101T000000Z-nope") == 200
            _status, html = hub.get("/sessions/manual-20310101T000000Z-nope")
            assert "No manual session with that id" in html


class TestALegacyManualEntryOverHttp:
    """The old `/manual` entries under history: readable, and not a form.

    Section 8 says existing manual entries without build attribution stay readable in history, marked unattributed,
    and never count toward proven.  What the router adds to that is a shape: the entry is addressed from history,
    and the page that shows it has no way to record anything, because recording now happens in a session attached
    to a campaign side.
    """

    def test_the_entry_is_readable_under_history_and_offers_no_verdict_form(self):
        with Served() as hub:
            hub.store.create_manual({"id": "man-old", "box": "10.17.90.120", "operator": "jacob",
                                     "state": "open",
                                     "items": [{"item": "touchpad.two_finger_scroll", "verdict": "passed",
                                                "note": "as expected"}]})
            status, html = hub.get("/history/manual/man-old")
            assert status == 200
            assert "touchpad.two_finger_scroll" in html and "as expected" in html
            assert 'name="verdict:' not in html, "a readable entry is not an input surface"
            assert "never counts toward proven" in html
            status, html = hub.get("/history")
            assert "man-old" in html and "Manual entries recorded outside a campaign" in html


class TestComparingAnyTwoRuns:
    """Criterion 5: any two runs of one checklist, per checkbox, through the same machinery a campaign uses."""

    def test_two_runs_of_one_checklist_get_the_table_with_their_classes(self):
        with Served() as hub:
            status, html = hub.get(f"/compare?baseline={RUN_BASE}&candidate={RUN_OLDER}")
            assert status == 200
            assert RUN_BASE in html and RUN_OLDER in html, "the page says which two runs are on the table"
            assert "regression" in html, "the older run is where the regression shows"
            assert "This is not a campaign" in html, \
                "an ad hoc comparison must not read like a campaign's verdict (the apostrophe is escaped, so the " \
                "needle stops before it)"

    def test_the_ad_hoc_table_counts_what_the_campaign_table_counts(self):
        """The two surfaces run the same call, and the numbers are compared, not assumed.

        Criterion 7 already pins the campaign page against its export; this is criterion 5's version of the same
        rule: a second way to ask the question must not be a second way to answer it.  The counts line is lifted out
        of each page and compared as text, because "the same function is used" is not something a reader can see.
        """
        def counts_of(page: str) -> str:
            start = page.index('<span class=row>')
            end = page.index('claims this checklist makes have a comparison')
            return page[start:end]

        with Served() as hub:
            _status, campaign_page = hub.get(f"/campaigns/{hub.campaign}")
            _status, ad_hoc = hub.get(f"/compare?baseline={RUN_BASE}&candidate={RUN_NEWEST}")
            assert counts_of(campaign_page) == counts_of(ad_hoc), \
                "the campaign's own pair and an ad hoc pair of the same two runs state different numbers"

    def test_a_run_that_is_not_in_the_store_is_answered_in_words(self):
        with Served() as hub:
            _status, html = hub.get(f"/compare?baseline={RUN_BASE}&candidate=20310101T000000Z-nowhere")
            assert "That pair cannot be compared" in html and "20310101T000000Z-nowhere" in html
            assert "/history" in html, "and it says where the real run ids live"

    def test_naming_one_run_twice_is_refused_rather_than_compared_against_itself(self):
        with Served() as hub:
            _status, html = hub.get(f"/compare?baseline={RUN_BASE}&candidate={RUN_BASE}")
            assert "same one twice" in html

    def test_two_runs_of_different_checklists_are_not_compared(self):
        """The qualifier in criterion 5 is a rule, so it has a refusal and a reason."""
        with Served() as hub:
            host, run_id = HOST_B, "20310101T000000Z-power"
            hub.store.save_run(host, run_id, {"host": host, "run_id": run_id, "suite": "system76-power",
                                              "run_status": "finished", "started": "2031-01-01T00:00:00+0000",
                                              "checklist": {"digest": CURRENT_DIGEST}})
            bundle = hub.store.run_dir(host, run_id) / "bundle"
            bundle.mkdir(parents=True, exist_ok=True)
            (bundle / "manifest.json").write_text(json.dumps({"status": "finished", "tests": []}), encoding="utf-8")
            _status, html = hub.get(f"/compare?baseline={RUN_BASE}&candidate={run_id}")
            assert "different checklists" in html
            assert "system76-power" in html and SUITE in html, "the refusal names both, so the next try is informed"

    def test_two_runs_of_different_checklist_revisions_are_not_compared(self):
        """Decision 11.3, applied to an ad hoc question as much as to a campaign's baseline."""
        with Served() as hub:
            host, run_id = HOST_B, "20310101T000000Z-stale"
            hub.store.save_run(host, run_id, {"host": host, "run_id": run_id, "suite": SUITE,
                                              "run_status": "finished", "started": "2031-01-01T00:00:00+0000",
                                              "checklist": {"digest": "0" * 12}})
            bundle = hub.store.run_dir(host, run_id) / "bundle"
            bundle.mkdir(parents=True, exist_ok=True)
            (bundle / "manifest.json").write_text(json.dumps({"status": "finished", "tests": []}), encoding="utf-8")
            _status, html = hub.get(f"/compare?baseline={RUN_BASE}&candidate={run_id}")
            assert "different revisions" in html
            assert "000000000000" in html and CURRENT_DIGEST in html, "the two revisions are both quoted"

    def test_a_run_with_no_bundle_in_the_store_is_said_to_have_no_verdicts(self):
        with Served() as hub:
            host, run_id = HOST_B, "20310101T000000Z-nobundle"
            hub.store.save_run(host, run_id, {"host": host, "run_id": run_id, "suite": SUITE,
                                              "run_status": "finished", "started": "2031-01-01T00:00:00+0000",
                                              "checklist": {"digest": CURRENT_DIGEST}})
            _status, html = hub.get(f"/compare?baseline={RUN_BASE}&candidate={run_id}")
            assert "no bundle in this store" in html

    def test_the_history_page_reaches_this_page(self):
        """A page that lists runs is where the question gets asked, so the link belongs there."""
        with Served() as hub:
            _status, html = hub.get("/history")
            assert 'href="/compare"' in html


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
        with Served() as hub:
            for path in ("/campaigns", f"/campaigns/{hub.campaign}", "/glossary", "/checklists",
                         "/boxes", "/history", "/runs/20261229T100000Z-baseaaaa"):
                _status, html = hub.get(path)
                title = re.search(r"<title>(.*?)</title>", html, flags=re.DOTALL)
                assert title, f"{path} has no title"
                text = title.group(1).strip()
                assert text and not re.search(r"\d{1,3}(\.\d{1,3}){3}", text), f"{path} titles an address: {text!r}"
                assert not re.fullmatch(r"[\d:TZ+-]+", text), f"{path} titles a timestamp: {text!r}"

    def test_the_new_routes_answer_and_the_old_ones_303_to_where_their_content_went(self):
        """Section 8's migration rule in one pin: the new pages are here, and old bookmarks land on the rule.

        A retired page answers 303 to the page that now holds its content, not 404: someone with an old bookmark
        should arrive at the rule, not at a dead end.  The redirect is a 303 because every one of these was reached
        through a click or a bookmark on a GET, and the answer is a different page.
        """
        with Served() as hub:
            for path in ("/campaigns", f"/campaigns/{hub.campaign}", f"/campaigns/{hub.campaign}/checklist.md",
                         "/glossary", "/checklists", "/checklists/cosmic-settings", "/boxes", "/history",
                         "/runs/20261229T100000Z-baseaaaa",
                         f"/campaigns/{hub.campaign}/compare?run=20261230T080000Z-olderbbb",
                         f"/history?campaign={hub.campaign}",
                         "/settings"):
                status, _html = hub.get(path)
                assert status == 200, f"{path} answered {status}"
            retired = {"/coverage": "/checklists", "/export": "/campaigns", "/export/cosmic-settings": "/campaigns",
                       "/export/cosmic-settings.md": "/campaigns", "/items": "/history", "/item?name=x": "/history",
                       "/jobs": "/campaigns", "/running": "/campaigns", "/manual": "/history",
                       "/manual/man-old": "/history/manual/man-old", "/resources": "/settings",
                       "/start": "/campaigns#create-campaign"}
            for path, landed in retired.items():
                status, location = hub.redirect_to(path)
                assert status == 303, f"{path} answered {status}, not a redirect"
                assert location.startswith(landed), f"{path} went to {location!r}, expected {landed!r}"

    def test_a_job_bookmark_lands_on_the_page_that_holds_the_job(self):
        """A retired queue page still knows where its rows went: campaign page, or the box's page."""
        with Served() as hub:
            hub.store.create_job({"id": "job-retired-1", "host": "10.17.90.120",
                                  "suite": "cosmic-settings", "state": "done"})
            status, location = hub.redirect_to("/jobs/job-retired-1")
            assert status == 303 and location == "/box/10.17.90.120", (status, location)
            status, location = hub.redirect_to("/jobs/job-never-heard-of")
            assert status == 303 and location == "/campaigns", (status, location)

    def test_the_new_campaign_button_lands_on_the_form_that_creates_one(self):
        """The button that was a 404.

        Measured on this hub while retiring the old pages: the campaigns home's "New campaign" button pointed at
        `/campaigns/new`, which fell through to the campaign-page route and rendered **campaign not found** - a
        control whose destination was a lie, which is exactly what criterion 8 forbids.  It now lands on the form.
        """
        with Served() as hub:
            status, location = hub.redirect_to("/campaigns/new")
            assert status == 303 and location == "/campaigns#create-campaign", (status, location)
            _status, html = hub.get("/campaigns")
            assert 'id=create-campaign' in html, "the create form is on the campaigns home, where the button lands"
            assert 'href="/campaigns#create-campaign"' in html, "and the button points at it, not at a phantom page"

    def test_an_old_manual_write_is_gone_and_says_where_recording_happened(self):
        """A retired action answers 410 with the reason, not a silent 404.

        `/manual/register` and `/manual/<id>/record` used to write unattributed observations.  Section 8 keeps the
        entries that exist as history and moves the writing into campaign sessions; someone holding a stale bookmark
        deserves to be told that, rather than being shown "no such action".
        """
        with Served() as hub:
            status, html, _url = hub.post("/manual/register", {"box": "10.17.90.120", "operator": "jacob",
                                                               "items": "touchpad.two_finger_scroll"})
            assert status == 410, status
            assert "manual session" in html and "/history" in html
            assert hub.store.manuals() == [], "the retired action wrote nothing"

    def test_a_viewing_puts_the_older_run_back_on_the_table_and_says_it_is_a_viewing(self):
        """Criterion 10 over HTTP: the run that found the regression, beside the baseline, without editing the campaign.

        The campaign's own answer is against its newest run.  A page that swapped the candidate silently would make
        "the campaign is clean" and "this run found a regression" the same sentence, so the viewing names itself.
        """
        with Served() as hub:
            _status, default = hub.get(f"/campaigns/{hub.campaign}")
            assert "This is a viewing" not in default, "the campaign's own page is not a viewing"
            status, html = hub.get(f"/campaigns/{hub.campaign}/compare?run=20261230T080000Z-olderbbb")
            assert status == 200
            assert "This is a viewing" in html, "the page says which comparison this is"
            assert "20261230T080000Z-olderbbb" in html
            assert "REGRESSION" in html or "regression" in html, "the older run is where the regression shows"

    def test_a_run_that_is_not_part_of_the_campaign_is_refused_on_the_page(self):
        """A viewing is only honest if a run from somewhere else is turned down instead of silently used."""
        with Served() as hub:
            status, html = hub.get(f"/campaigns/{hub.campaign}/compare?run=20261229T100000Z-baseaaaa")
            assert "cannot go on the candidate side" in html, \
                "the baseline is already on the table; using it as the other side would compare a run with itself"
            assert "already on the table" in html, html[:300]
            status, html = hub.get(f"/campaigns/{hub.campaign}/compare?run=20310101T000000Z-nothing")
            assert "cannot go on the candidate side" in html and "20261230T080000Z-olderbbb" in html, \
                "the refusal names the runs this campaign does have, so the next try is not another guess"

    def test_the_history_page_can_be_asked_for_one_campaigns_runs(self):
        """The campaign says which runs it asked for, and history answers in the same words."""
        with Served() as hub:
            status, html = hub.get(f"/history?campaign={hub.campaign}")
            assert status == 200
            assert "Filtered to one campaign" in html
            assert "2 of 3 runs in this store were asked for by that campaign" in html, \
                "the baseline run was never a candidate, so only the two campaign runs match"
            assert "20261230T080000Z-olderbbb" in html and "20261230T211807Z-candcccc" in html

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
            status, html = hub.get("/runs/20261229T100000Z-baseaaaa")
            assert status == 200 and "20261229T100000Z-baseaaaa" in html
            status, html = hub.get("/runs/20310101T000000Z-nothing")
            assert "No run with that id" in html, "a missing run says so, and says where to look instead"

    def test_a_campaign_can_make_one_of_its_runs_the_baseline(self):
        """The choice is posted to the campaign, recorded as a choice, and visible on the campaign page after."""
        with Served() as hub:
            status, _html, url = hub.post(f"/campaigns/{hub.campaign}/baseline",
                                          {"host": HOST_A, "run_id": "20261230T080000Z-olderbbb"})
            assert status == 200 and "/campaigns/" in url, url
            record = hub.store.campaign(hub.campaign)
            assert record["baseline"]["run_id"] == "20261230T080000Z-olderbbb", record["baseline"]
            assert record["baseline"]["source"] == "picked"
            assert any("picked" in str(event["text"]) for event in record["events"])

    def test_a_baseline_from_another_checklist_revision_is_refused_on_the_campaign_page(self):
        """The hub's own revision is what a baseline has to have answered; a different one is refused in words.

        This is decision 11.3 made real: the baseline is the current release version, and a run taken before the
        checklist changed would put two different documents side by side and call the difference a regression.
        """
        with Served() as hub:
            from hub import campaigns as campaign_records  # noqa: F401 - kept for the reader: the refusal is the
            # record layer's rule, not the handler's, and the handler only carries the reason back to the page.
            host, run_id = HOST_A, "20310101T000000Z-stale"
            hub.store.save_run(host, run_id, {
                "host": host, "run_id": run_id, "suite": SUITE, "run_status": "finished",
                "started": "2031-01-01T00:00:00+0000",
                "build": {"side": "baseline", "verdict": "matched",
                          "found": {SUITE: {"installed": "1.0.0~1~26.04~deadbee"}}},
                "checklist": {"digest": "0" * 12, "suites": {SUITE: {"items": 40}}}})
            bundle = hub.store.run_dir(host, run_id) / "bundle"
            bundle.mkdir(parents=True, exist_ok=True)
            (bundle / "manifest.json").write_text(json.dumps({"status": "finished", "tests": []}),
                                                  encoding="utf-8")
            status, html, _url = hub.post(f"/campaigns/{hub.campaign}/baseline",
                                          {"host": host, "run_id": run_id})
            assert status == 400, status
            assert "cannot be this campaign" in html
            assert "000000000000" in html, "the two revisions are both named, so the reason is checkable"
            assert hub.store.campaign(hub.campaign)["baseline"]["run_id"] != run_id, "a refusal changes nothing"


class TestPostingACampaign:
    def test_naming_a_pull_request_creates_a_page_that_exists(self):
        """The create flow ends at the campaign, because the next question is about that campaign."""
        with Served() as hub:
            status, _html, url = hub.post("/campaigns/new", {"repo": "pop-os/cosmic-settings",
                                                             "branch": "pr-2400"})
            assert status == 200, status
            assert "/campaigns/pop-os_cosmic-settings-pr-2400" in url, url
            assert hub.store.campaign("pop-os_cosmic-settings-pr-2400").get("id")

    def test_the_campaign_page_states_the_limit_of_what_it_can_call_in_flight(self):
        """The live block says what it cannot see, next to the block that says what it can.

        The sentence came off the retired live page, but the assumption it corrects survived the page: an empty Activity
        block reads as "nothing is happening in this lab".  What the hub can actually speak to is work it asked for.
        """
        with Served() as hub:
            _status, page = hub.get(f"/campaigns/{hub.campaign}")
            assert "No run has been started from this campaign, so there is nothing in flight." in page
            assert "Only work this hub was asked for appears here" in page \
                and "not that nothing is running" in page, \
                "the empty list is qualified where it is printed"

    def test_the_new_campaign_form_asks_which_run_is_the_baseline(self):
        """Criterion 3: the baseline question is on the form that starts the campaign, not on a later page."""
        with Served() as hub:
            _status, html = hub.get("/campaigns")
            assert 'name=baseline_run' in html, "the form has to carry the baseline choice, or creating a campaign " \
                                                "on a hub that already has runs means re-running the suite first"
            assert "request a fresh baseline run on the current release version" in html
            assert "20261229T100000Z-baseaaaa" in html, "runs the store already has are offered as the baseline"

    def test_a_new_campaign_can_start_with_a_baseline_that_was_already_measured(self):
        """A run picked at creation is the campaign's baseline, recorded as a choice, and shown as such."""
        with Served() as hub:
            status, _html, url = hub.post("/campaigns/new", {"repo": "pop-os/cosmic-settings", "branch": "pr-2401",
                                                             "baseline_run": "20261229T100000Z-baseaaaa"})
            assert status == 200, status
            record = hub.store.campaign("pop-os_cosmic-settings-pr-2401")
            assert record["baseline"]["run_id"] == "20261229T100000Z-baseaaaa", record["baseline"]
            assert record["baseline"]["source"] == "picked", "the comparison says a person chose this side"
            assert "/campaigns/pop-os_cosmic-settings-pr-2401" in url
            page = hub.get("/campaigns/pop-os_cosmic-settings-pr-2401")[1]
            assert "this is the baseline" in page

    def test_a_new_campaign_can_start_by_asking_for_a_fresh_baseline(self):
        """The other half of criterion 3: no run offered means the campaign waits on a new one, and says so."""
        with Served() as hub:
            status, _html, _url = hub.post("/campaigns/new", {"repo": "pop-os/cosmic-settings", "branch": "pr-2402",
                                                              "baseline_run": ""})
            assert status == 200, status
            record = hub.store.campaign("pop-os_cosmic-settings-pr-2402")
            assert record["baseline"] == {"source": "requested"}, record["baseline"]
            page = hub.get("/campaigns/pop-os_cosmic-settings-pr-2402")[1]
            assert "a fresh baseline run was requested and has not been measured yet" in page

    def test_a_campaign_starts_anyway_when_the_baseline_offered_is_refused(self):
        """The pull request is real even when the run offered cannot be its side.

        Refusing to create the campaign here would destroy the thing the person came to record; what the hub owes
        them is the campaign plus the reason the baseline was not taken, on the page they are looking at.
        """
        with Served() as hub:
            host, run_id = HOST_A, "20310101T000000Z-powersuite"
            hub.store.save_run(host, run_id, {"host": host, "run_id": run_id, "suite": "system76-power",
                                              "run_status": "finished"})
            bundle = hub.store.run_dir(host, run_id) / "bundle"
            bundle.mkdir(parents=True, exist_ok=True)
            (bundle / "manifest.json").write_text(json.dumps({"status": "finished", "tests": []}), encoding="utf-8")
            status, html, _url = hub.post("/campaigns/new", {"repo": "pop-os/cosmic-settings", "branch": "pr-2403",
                                                             "baseline_run": run_id})
            assert status == 400, status
            assert "The campaign is started, but that run cannot be its baseline" in html
            assert "system76-power" in html, "the refusal says which suite that run tested"
            record = hub.store.campaign("pop-os_cosmic-settings-pr-2403")
            assert record.get("id") and not record.get("baseline"), "the campaign exists, the baseline does not"

    def test_a_baseline_named_that_is_not_in_the_store_says_so_on_the_campaign(self):
        """A run id typed into the form is checked against the store before anything is claimed about it."""
        with Served() as hub:
            status, html, _url = hub.post("/campaigns/new", {"repo": "pop-os/cosmic-settings", "branch": "pr-2404",
                                                             "baseline_run": "20310101T000000Z-nowhere"})
            assert status == 400, status
            assert "is not a run in this store" in html
            assert hub.store.campaign("pop-os_cosmic-settings-pr-2404").get("id")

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

    def test_the_box_switch_tick_is_the_only_way_the_hub_moves_a_box_for_a_run(self):
        """The worker refuses a box that is not on the declared build, so the tick has to be on the form.

        Measured while retiring `/start`: the campaign's run form forced `switch_build` off, which left the worker's
        sanctioned install path reachable from no page - every mismatched box would fail with "move it yourself" and
        the one control that lets the hub do the moving and record it existed nowhere.  Pinned from both sides: the
        form offers the tick, the POST carries it into the job record, and a run asked for without it still cannot
        move the box.
        """
        with Served() as hub:
            _status, page = hub.get(f"/campaigns/{hub.campaign}")
            assert 'name=switch_build' in page, "the campaign page offers the tick that authorises the install"
            assert "move this box onto the build this campaign declares" in page, \
                "the tick is labelled in words a person can decide on, not a bare checkbox"
            hub.post(f"/campaigns/{hub.campaign}/start",
                     {"host": HOST_A, "user": "system76", "side": "candidate", "switch_build": "1"})
            # The hub queues one job at a time, so the second request has to wait for the first to leave the queue -
            # closing it out here is what the pin is about (the tick on the record), not about the busy rule.
            for queued in hub.store.jobs_for(hub.campaign):
                hub.store.update_job(str(queued["id"]), state="done")
            hub.post(f"/campaigns/{hub.campaign}/start",
                     {"host": HOST_A, "user": "system76", "side": "baseline"})
            jobs = hub.store.jobs_for(hub.campaign)
            assert len(jobs) == 2, jobs
            ticked = [job for job in jobs if job.get("switch_build")]
            assert len(ticked) == 1 and ticked[0]["build"] == "candidate", \
                "the tick arrives as the hub's authority to install, on the job that was asked with it"
            assert all(not job.get("switch_build") for job in jobs if job["build"] == "baseline"), \
                "and its absence on the other request is a refusal to move the box, not a default"
            assert all(job["pair"] == "" for job in jobs), \
                "a campaign asks for one side per run; the other side is asked for on purpose"

    def test_the_front_door_links_each_campaign_to_its_own_page(self):
        """The main click target on the front door, pinned because it was broken and no pin could see it.

        Measured while retiring the old pages: the campaign's answer carried no `id`, so the row's href rendered with
        theme's em dash for a missing value and the front door's only way into a campaign led to nothing.  Pinned by
        name rather than by shape: the exact href of the campaign this hub holds.
        """
        with Served() as hub:
            _status, page = hub.get("/campaigns")
            assert f'href="/campaigns/{hub.campaign}"' in page, "the row opens the campaign it names"
            links = set(re.findall(r'href="(/campaigns/[^"]*)"', page))
            placeholder = [href for href in links if "—" in href or "&lt;" in href or "<" in href]
            assert not placeholder, \
                f"no campaign link may be a placeholder: an em dash is what a missing id looks like on this site ({placeholder})"

    def test_the_run_form_suggests_the_boxes_the_hub_knows(self):
        """The one control that asks for a run answers "which machines?" without sending the reader elsewhere.

        Measured while retiring the switch page: the form took a free-text address and listed nothing, so choosing a
        box meant opening /boxes first and typing it back.  One field with the known boxes attached as suggestions -
        and an unconfigured address still typeable, because a machine the hub has collected from may not be added yet.
        """
        with Served() as hub:
            hub.store.save_box({"host": HOST_A, "model": "oryp14", "state": "ready", "user": "system76"})
            _status, page = hub.get(f"/campaigns/{hub.campaign}")
            assert f'<option value="{HOST_A}">oryp14 · ready</option>' in page, \
                "the box is offered as the machine it is, by model and state, not as a bare address"
            assert page.count("list=campaign-boxes") == 1, \
                "one box field on the run form; the baseline picker's hidden host fields belong to their own forms"
            assert "<datalist id=campaign-boxes>" in page
            assert "already running a suite answers busy" in page, \
                "and the consequence of choosing a busy box is said where the choice is made"

    def test_the_campaign_page_names_what_has_to_restart_before_its_run_means_anything(self):
        """The restart prose survived the switch page by moving onto the campaign page, not by being dropped.

        Criterion 6's shape: the disclosure sits where the run is asked for.  Pinned that the class is printed as a
        machine fact rather than a badge, because the pages' badges are the glossary's closed vocabulary and a
        package's restart class is not a claim about how a run went.
        """
        with Served() as hub:
            _status, page = hub.get(f"/campaigns/{hub.campaign}")
            assert "What has to restart" in page
            assert "<code>launch</code>" in page, "cosmic-settings' class, as the box measured it"
            assert "ships no systemd unit" in page, "and the reason, quoted from the file that measured it"
            assert "mtime is never taken as proof" in page, "the sentence that stops an mtime reading as evidence"

    def test_a_retired_write_action_says_where_the_action_went(self):
        """Every retired action answers 410 with its replacement, and none of them writes.

        A 404 would read as a typo in the bookmark; the honest answer is that the hub moved the action, and the
        person holding the old bookmark needs to be told where it went.
        """
        with Served() as hub:
            status, html, _url = hub.post("/submit", {"host": HOST_A, "user": "system76",
                                                      "suite": SUITE, "tests": "touchpad"})
            assert status == 410, status
            assert "campaign" in html, "the page says a run is asked for from a campaign now"
            assert hub.store.jobs() == [], "the retired endpoint queued nothing"
            for page in (hub.get("/campaigns")[1], hub.get("/history")[1], hub.get(f"/box/{HOST_A}")[1]):
                assert "action=/submit" not in page and 'action="/submit"' not in page, \
                    "and no page still points at it"

    def test_the_glossary_defines_every_word_the_site_uses_and_the_pages_point_at_it(self):
        """Criterion 5: one vocabulary, defined in one place, and a page that links to it instead of re-explaining.

        Checked the honest way.  The glossary has to spell every term the vocabulary module knows; a campaign page may
        use only words from that set; and a page that uses them links to where they mean something.  The second half is
        what catches the actual failure mode - a page inventing a sixteenth spelling of absence, which by construction
        is not in the glossary.
        """
        from hub import vocabulary as words

        with Served() as hub:
            _status, glossary = hub.get("/glossary")
            for term in (words.PASSED, words.FAILED, words.UNKNOWN, words.NOT_RUN,
                         words.NO_TEST_YET, words.MANUAL_PENDING, words.NEEDS_STAND_IN, words.DESELECTED,
                         words.PROVEN, words.REGRESSION, words.FIXED, words.FAILING_BOTH,
                         words.CANDIDATE_ONLY, words.BASELINE_ONLY, words.NO_VERDICT,
                         words.SESSION_OPEN, words.SESSION_SEALED):
                assert term in glossary, f"the glossary does not define {term!r}"
            _status, page = hub.get(f"/campaigns/{hub.campaign}")
            # A manual session has its own two words (section 6's vocabulary, extended deliberately for criterion 4),
            # and they are the only new spellings the campaign page is allowed to print.
            known = set(words.VERDICTS) | set(words.ABSENCE_REASONS) | set(words.COMPARISON_ORDER) \
                | set(words.CAMPAIGN_STATES) | set(words.SESSION_STATES)
            used = set(re.findall(r'<span class="badge b-[a-z-]+">([^<]+)</span>', page))
            unknown = {word for word in used if word not in known}
            assert not unknown, f"the campaign page uses words the glossary has never heard of: {unknown}"
            assert 'href="/glossary"' in page, "a page that shows a status word links to where it is defined"

    def test_a_session_page_prints_no_status_word_the_glossary_has_never_heard_of(self):
        """Criterion 9 again, on the page this slice added rather than the ones it inherited.

        The closure check has to follow the site, not the file list: a new page is where a new spelling appears.
        """
        from hub import vocabulary as words

        # A session is opened over http here, so the hub has to be able to read the box's build first - the same
        # served box the manual-session pins use, reached through that class rather than copied.
        with TestManualSessionsOverHttp().served("baseline") as hub:
            _status, _html, url = hub.post(f"/campaigns/{hub.campaign}/manual", {"side": "baseline"})
            session_id = url.split("/sessions/")[1]
            hub.post(f"/sessions/{session_id}/record", {"verdict:touchpad.click_behaviour": "passed"})
            known = set(words.VERDICTS) | set(words.ABSENCE_REASONS) | set(words.COMPARISON_ORDER) \
                | set(words.CAMPAIGN_STATES) | set(words.SESSION_STATES)
            for page in (hub.get(f"/sessions/{session_id}")[1],
                         hub.post(f"/sessions/{session_id}/end", {})[1]):
                used = set(re.findall(r'<span class="badge b-[a-z-]+">([^<]+)</span>', page))
                unknown = {word for word in used if word not in known}
                assert not unknown, f"a session page uses words the glossary has never heard of: {unknown}"
