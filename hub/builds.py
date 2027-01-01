"""The A/B pair: which build a run is a claim about, and whether the box was actually on it.

Why this exists
---------------
A regression checklist is a comparison, not a list of passes.  "The Sound items pass" means nothing on its own:
it means *passing on build B when they passed on build A*, or *passing on build B, with no build-A verdict in
this store, which is a claim nobody can compare*.  Before 2026-12-28 the hub recorded whatever version a box
happened to be running and never compared it to anything, so a suite could run against a build nobody intended
and its verdicts would still be filed under the checklist.  The lab has already shown why that matters: the
same suite on 22.04, 24.04 and 26.04 gives different answers, and `apt-cache policy` on a COSMIC build embeds
the source commit (`1.12.0~1795559883~24.04~33991c1`), so "which build" is answerable exactly - if somebody
asks it.

So a run has a **side** - `baseline` (A) or `candidate` (B) - the expected version and commit for that side are
declared on the Settings page (per box, because a 24.04 machine and a 26.04 machine have different package
versions), and the hub checks the box's own `apt-cache policy` answer against the declaration *before it arms
the box*.  Four things can come out of that comparison and they are rendered differently, on purpose:

* **matched** - the box is on the build this run is a claim about;
* **mismatched** - it is not, and the job stops before anything is launched, naming both versions;
* **not declared** - nobody has said what this side should be, so the run records what it found and nothing
  validates it, which is stated on the run page rather than quietly treated as a pass;
* **not recorded** - the box answered, but not about the packages this suite is about.

The pairing rule is the other half of the request: a checklist item needs a verdict on **both** sides to be a
regression result.  An item with a verdict on one side only is shown that way, with the install command that
would let the other side be run - the hub never pretends an A run happened, and it never switches a machine's
packages by itself.
"""

from __future__ import annotations

import re
from typing import Any

#: The two sides of a comparison.  Names, not letters, so a run record reads as an argument: "A" and "B" mean
#: whatever the last person who set them said they mean.
SIDES = ("baseline", "candidate")

#: How a side is written where a person reads it.
SIDE_LABEL = {"baseline": "A · baseline", "candidate": "B · candidate"}

#: What each build verdict means **to a reader holding a run**, in one wording per fact.  These are not verdicts about
#: the product - they are what the hub can say about the machine a verdict was measured on - which is why they are
#: sentences and not badges: the glossary's closed vocabulary is verdicts, absences, comparisons and sessions, and a
#: build claim is none of those.  `matched` gets its own sentence rather than an empty string because the affirmative is
#: information: a reviewer deciding whether a B verdict is about the PR at all needs to see that the run proved its
#: build, not merely infer it from the absence of a warning.
#:
#: Every one of them is reachable: `compare_build` returns the first five, `""` is a run collected before this hub
#: checked builds, and a campaign's export and the campaign page both quote this table, so the two documents cannot
#: describe the same run's build differently.
BUILD_SENTENCE: dict[str, str] = {
    "matched": "this run proved it ran the build this side declares",
    "mismatched": "this run ran a different build than the one this side declares, so its verdicts are not evidence "
                  "about this side's build",
    "unverifiable": "the hub could not tell which build this run was taken on, so its verdicts are not tied to a build",
    "not recorded": "this run's box never answered the version question for the judged package, so its build was "
                    "never checked",
    "not declared": "nothing declares a build for this side, so nothing checked what this run was built from",
    "": "this run never recorded a build verdict - it was collected before this hub checked builds, and its verdicts "
        "belong to no side of a pair",
}

#: What to say about a build answer outside that table.  `compare_build` can only return the five, so this is reached
#: by a record that was edited or written by an older hub - and saying nothing about it would be the same silence as
#: printing no claim at all.
BUILD_CLAIM_UNKNOWN = "the hub recorded a build answer this code does not recognise, so which build this run was " \
                      "taken on is not established"


#: Where a run's expected build came from, one sentence each.  There are two sources, and a reader weighing a
#: `mismatched` verdict needs to know which promise was broken: the archive's (the branch built something else than
#: the campaign was told) or the Settings page's (a number somebody typed is no longer current).  Like the five words
#: above, this prints as a machine fact and never as a badge: it is a fact about the hub's own record.
EXPECTED_FROM = {
    "archives": "the build this run was asked to run was read from the archives when the campaign was named",
    "settings": "the build this run was asked to run is what this hub declares for that suite and side",
}


def expected_source(build: dict[str, Any] | None) -> str:
    """The sentence for where a collected run's expectation came from, or "" when the record does not say.

    Records written before criterion 11 carry no source.  Answering `""` rather than guessing "settings" is the same
    rule as the build claim: a hub that narrates its own records is worse than one that says it cannot read them.
    """
    return EXPECTED_FROM.get(str((build or {}).get("expected_from") or ""), "")


def build_claim(verdict: Any) -> str:
    """One sentence: what this hub can say about the build a run was taken on.

    The campaign page, the campaign export and a bundle's own export all call this, so the same run cannot be
    described three ways.  An unrecognised word gets a sentence rather than an empty string: the fact that the hub
    cannot read its own record is worth saying out loud.
    """
    word = str(verdict or "")
    return BUILD_SENTENCE.get(word, BUILD_CLAIM_UNKNOWN)

#: The one package a suite's verdicts are a claim about.  `tests/cosmic-settings/*` is a claim about the
#: `cosmic-settings` build; `tests/system76-power/*` is a claim about `system76-power`.
SUITE_SUBJECT: dict[str, str] = {"cosmic-settings": "cosmic-settings", "system76-power": "system76-power"}

#: Packages recorded next to the subject and **not** judged.  Measured on the 24.04 lab box on 2026-12-28:
#: `cosmic-settings 1.12.0~1798041764~24.04~93fdf5e` sits beside
#: `cosmic-settings-daemon 1.12.0~1797612346~24.04~966416c`, and those stamps differ by design - each package is
#: stamped from its own build.  Judging the daemon against the app's declaration would refuse runs on a box that
#: is exactly right, and a check that cries wolf is worse than no check.  It is recorded because "the app is this
#: build, and beside it sits this daemon" is the claim a reviewer actually reads: the settings app talks to that
#: daemon, so its build is part of what a verdict was produced by.
#:
#: Nothing else is here.  `cosmic-panel`, `cosmic-comp`, `cosmic-launcher`, `cosmic-applets` and `system76-power`
#: were in the list the hub asked every run, which put them on a cosmic-settings run page as though the run were a
#: claim about them - and asked on 2026-12-30, that was the complaint: "this is the cosmic-settings tests so it
#: should not be mentioning cosmic-panel or system76-power".  A package with no measured role in the suite's claim
#: is not context, and the cheapest honest fix is to stop asking about it: `packages_for` is what the preflight,
#: the collect and the branch probe all ask, so a suite now asks about its subject and its daemon and nothing else.
SUITE_CONTEXT: dict[str, tuple[str, ...]] = {"cosmic-settings": ("cosmic-settings-daemon",),
                                             "system76-power": ()}


#: Verdicts the comparison can return.  Closed, so a page cannot invent a fifth kind of confidence.
VERDICTS = ("matched", "mismatched", "not declared", "not recorded", "unverifiable")


def side_of(record: dict[str, Any] | None) -> str:
    """The side a job or a run record belongs to, defaulting to the candidate.

    Defaulting to `candidate` is the honest default for a lab that is testing a new build: a run submitted
    without saying which side it belongs to is a run about the build under test, and its record says so.
    """
    value = str((record or {}).get("build") or (record or {}).get("side") or "").strip().lower()
    return value if value in SIDES else "candidate"


def declared(document: dict[str, Any] | None, suite: str, side: str, *,
             host: str | None = None) -> dict[str, str]:
    """What this hub says the box *should* be running for that suite and side.

    Read from the settings document, which is per-box by construction: `defaults.targets.<suite>.<side>` with a
    host's difference on top, so a 24.04 and a 26.04 machine can each have their own expected build.

    It accepts either shape a caller is likely to have - a stored document (`defaults`/`hosts`) or an already
    resolved one - and resolves the first through `config.effective`, because passing a stored document here and
    getting `{}` back would be reported to a person as "nothing is declared", which is a wrong claim about the
    hub's own settings.
    """
    from hub import config as hubconfig

    document = document or {}
    if hubconfig.is_profiled(document):
        document = hubconfig.effective(document, host)
    section = hubconfig.dig(document, f"targets.{suite}.{side}") or {}
    if not isinstance(section, dict):
        return {}
    return {key: str(value) for key, value in section.items() if value not in (None, "")}


def field_paths(suite: str) -> list[tuple[str, str]]:
    """The settings fields a suite's A/B declaration is made of: (path, kind) pairs.

    `deb` is a file name published on the hub's Resources page, for the case measured in this lab: Pop's archive
    carries only its current build, so the other side of a pair exists only as a package somebody kept.

    `branch` is the other way to name a side, and the one the lab uses for new work: a Pop staging branch, written
    the way `apt-manage` wants it (`testing-cosmic-settings-pr2378`).  A branch is not a version - it is rebuilt
    whenever the branch moves - so the version for that side is read from the box's own `apt-cache policy` answer
    after the branch is added and its lists are read.
    """
    return [(f"targets.{suite}.{side}.{leaf}", kind)
            for side in SIDES
            for leaf, kind in (("version", "version"), ("commit", "commit"), ("deb", "file"), ("branch", "branch"))]


def subject_for(suite: str) -> str:
    """The package a suite's verdicts are a claim about.  Unknown suite: COSMIC Settings, stated as a guess."""
    return SUITE_SUBJECT.get(suite, SUITE_SUBJECT["cosmic-settings"])


def context_for(suite: str) -> tuple[str, ...]:
    """Packages recorded beside the subject and never judged."""
    return SUITE_CONTEXT.get(suite, SUITE_CONTEXT["cosmic-settings"])


def packages_for(suite: str) -> tuple[str, ...]:
    """Everything to ask `apt-cache policy` about: the subject first, then its context."""
    return (subject_for(suite),) + context_for(suite)


def collect_packages(suite: str) -> tuple[str, ...] | None:
    """What a **run record** should ask about, or None to ask the store's general list.

    The difference from :func:`packages_for` is the unknown suite.  `packages_for` is used by the preflight and the
    install steps, where a suite has already been chosen and a guess is harmless; a collect that guesses would
    write a `versions_command` naming packages this run's suite never claimed, and a page quoting that command would
    present the guess as the question that was asked.  None means "the suite is not one this hub has a table for":
    the collect then asks the broad list and the page says which packages are not part of the claim.
    """
    return packages_for(suite) if suite in SUITE_SUBJECT else None


def version_tail(version: str) -> str:
    """The two parts of a Pop!_OS version that identify a build in a name a person reads.

    `1.12.0~1798041764~24.04~93fdf5e` is package version, build epoch, release, commit.  All four are worth seeing
    on a page, which is what the build column does; in an identifier the epoch and the release repeat what the box
    and the timestamp already say, so the id carries the first and the last - `1.12.0-93fdf5e`.  A version with no
    commit-shaped tail keeps its whole cleaned form, because guessing which part matters is how an id ends up
    naming the wrong build.
    """
    parts = [part for part in re.split(r"[~+]", str(version or "").strip()) if part]
    if not parts:
        return ""
    commit = parts[-1]
    if len(parts) >= 2 and re.fullmatch(r"[0-9a-f]{7,12}", commit):
        return _ident(f"{parts[0]}-{commit}")
    return _ident("-".join(parts))[:28]


def _ident(text: str) -> str:
    """A fragment usable inside an identifier: letters, digits, dot, dash, plus - nothing that needs escaping."""
    return re.sub(r"[^A-Za-z0-9.+-]+", "-", str(text or "").strip()).strip("-")


def expected_for(document: dict[str, Any] | None, job: dict[str, Any]) -> tuple[dict[str, str], str]:
    """What this queued run will be judged against, and which of the two places that promise lives.

    A campaign that resolved its versions carries them on the job, and **that** is what the run is judged against: the
    candidate's build was read out of the branch's own package list when the campaign was named, which is closer to the
    question "what did the PR produce" than a number someone typed on the Settings page.  A job with no such answer
    falls back to the declaration, which is how every run before criterion 11 - and every run started for a campaign
    that named no box - is still judged against something.

    The second value is not decoration.  A `mismatched` verdict means a promise was broken, and which promise - the
    archive's or the Settings page's - decides what the person fixes.
    """
    from_job = job.get("expected") or {}
    if from_job.get("version") or from_job.get("commit"):
        picked = {key: str(value) for key, value in from_job.items()
                  if key in ("version", "commit", "branch", "deb") and value not in (None, "")}
        return picked, "archives"
    return (declared(document, str(job.get("suite") or ""), side_of({"build": job.get("build")}),
                     host=job.get("host")), "settings")


def job_slug(document: dict[str, Any] | None, job: dict[str, Any]) -> str:
    """What a job is a claim about, in the identifier itself: program, side, and the version declared for it.

    Asked after reading the queue: a job id of `job-20261229T175422Z` says when and nothing about what.  The
    timestamp stays - it is what orders and disambiguates - and the program and version come after it, read from this
    hub's own declaration for that box and side.

    What it does **not** do is name a version nobody declared.  A hub whose id says `cosmic-settings-1.12.0` when
    the Settings page holds no declaration is inventing a subject for the run; such a job's id says
    `no-version-declared`, which is the fact, and matches what the build column and the refusal say.
    """
    if job.get("kind") == "reprovision":
        return _ident(f"overlay-{job.get('overlay') or 'unnamed'}") or "overlay-unnamed"
    suite = str(job.get("suite") or "")
    side = side_of({"build": job.get("build")})
    # The job's own answer first: a campaign that resolved its versions will judge the run against those, and an id
    # naming the Settings declaration would describe a judgement this job is not going to make.
    expected, _source = expected_for(document, job)
    if not expected.get("version") and expected.get("branch"):
        # A branch is a declaration, not a version: it is rebuilt whenever the branch moves, and the version only
        # becomes knowable after the box's lists have been read.  Naming the branch in the id says what the job is a
        # claim about without inventing the number that box will report later.
        return _ident(f"{subject_for(suite)}-{side}-branch-{expected['branch']}")
    tail = version_tail(str(expected.get("version") or "")) or "no-version-declared"
    return _ident(f"{subject_for(suite)}-{side}-{tail}")


def compare(expected: dict[str, Any], collected: dict[str, Any] | None, *, subject: str,
            context: tuple[str, ...] = ()) -> dict[str, Any]:
    """Does the box's `apt-cache policy` answer agree with what this side was supposed to be?

    `collected` is `parse_apt_policy`'s output: `{package: {installed, candidate, commit}}`.  Only `subject` is
    judged; `context` packages are reported with it, because a reviewer wants to see what sat next to the thing
    under test, and a comparison that silently judges a package nobody declared is how a correct box gets refused.

    The commit is the identity when both sides have one - a COSMIC version string is a build stamp, and the same
    source can be stamped twice.  Where only a version is declared, the version is what is compared, and the
    record says the commit was not declared rather than implying it was checked.

    Nothing here returns `matched` on an absence.  A missing declaration is `not declared`, a subject package
    absent from the box's answer is `not recorded`, and a box that did not answer at all is `unverifiable` at the
    call site - all four are different facts and three of them are not a pass.

    A side declared by **branch** instead of version gets its version from the box's own answer, because that is the
    only place a branch's current build is written down.  The measured shape is one package with two rows - the
    release archive at priority 1001 (that number is a pin, not apt's default) and the branch at 500 until
    `apt-manage add` writes its own pin at 1002 - so this function reads which row names the branch and compares the
    installed version against that.  A branch with no row of its own is `unverifiable` with the origins the box did
    mention, which is how "the source was added but its lists were never read" reads differently from "the branch
    does not build this package".
    """
    from hub import store as hubstore

    if not expected.get("version") and not expected.get("commit") and not expected.get("branch"):
        return {"verdict": "not declared", "subject": subject,
                "detail": [f"nothing is declared for {subject} on this side: the run records the build it found, "
                           "and nothing validates it"],
                "expected": expected, "found": {}}

    block = collected or {}
    state = block.get(subject)
    if state is None:
        return {"verdict": "not recorded", "subject": subject,
                "detail": [f"the box's version block says nothing about {subject} - the run cannot be checked "
                           "against the declaration, which is a collection gap, not a build mismatch"],
                "expected": expected, "found": {}}

    if not expected.get("version") and not expected.get("commit") and expected.get("branch"):
        branch = str(expected["branch"])
        reading = hubstore.branch_reading(block, subject, branch)
        if not reading["found"]:
            listed = ", ".join(reading["origins"][:4]) or "no archive at all"
            return {"verdict": "unverifiable", "subject": subject,
                    "detail": [f"this side is declared as the staging branch {branch}, and this box's version table "
                               f"for {subject} has no row from it. The archives it does list: {listed}. Adding the "
                               "source without reading its lists, or a branch that is not published for this "
                               "release, both look like this"],
                    "expected": {**expected, "version": "", "branch": branch}, "found": state}
        expected = {**expected, "version": reading["best"],
                    "version_source": f"read from this box's own policy answer: branch {branch} offers "
                                      f"{reading['best']} at priority {reading['priority']}"}

    details: list[str] = []
    installed = str(state.get("installed") or "")
    commit = str(state.get("commit") or "")
    want_version = str(expected.get("version") or "")
    want_commit = str(expected.get("commit") or "")
    if not installed:
        verdict = "mismatched"
        details.append(f"{subject}: not installed on this box (declared {want_version or want_commit})")
    elif want_commit:
        # The commit wins where both sides have one: a COSMIC version string is a build stamp, and the same
        # source can be stamped twice.
        if commit and commit == want_commit:
            verdict = "matched"
            details.append(f"{subject}: commit {commit} is the declared one (installed {installed})")
        elif not commit:
            verdict = "unverifiable"
            details.append(f"{subject}: installed {installed} carries no commit, so the declared commit "
                           f"{want_commit} could not be checked")
        else:
            verdict = "mismatched"
            details.append(f"{subject}: commit {commit}, declared {want_commit} (installed {installed})")
    elif want_version:
        if installed == want_version:
            verdict = "matched"
            details.append(f"{subject}: installed {installed} is the declared version "
                           "(no commit declared, so the commit was not checked)")
        else:
            verdict = "mismatched"
            details.append(f"{subject}: installed {installed}, declared {want_version}")
    else:
        verdict = "not declared"
        details.append(f"{subject}: installed {installed}; this side declares a commit only, and this version "
                       "string carries none")

    found = {subject: {"installed": state.get("installed"), "commit": state.get("commit")}}
    for name in context:
        other = block.get(name)
        if other is None:
            details.append(f"{name}: not reported by the box (recorded as context, not judged)")
            continue
        found[name] = {"installed": other.get("installed"), "commit": other.get("commit")}
        details.append(f"{name}: installed {other.get('installed') or 'not installed'} "
                       "(context, not judged)")
    return {"verdict": verdict, "subject": subject, "detail": details, "expected": expected, "found": found}


def which_side(document: dict[str, Any] | None, suite: str, collected: dict[str, Any] | None, *,
               host: str | None = None) -> str:
    """Which declared side this box's version answer matches, or "" when that cannot be said.

    Asked of the box after a run, so a job that moved the machine leaves a record of where it left it - the next
    run's expectation depends on it.  Only one side can match when the two sides are declared differently, which
    is the point of declaring them separately; if both sides carry the same declaration, "" is the honest answer,
    because nothing on the box can tell two identical builds apart.
    """
    answers = [side for side in SIDES
               if (declared(document, suite, side, host=host).get("version")
                   or declared(document, suite, side, host=host).get("commit"))
               and compare(declared(document, suite, side, host=host), collected,
                           subject=subject_for(suite))["verdict"] == "matched"]
    return answers[0] if len(answers) == 1 else ""


def install_hint(package: str, version: str, *, held: str = "") -> str:
    """The command that would put a box on the other side of the pair.

    Shown on the page so a person can see exactly what a switched run changes.  The hub runs the equivalent itself
    **only** for a job whose submitter ticked the box-switch, and then records the command, its exit code and the
    box's version answer afterwards: changing what a machine has installed changes the meaning of the evidence
    about to be collected, so it is either an explicit choice or it does not happen.

    With a held package declared, the hint is that file rather than the archive: measured on 2026-12-28, the
    archives on the lab box carry one version each, so an apt hint for the other side would be a command that
    cannot work.
    """
    if held:
        return f"sudo dpkg -i {held}"
    return f"sudo apt install --allow-downgrades {package}={version}" if version else f"sudo apt install {package}"


def branch_hint(package: str, branch: str, *, codename: str = "") -> list[str]:
    """The commands that put a box on a declared staging branch, in the order that works.

    Written down rather than summarised because the order is the substance:

    1. upgrade and reboot **first**.  A branch's archive is pinned above the release archive (repolib writes 1002
       for `o=pop-os-staging-<branch>`), so upgrading after the branch is added would pull branch builds of
       everything on the machine, not the package under test;
    2. `apt-manage add -y popdev:<branch>` - `-y` is repolib's terse flag, the one that makes the call
       non-interactive;
    3. `apt-get update`.  Adding a source writes two files and teaches apt nothing: until the lists are read,
       `apt-cache policy` still shows only the release version and the branch appears to offer nothing;
    4. read the box's own answer, which is where the branch's version lives;
    5. install that version, named exactly, so an unrelated package cannot become the subject of the run.

    This project's box-side script does all five and gives each failure its own exit code; the hint shows both
    because a person working by hand needs to see what the script is doing.
    """
    return [
        "sudo apt-get update && sudo apt-get full-upgrade -y   # then reboot: the release side is measured on an "
        "up-to-date machine",
        f"sudo apt-manage add -y popdev:{branch}",
        "sudo apt-get update                                   # without this the branch has no versions to show",
        f"apt-cache policy {package}                            # the release version and {branch}'s build, together",
        f"sudo apt-get install -y {package}=<the version that answer says comes from {branch}>",
        "# or all of it, with one exit code per rung: bash ~/gui-testing/scripts/apt_branch.sh install "
        f"{branch} --packages {package}",
    ]


def pair_state(index: dict[str, list[dict[str, Any]]], *, suite: str | None = None,
               host: str | None = None) -> dict[str, dict[str, Any]]:
    """Per item: the newest verdict recorded on each side, plus the newest one no build claim supports.

    This is the shape a regression result actually needs.  One side empty is not a failure and not a pass - it
    means the comparison has not been run, and a page that folds it into either hides the work that is left.

    A verdict joins a side **only when the run that produced it was verified to be on that side**
    (`build_verdict == "matched"`).  Everything else - a run recorded before the hub knew about builds, a run on a
    side nobody declared, a box that would not answer the version question - goes to `unattributed` and is counted
    separately.  Defaulting an unknown run to the candidate side is the overclaim this function exists to prevent:
    it would read as "measured on the build under test", which is a claim about a build nothing confirmed.
    """
    out: dict[str, dict[str, Any]] = {}
    for name, entries in index.items():
        relevant = [entry for entry in entries
                    if (not suite or not entry.get("suite") or entry.get("suite") == suite)
                    and (not host or entry.get("host") == host)]
        per_side: dict[str, Any] = {side: None for side in SIDES}
        for side in SIDES:
            chosen = [entry for entry in relevant
                      if entry.get("build") == side and entry.get("build_verdict") == "matched"]
            per_side[side] = chosen[0] if chosen else None
        unverified = [entry for entry in relevant
                      if not (entry.get("build") in SIDES and entry.get("build_verdict") == "matched")]
        per_side["unattributed"] = unverified[0] if unverified else None
        out[name] = per_side
    return out
