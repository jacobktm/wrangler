"""Manual sessions: a person checking the boxes no test can check, on one side of one campaign.

Issue #1, section 5.4, is the flow this module owns.  The site used to keep manual checks in their own silo - `/manual`
entries, their own list page, their own vocabulary - and the cost was visible in the comparison table: a checkbox a
person had checked by hand still came out `no verdict` with the absence `manual pending`, because the table only ever
read bundle manifests.  Acceptance criterion 4 asks for the other outcome: a checkbox completed in a session on both
sides exports as **checked and proven**.  For that to be true rather than decorative, a hand verdict has to arrive as a
verdict on a side, and be classed by the same `hub.vocabulary.compare` rule as a machine's.

Four rules make that honest:

* **A session belongs to a side, and a side is a run.**  It is stored under that run (`Store.session_dir`), so the
  package version, the box and the checklist revision a verdict describes are the run's own record - the same
  attribution an automated verdict gets, and not a field someone typed.  A session outside a campaign is not
  supported (section 5.4.4), so attribution is never missing.
* **A verdict needs a join key the checklist declares.**  A manual checkbox reaches its line through `manual_ids` in
  the checklist's decisions file - the same convention `hub.checklist.coverage` uses for the item index.  A line with
  no declared key is listed on the session page with the reason it cannot be recorded, instead of being given a form
  whose answer would land nowhere.
* **A session counts when it is ended.**  While it is open its records are notes; ending it seals them into the
  campaign (section 5.4.3).  That is one transition and two state words, and it keeps a half-finished session from
  moving a campaign's answer.
* **Capture is declared, and its failure is its own fact.**  Each recordable line declares what is worth capturing
  while a person checks it (libinput for the touchpad lines - the decisions file says those live in libinput's
  per-device pipeline, which the hub's driver cannot reach).  Capture is started on the box and collected beside the
  session.  When it fails, the session records the failure and the page says so; the verdict still stands, because a
  tool that did not run is this project's problem, not a result about the product.
"""
from __future__ import annotations

import secrets
import time
from typing import Any, Callable

from hub import vocabulary as words
from hub.store import Store

#: What a person may record by hand.  `not run` is deliberately absent: a person who checked nothing has left the
#: line unrecorded, and filing a verdict for it would be the hub inventing an observation.
HUMAN_VERDICTS = (words.PASSED, words.FAILED)

#: Capture, declared by the shape of the join key rather than by a table of one-off cases.  A prefix rule is used
#: because the keys come from the decisions file and a new touchpad line inherits the declaration; if a line ever
#: needs a different witness, that is a decision to write down there, not a special case here.
CAPTURE = (
    ("touchpad.", "libinput debug-events",
     "the decisions file says click and scroll behaviour lives in libinput's per-device touch pipeline, and the "
     "hub's driver cannot reach that pipeline - so the witness a person's judgement is checked against is what "
     "libinput itself saw while they were doing it"),
)

#: The ceiling on one capture.  A capture that outlives the hub - because the process that would stop it died -
#: would fill a box's /tmp, so it ends by itself.  The page says the cap exists.
CAPTURE_SECONDS = 1800


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _session_id() -> str:
    return f"manual-{time.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(3)}"


def lines(manifest: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The checkboxes on this checklist, split into the ones a session can record and the ones it cannot.

    `recordable` carries the join key the checklist declares (`manual_ids`) plus the line's own wording, so the form
    shows upstream's sentence rather than an id.  `keyless` is a `manual`-mode line with no declared key: the fix is
    a decision in the decisions file, and the page names that instead of hiding the line.
    """
    recordable: list[dict[str, Any]] = []
    keyless: list[dict[str, Any]] = []
    for item in manifest.get("items") or []:
        keys = [str(name) for name in item.get("manual_ids") or []]
        if keys:
            recordable.extend({"id": name, "n": item.get("n"), "slug": item.get("slug") or "",
                               "checkbox": str(item.get("checkbox") or ""), "mode": str(item.get("mode") or ""),
                               "needs": str(item.get("needs") or "")} for name in keys)
        elif str(item.get("mode") or "") == "manual":
            keyless.append({"id": "", "n": item.get("n"), "slug": item.get("slug") or "",
                            "checkbox": str(item.get("checkbox") or ""), "mode": "manual",
                            "needs": str(item.get("needs") or "")})
    return recordable, keyless


def capture_for(key: str) -> dict[str, str]:
    """What is worth capturing while a person checks this line, and why - or the reason nothing is.

    Absence is stated, not skipped: a line with no declared capture is a line whose evidence is the person's note,
    and the session page says so beside the form rather than offering a silent "no logs" and letting the reviewer
    wonder whether capture failed or was never asked for.
    """
    for prefix, command, why in CAPTURE:
        if str(key).startswith(prefix):
            return {"command": command, "why": why}
    return {"command": "", "why": "this line declares no capture; the evidence is the note recorded with the verdict"}


def capture_paths(session_id: str, key: str) -> dict[str, str]:
    """Where a capture lives on the box and in the store, for one line of one session.

    Both names are built here, from the session id and the join key - never from anything a person typed - so no
    submitted field can point the hub's file writes outside this session's directory.
    """
    safe = str(key).replace("/", "_")
    return {"box": f"/tmp/gui-testing-{session_id}-{safe}.log", "store": f"capture-{safe}.log"}


def capture_commands(session_id: str, key: str, command: str) -> dict[str, Any]:
    """The two commands: start the capture on the box, then stop it and bring the log back.

    `setsid nohup` is the same detachment `scripts/lab-run.sh` uses for a process that has to outlive the ssh call
    that started it: the hub's connection closes as soon as the command returns, and a capture tied to that session
    would die while the person is still holding the box's touchpad.  The pid goes in a file beside the log so the
    stop command stops *this* capture and not someone else's.

    `sudo -n` is deliberate: the box's sudoers grant belongs to a run, and a manual session happens outside one, so a
    capture that would need a password asks for none and fails in a way the page can name.  That is a tooling gap,
    and it is recorded as one.
    """
    paths = capture_paths(session_id, key)
    box, pid = paths["box"], paths["box"] + ".pid"
    return {"path": box, "store": paths["store"],
            "start": f"sudo -n sh -c 'setsid nohup timeout {CAPTURE_SECONDS} {command} >{box} 2>&1 </dev/null "
                     f"& echo $! > {pid}'",
            "stop": f"sudo -n sh -c 'kill $(cat {pid} 2>/dev/null) 2>/dev/null; cat {box}'"}


def recordable(store: Store, campaign_ident: str, side: str) -> dict[str, Any]:
    """Can a session be started for this side at all, and if not, what has to happen first.

    Every refusal names the next action, because the person standing at the box is the one reading this.  The
    refusals are the ones `add_candidate` and `choose_baseline` already make, for the same reason: a verdict recorded
    against a run the hub cannot read joins nothing, and filing it would be a verdict with no build under it.  The
    bundle is asked of the store rather than taken from the campaign's cached note about the run, because a bundle can
    go missing after the run joined - and a session started against that run would record answers into a comparison
    that has stopped being able to show them.
    """
    from hub import campaigns as records

    pair = records.sides(store, campaign_ident)
    chosen = pair.get(side)
    if not pair.get("campaign"):
        return {"ok": False, "reason": "no campaign with that name", "next": "start from /campaigns"}
    if side not in ("baseline", "candidate"):
        return {"ok": False, "reason": f"`{side}` is not a side - a campaign has a baseline and a candidate",
                "next": "choose one of those two"}
    if not chosen:
        return {"ok": False, "reason": "this campaign has no run on that side yet",
                "next": "start the run from this campaign, then come back"}
    if chosen.get("source") == "requested":
        return {"ok": False, "reason": "that side was asked for and has not been measured",
                "next": "the run has to arrive before a hand verdict can be about it"}
    if not chosen.get("has_bundle") or not store.read_manifest(str(chosen["host"]), str(chosen["run_id"])):
        return {"ok": False, "reason": f"{chosen.get('run_id')} has no bundle in this hub, so its verdicts are not here",
                "next": "collect that run, or start a new one from this campaign"}
    open_already = open_session(store, campaign_ident, side)
    if open_already:
        return {"ok": False, "reason": f"a session is already in progress on that side: {open_already['id']}",
                "next": "end it, or record in it - two open sessions on one side would leave the comparison "
                        "not knowing which one is the side's answer"}
    return {"ok": True, "run": chosen, "campaign": pair["campaign"]}


def start(store: Store, *, campaign_ident: str, side: str, manifest: dict[str, Any],
          runner: Callable[..., dict[str, Any]] | None = None, target: str = "",
          live_build: dict[str, Any] | None = None, allow_unread_build: bool = False) -> dict[str, Any]:
    """Open a session for one side, fix the lines it answers, and start the captures those lines declare.

    Before anything is opened, the box's own current build answer is compared with the build this side measured - see
    the gate below, which is what makes section 5.4.3's "attribution identical to automated verdicts" true rather than
    decorative.  `live_build` is that answer, from `worker.session_build`; passing nothing is a refusal rather than a
    default, because a caller that forgot to ask would otherwise open sessions that look attributed.

    The lines are fixed at the moment the session opens, from the campaign's own checklist: a session that read the
    checklist afresh on every page load could gain or lose a checkbox halfway through, and a person part-way through
    a session would be answering a different question than the one the session was opened for.

    Section 5.4.1 asks the hub to start the log capture each checkbox declares as the session starts, so this does -
    through the same box seam adding a box uses, and recorded whichever way the box answers.  A session whose box the
    hub cannot dial still opens and still takes verdicts; what it says out loud is which captures are missing and why,
    so nobody mistakes a session with no logs for a session where nothing was worth capturing.
    """
    allowed = recordable(store, campaign_ident, side)
    if not allowed.get("ok"):
        return {"ok": False, "reason": allowed["reason"], "next": allowed.get("next", "")}
    measured = allowed["run"]
    from hub import builds as build_rules

    # What build the box is on **at the moment the session opens**, asked of the box rather than copied from the
    # campaign's note about the run.  A run's build answer is established by its job - read before the suite was armed -
    # and a hand verdict inherits that run's identity, so without this it would also inherit that run's build answer
    # however old it is.  The lab's boxes move: a box-switch, a re-image or a hand `apt-get install` between the run and
    # the session leaves hand verdicts filed under a build the box was never on, looking exactly like attributed ones.
    if live_build is None:
        return {"ok": False,
                "reason": "the box's current build was never read, so a hand verdict here has no build under it",
                "next": "the session route has to ask the box first; if it could not reach the box, the answer is to "
                        "fix ssh and try again, or open the session knowingly unattributed"}
    elif live_build.get("unreadable"):
        if not allow_unread_build:
            return {"ok": False, "reason": str(live_build["unreadable"]),
                    "next": "open the session with the unattributed tick if you still want the verdicts filed here - "
                            "they will say on every page that this hub never read the build they were made against"}
    else:
        wanted = str(measured.get("version") or "")
        found = str(live_build.get("installed") or "")
        if not wanted:
            if not allow_unread_build:
                return {"ok": False,
                        "reason": f"the run on this side, `{measured.get('run_id')}`, never recorded a version for "
                                  f"{live_build.get('subject') or 'its subject package'}, so there is nothing to "
                                  "check a hand verdict against",
                        "next": "collect a run on this side whose build answer was read, or open the session "
                                "knowingly unattributed"}
        elif found != wanted:
            return {"ok": False,
                    "reason": f"this box reports `{found or 'nothing installed'}`, and the "
                              f"{build_rules.SIDE_LABEL.get(side, side)} run `{measured.get('run_id')}` "
                              f"measured `{wanted}`",
                    "next": "those are two builds: put the box back on the side you are checking, or start a run and "
                            "a session for the build the box is actually on"}

    chosen, _keyless = lines(manifest)
    if not chosen:
        return {"ok": False, "reason": "this checklist declares no checkbox a person can record - no line carries a "
                                       "hand join key",
                "next": "declare one in the checklist's decisions file, or this session has nothing to ask"}
    session = {"id": _session_id(), "campaign": campaign_ident, "side": side,
               "host": str(measured["host"]), "run_id": str(measured["run_id"]),
               "suite": str(measured.get("suite") or ""),
               "checklist_digest": str(measured.get("checklist_digest") or ""),
               # What the box said it was running, at the moment this session opened, next to the version the side's
               # run measured.  Kept in the session rather than read from the campaign later: the box moves, and a
               # sealed session has to be able to say afterwards what build its verdicts were made against.
               "build_answer": str(live_build.get("installed") or ""),
               "run_version": str(measured.get("version") or ""),
               "build_read": not (live_build.get("unreadable") or not measured.get("version")),
               "state": words.SESSION_OPEN, "started": _now(), "ended": "",
               "lines": chosen, "records": [], "captures": [],
               "events": [{"at": _now(), "text": "session opened"}]}
    if not session["build_read"]:
        session["events"].append(
            {"at": _now(), "text": "opened with no build read from the box: the verdicts recorded here are not "
                                   "attributed to a build, and every page that shows them says so"})
    store.save_session(session)
    captures = start_captures(store, str(session["id"]), runner=runner, target=target)
    campaign = store.campaign(campaign_ident)
    campaign.setdefault("events", []).append(
        {"at": _now(), "text": f"a manual session for the {side} side was opened ({session['id']}, "
                               f"{len(chosen)} line(s))"})
    store.save_campaign(campaign)
    return {"ok": True, "session": store.find_session(str(session["id"])), "captures": captures}


def _declared(session: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(line["id"]): line for line in session.get("lines") or []}


def record(store: Store, session_id: str, fields: dict[str, str]) -> dict[str, Any]:
    """File what a person reported, and say what was refused.

    The field names are the ones the page sends - `verdict:<join key>`, `note:<join key>` - which is the convention
    the old `/manual` form already used, kept so the rule lives in one place and a test can walk the form's names
    through to the store without a server.

    A verdict word outside `passed`/`failed` is refused and named, never folded: the old form defaulted an empty
    verdict to `not run`, which filed an observation nobody made.  A key the session was not opened for is named the
    same way.  Silence is not a receipt.
    """
    session = store.find_session(session_id)
    if not session.get("id"):
        return {"ok": False, "notice": f"no session `{session_id}` in this store"}
    if str(session.get("state") or "") != words.SESSION_OPEN:
        return {"ok": False, "notice": f"session `{session_id}` is {session.get('state')}; a sealed session records "
                                       "nothing further"}
    declared = _declared(session)
    keys = sorted({key.split(":", 1)[1] for key in fields
                   if ":" in key and key.split(":", 1)[0] in ("verdict", "note")})
    if not keys:
        return {"ok": False, "notice": "the submission carried no line rows (verdict:/note: fields), so nothing "
                                       "was recorded"}
    saved: list[str] = []
    refused: list[str] = []
    for name in keys:
        if name not in declared:
            refused.append(f"`{name}` - this session was not opened for that line")
            continue
        verdict = str(fields.get(f"verdict:{name}") or "").strip()
        note = str(fields.get(f"note:{name}") or "").strip()
        if not verdict:
            if not note:
                refused.append(f"`{name}` - neither a verdict nor a note was submitted")
                continue
            saved.append(f"`{name}` note only")
            existing = [entry for entry in session["records"] if entry.get("id") == name]
            if existing:
                existing[-1]["note"] = note
                existing[-1]["at"] = _now()
            else:
                session["records"].append({"at": _now(), "id": name, "verdict": "", "note": note,
                                           "checkbox": declared[name]["checkbox"]})
            continue
        if verdict not in HUMAN_VERDICTS:
            refused.append(f"`{name}` - `{verdict}` is not a verdict a person can record "
                           f"(it is one of {', '.join(HUMAN_VERDICTS)}; if nothing was checked, leave the line blank)")
            continue
        session["records"].append({"at": _now(), "id": name, "verdict": verdict, "note": note,
                                   "checkbox": declared[name]["checkbox"]})
        saved.append(f"`{name}` -> {verdict}")
    session.setdefault("events", []).append({"at": _now(), "text": "recorded: " + (", ".join(saved) or "nothing")})
    store.save_session(session)
    notice = ("recorded " + str(len(saved)) + " line(s): " + ", ".join(saved)) if saved \
        else "nothing was recorded from this submission"
    if refused:
        notice += "  |  refused: " + "; ".join(refused)
    return {"ok": bool(saved), "notice": notice, "session": session, "saved": saved, "refused": refused}


def _capture_entry(session: dict[str, Any], key: str, command: str = "") -> dict[str, Any]:
    """The one record of what happened to this line's capture, found or started.

    One entry per line rather than one per attempt: the session page has to answer "is anything being captured for
    this line, and did it produce anything" and two entries for one line would make that a question about which row
    to read.  A restarted capture overwrites the outcome and keeps its history in the session's events.
    """
    for entry in session.setdefault("captures", []):
        if str(entry.get("id") or "") == str(key):
            if command:
                entry["command"] = command
            return entry
    entry = {"at": _now(), "id": str(key), "command": command}
    session["captures"].append(entry)
    return entry


def capture_start(store: Store, session_id: str, key: str, *,
                  runner: Callable[..., dict[str, Any]] | None = None,
                  target: str = "") -> dict[str, Any]:
    """Start one line's capture on the box, and write down what the box said.

    The failure cases are the point of recording this at all: `sudo -n` refused because a finished run dropped the
    sudoers grant, the tool not installed, the box not dialable from this hub.  Each becomes a sentence on the session
    page.  None of them stops a person recording what they saw, because a capture is this project's witness-gathering
    and its failure says nothing about the software being checked.
    """
    session = store.find_session(session_id)
    if not session.get("id"):
        return {"ok": False, "notice": f"no session `{session_id}` in this store"}
    if str(session.get("state") or "") != words.SESSION_OPEN:
        return {"ok": False, "notice": f"session `{session_id}` is {session.get('state')}; its capture is not running"}
    declaration = capture_for(key)
    if not declaration["command"]:
        return {"ok": False, "notice": f"nothing is declared to capture for `{key}`: {declaration['why']}"}
    entry = _capture_entry(session, key, declaration["command"])
    if not runner or not target:
        entry.update({"started": False, "rc": "", "detail": "the hub has no way to dial this box from this session"})
        notice = (f"capture for `{key}` was not started: the hub does not know how to reach {session.get('host')}. "
                  "Add the box on /boxes, or start the capture from the session page once it is there")
    else:
        commands = capture_commands(session_id, key, declaration["command"])
        done = box_command(runner, target, commands["start"])
        rc = int(done.get("rc") or 0)
        entry.update({"started": rc == 0, "rc": rc, "detail": str(done.get("output") or "")[-1500:]})
        notice = (f"capture for `{key}` is running on {target}: `{declaration['command']}`" if rc == 0 else
                  f"capture for `{key}` did not start on {target} (exit {rc}); your verdict is unaffected")
    session.setdefault("events", []).append({"at": _now(), "text": notice})
    store.save_session(session)
    return {"ok": bool(entry.get("started")), "notice": notice, "entry": entry}


def start_captures(store: Store, session_id: str, *,
                   runner: Callable[..., dict[str, Any]] | None = None,
                   target: str = "") -> list[dict[str, Any]]:
    """Every capture the lines of this session declare, started in one call - section 5.4.1."""
    session = store.find_session(session_id)
    return [capture_start(store, session_id, str(line["id"]), runner=runner, target=target)
            for line in session.get("lines") or [] if capture_for(str(line["id"]))["command"]]


def capture_collect(store: Store, session_id: str, key: str, *,
                    runner: Callable[..., dict[str, Any]] | None = None,
                    target: str = "") -> dict[str, Any]:
    """Stop one line's capture and file what it produced.

    The stop command also prints the log, so one round trip both ends the process and brings the evidence back; if the
    box answers with nothing, that is filed as an empty capture rather than dropped, because "we looked and there was
    nothing" is a fact a reviewer is entitled to see.
    """
    declaration = capture_for(key)
    session = store.find_session(session_id)
    if not session.get("id"):
        return {"ok": False, "notice": f"no session `{session_id}` in this store"}
    if str(session.get("state") or "") != words.SESSION_OPEN:
        return {"ok": False, "notice": f"session `{session_id}` is {session.get('state')}; its captures were stopped "
                                       "when it ended"}
    if not declaration["command"] or not runner or not target:
        why = ("no capture is declared for it" if not declaration["command"]
               else "the hub does not know how to reach the box this session ran on")
        return {"ok": False, "notice": f"nothing was collected for `{key}`: {why}"}
    commands = capture_commands(session_id, key, declaration["command"])
    done = box_command(runner, target, commands["stop"])
    return capture(store, session_id, key, command=declaration["command"], outcome=done)


def collect_captures(store: Store, session_id: str, *,
                     runner: Callable[..., dict[str, Any]] | None = None,
                     target: str = "") -> list[dict[str, Any]]:
    """Stop and file every capture this session started, because the session is ending (section 5.4.3).

    A capture left running on a box is the hub's leak, so a session that cannot collect says so in its own log rather
    than going quiet: the command ends by itself after `CAPTURE_SECONDS`, and the session records that it was not
    collected rather than pretending the evidence was empty.
    """
    session = store.find_session(session_id)
    out: list[dict[str, Any]] = []
    for entry in list(session.get("captures") or []):
        if not entry.get("started") or entry.get("file"):
            continue
        key = str(entry.get("id") or "")
        if not runner or not target:
            note(store, session_id, f"capture of `{key}` was left running on {session.get('host')}: the hub cannot "
                                    f"dial that box to stop it, and the command ends by itself after "
                                    f"{CAPTURE_SECONDS}s")
            continue
        out.append(capture_collect(store, session_id, key, runner=runner, target=target))
    return out


def capture(store: Store, session_id: str, key: str, *, command: str,
            outcome: dict[str, Any]) -> dict[str, Any]:
    """File what the box's capture produced for one line, or the reason it did not.

    This is the hub's own work, and it is reported as such: an empty log, a refused `sudo -n`, or a capture command
    the box does not have all become a sentence on the session page beside the verdict.  None of them change a
    verdict, and none of them are reported as a fault in the software being tested.
    """
    session = store.find_session(session_id)
    if not session.get("id"):
        return {"ok": False, "notice": f"no session `{session_id}` in this store"}
    declared = _declared(session).get(key)
    if not declared:
        return {"ok": False, "notice": f"this session was not opened for `{key}`, so its capture has no line to attach to"}
    rc = int(outcome.get("rc") or 0)
    text = str(outcome.get("output") or "")
    entry = _capture_entry(session, key, command)
    entry.update({"at": _now(), "rc": rc, "lines": len(text.splitlines()), "detail": text[-1500:],
                  "file": "", "ok": False})
    if rc == 0 and text.strip():
        written = store.save_session_capture(str(session["host"]), str(session["run_id"]), session_id,
                                             capture_paths(session_id, key)["store"], text)
        entry["file"] = str(written.name)
        entry["ok"] = True
        notice = f"capture for `{key}` kept: {entry['lines']} line(s) in `{written.name}`"
    else:
        notice = (f"capture for `{key}` produced nothing (the command exited {rc}); the verdict stands on its own and "
                  "the note beside it is the evidence")
    session.setdefault("events", []).append({"at": _now(), "text": notice})
    store.save_session(session)
    return {"ok": bool(entry["ok"]), "notice": notice, "entry": entry}


def note(store: Store, session_id: str, text: str) -> dict[str, Any]:
    """One line in the session's own log, in the hub's words about its own work.

    Start and stop of a capture belong here rather than in `captures`, which is about what a capture *produced*: a
    person reading the session page can then see the order - started, nothing collected, sealed - without the hub
    turning any of it into a judgement.
    """
    session = store.find_session(session_id)
    if not session.get("id"):
        return {"ok": False, "notice": f"no session `{session_id}` in this store"}
    session.setdefault("events", []).append({"at": _now(), "text": text})
    store.save_session(session)
    return {"ok": True, "notice": text}


def seal(store: Store, session_id: str, *, runner: Callable[..., dict[str, Any]] | None = None,
         target: str = "") -> dict[str, Any]:
    """End a session: stop its captures, make its verdicts the side's, and tell the campaign.

    Sealing is one action whatever happened inside the session.  A session ended with nothing recorded is sealed with
    no verdicts - the campaign keeps asking for those lines, and there is no third state that lets an unfinished
    session read as a settled question.

    Section 5.4.3 puts the stopping of capture inside this action, so the session cannot be sealed with a process
    still running on the box: whatever was started is stopped and filed first, and a capture that could not be
    collected is written down as not collected.  The session is re-read afterwards, because the collection is itself a
    write - sealing a stale copy would throw away the evidence the collection just brought back.
    """
    found = store.find_session(session_id)
    if not found.get("id"):
        return {"ok": False, "notice": f"no session `{session_id}` in this store"}
    if str(found.get("state") or "") == words.SESSION_SEALED:
        return {"ok": False, "notice": f"session `{session_id}` is already sealed; its verdicts are already the "
                                       f"{found.get('side')} side's"}
    collect_captures(store, session_id, runner=runner, target=target)
    session = store.find_session(session_id)
    session["state"] = words.SESSION_SEALED
    session["ended"] = _now()
    verdicts = {str(entry.get("id")): entry for entry in session.get("records") or [] if entry.get("verdict")}
    captured = [entry for entry in session.get("captures") or [] if entry.get("file")]
    session.setdefault("events", []).append(
        {"at": _now(), "text": f"session sealed: {len(verdicts)} verdict(s) recorded, "
                               f"{len(captured)} capture(s) kept"})
    store.save_session(session)
    campaign = store.campaign(str(session["campaign"]))
    if campaign.get("id"):
        campaign.setdefault("events", []).append(
            {"at": _now(), "text": f"the manual session for the {session['side']} side was sealed: "
                                   f"{len(verdicts)} of {len(session.get('lines') or [])} line(s) recorded, "
                                   f"{len(captured)} capture(s) kept"})
        store.save_campaign(campaign)
    return {"ok": True, "session": session, "verdicts": len(verdicts), "captures": len(captured),
            "notice": f"sealed. the {session['side']} side now answers {len(verdicts)} line(s) a person checked, "
                      f"with {len(captured)} capture(s) beside them"}


def verdicts(store: Store, host: str, run_id: str) -> dict[str, dict[str, Any]]:
    """What a person recorded about one run, keyed by the hand join key the checklist declares.

    Sealed sessions only, and the newest wins: two sessions on one side is a thing that happens (a person checks two
    lines on Monday and two more on Tuesday), and the later answer is the side's answer.  An open session answers
    nothing here, which is what keeps `waiting on manual` true while someone is still at the box.

    Each record carries the session id and, when capture produced a file, the path under the run's directory - so a
    verdict a person made is one click from what libinput saw while they made it.
    """
    out: dict[str, dict[str, Any]] = {}
    for session in sorted(store.sessions(host, run_id), key=lambda record: str(record.get("started") or "")):
        if str(session.get("state") or "") != words.SESSION_SEALED:
            continue
        for entry in session.get("records") or []:
            if not entry.get("verdict"):
                continue
            kept = {"verdict": words.verdict_of(entry.get("verdict")), "session": str(session["id"]),
                    "at": str(entry.get("at") or ""), "note": str(entry.get("note") or ""),
                    "side": str(session.get("side") or ""),
                    # False only when the session was opened with the unattributed tick, or on a side whose run never
                    # recorded a version.  The verdict stays - a person did check the box, and losing that would be its
                    # own kind of false - but it cannot be read as a claim about a build.
                    "build_read": bool(session.get("build_read", True)), "evidence": []}
            for capture_entry in session.get("captures") or []:
                if capture_entry.get("id") == entry.get("id") and capture_entry.get("file"):
                    kept["evidence"].append(f"manual/{session['id']}/{capture_entry['file']}")
            out[str(entry.get("id"))] = kept
    return out


def open_session(store: Store, campaign_ident: str, side: str) -> dict[str, Any]:
    """The session a side has in progress, if any."""
    for session in store.sessions():
        if (str(session.get("campaign") or "") == str(campaign_ident) and str(session.get("side") or "") == str(side)
                and str(session.get("state") or "") == words.SESSION_OPEN):
            return session
    return {}


def for_campaign(store: Store, campaign_ident: str) -> list[dict[str, Any]]:
    """Every session this campaign has had, newest first - open and sealed alike."""
    return [session for session in store.sessions() if str(session.get("campaign") or "") == str(campaign_ident)]


def box_command(run: Callable[..., dict[str, Any]] | None, target: str, remote: str,
                *, timeout: int = 60) -> dict[str, Any]:
    """One command against a box, through the hub's seam.

    `run` is `Hub.run_command` when there is one and `hub.worker.run_command` when there is not - the same seam
    adding a box uses, for the same reason: the pins over this flow answer like a box instead of dialling one,
    because a pin that dialled a lab machine would be a product test in disguise.  The ssh options come from
    `hub.worker.ssh_options`, so a hub that pins its traffic to an address does that for a capture too.
    """
    from hub import worker

    command = run or worker.run_command
    return command(["ssh", *worker.ssh_options(), target, remote], stdin="", timeout=timeout)
