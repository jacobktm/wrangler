"""What a failed session wait says, and what it must not do next.

Measured on the 24.04 lab box, 2027-01-01, during the first campaign run with the box-switch ticked
(`job-20270101T214843Z-cosmic-settings-candidate-1.12.0-1a796a7`).  `cosmic-settings-daemon` is a **session**-class
package, so the hub rebooted the box rather than restarting a desktop over ssh, and then could not witness the
installed build running.  The reason was on the box the whole time, in its own session list:

    1  987 cosmic-greeter seat0 tty1 active no -
    10 1000 system76       -     -   active no -

The greeter was holding the display and `system76` was logged in only over ssh.  The hub's note said "this box gave
no start time for the running instance" - true, and it told the person nothing they could act on.  These pins keep the
distinction the box can answer (greeter vs. desktop-still-starting vs. nobody-logged-in) and keep the ladder from
going on to the witness, which in that state reports a symptom of the same fact.
"""
from __future__ import annotations

from hub import worker
from hub.store import Store

#: Copied from the box's own answer, above, column for column.
GREETER_ON_THE_SEAT = """1  987 cosmic-greeter seat0 tty1 active no -
10 1000 system76       -     -   active no -"""

#: The shape the box gives when the test user really is on the display (`tty2`, a graphical login).
USER_IS_SEATED = """2 1000 system76 seat0 tty2 active no -"""

#: Up, idle, at a login prompt that has not been answered at all.
NO_SESSIONS = ""


def test_a_greeter_on_the_display_is_named_as_the_problem():
    note = worker.session_failure_note(GREETER_ON_THE_SEAT, "system76")
    assert "cosmic-greeter" in note, note
    assert "system76" in note and "no session on any seat" in note, note
    assert "greeter" in note, note
    assert "autologin" in note or "Log in" in note, \
        "the sentence has to carry the fix, not only the symptom: " + note
    assert "wait is too short" not in note, \
        f"a box nobody has logged into is not a timing problem: {note}"


def test_a_seated_user_points_at_the_wait_rather_than_at_the_login():
    note = worker.session_failure_note(USER_IS_SEATED, "system76")
    assert "seat0" in note, note
    assert "do not re-run the install" in note, note
    assert "greeter" not in note, f"the box said the user is on the display: {note}"


def test_an_ssh_login_is_not_a_graphical_session():
    note = worker.session_failure_note("10 1000 system76 - - active no -", "system76")
    assert "over ssh" in note and "no session" in note, note


def test_an_empty_answer_says_the_box_is_idle_rather_than_guessing():
    note = worker.session_failure_note(NO_SESSIONS, "system76")
    assert "nothing in it" in note and "no login" in note, note


def test_the_ladder_stops_and_asks_who_is_logged_in(tmp_path):
    """The branch is executed, not imagined.

    `reboot_box`, `wait_for_ssh`, `wait_for_session` and `remote_value` are replaced so the ladder runs to the point
    where the session wait fails - no ssh, no box - and `run_command` is the witness call, which must never happen
    once there is no desktop to witness.  Patching is by hand rather than with `monkeypatch`, because this
    repository's offline runner calls test functions directly and would skip a fixture.
    """
    called: list[str] = []

    def fake_reboot(_host, _user, **_kwargs):
        return {"ok": True, "note": "rebooted"}

    def fake_ssh_back(_host, _user, **_kwargs):
        return {"ok": True, "note": "ssh answered", "attempts": 1}

    def fake_session(_host, _user, **_kwargs):
        return {"ok": False, "rc": 1, "tail": "WAIT-TIMEOUT: no COSMIC session for system76"}

    def fake_remote_value(command, _target, **_kwargs):
        called.append(command)
        return {"rc": 0, "value": GREETER_ON_THE_SEAT, "error": ""}

    def no_witness(*_args, **_kwargs):
        raise AssertionError("the witness ran although there was no desktop session to witness")

    original = (worker.reboot_box, worker.wait_for_ssh, worker.wait_for_session, worker.remote_value,
                worker.run_command)
    worker.reboot_box, worker.wait_for_ssh = fake_reboot, fake_ssh_back
    worker.wait_for_session, worker.remote_value, worker.run_command = fake_session, fake_remote_value, no_witness
    try:
        record = worker.restart_after_install(Store(str(tmp_path / "store")), {"id": "job-a"},
                                              host="10.17.90.120", user="system76",
                                              packages=("cosmic-settings", "cosmic-settings-daemon"),
                                              installed_epoch=1798480931,
                                              wanted_version="1.12.0~1798480931~24.04~1a796a7")
    finally:
        (worker.reboot_box, worker.wait_for_ssh, worker.wait_for_session, worker.remote_value,
         worker.run_command) = original

    assert record["plan"]["restart"] == "session", \
        f"the plan the pins depend on changed: {record['plan']['restart']}"
    assert record["ok"] is False
    assert called == ["loginctl list-sessions --no-legend"], called
    steps = [step.get("step") for step in record["steps"]]
    assert "who is logged in" in steps, steps
    assert "cosmic-greeter" in record["note"], record["note"]
    assert any(step.get("step") == "who is logged in" and GREETER_ON_THE_SEAT in step.get("value", "")
               for step in record["steps"]), "the box's answer belongs in the record, not only in the sentence"
