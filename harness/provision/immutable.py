"""How a lab box is provisioned, asked of the box rather than assumed.

This project's contract with a target box has always been "ssh-able, deployable, armable": a framework that
assumed one lab owner's image design would make portability a claim instead of a property (recorded on
2026-12-27).  What this module adds is the other half of that rule - *ask the box how it is provisioned, and if
it says it can freshen itself, offer that as a hub action*.

Everything here is a reader of answers, never an executor.  The hub's worker runs the commands, records each one
as its own step, and verifies the result by asking again; a module that both planned and ran would be a module
whose failures could not be shown to a reviewer.

Measured on `10.17.90.120` on 2026-12-29, which is the evidence the classifiers below are written against:

    findmnt / -no SOURCE,FSTYPE,TARGET,OPTIONS
      /dev/nvme0n1p2[/@overlay-test] btrfs / rw,noatime,...,subvololid=264,subvol=/@overlay-test
    /proc/cmdline
      root=UUID=cd5ac515-... rootflags=subvol=@overlay-test
    command -v immutable
      /usr/local/bin/immutable
    immutable --version
      immutable 0.1.0
    immutable status                      # no root
      Pool:        /pool
      Running:     @overlay-test
      Boot default:unset
      Overlays:
      error: btrfs subvolume list failed: ERROR: can't perform the search: Operation not permitted
    immutable list-names                  # no root
      error: btrfs subvolume list failed: ERROR: can't perform the search: Operation not permitted

Two things are in that block and both became rules.  The mount answer is readable without root, so a box's
provisioning *scheme* is always knowable.  The overlay *inventory* is not: unprivileged answers end in a
permission error, and an inventory that came back empty because it was not permitted must never be reported as
"the box has no overlays".

And the installed CLI (0.1.0) is older than the man page in the lab's `holodeck` reference (0.5.0): this box takes
`immutable create NAME FROM` positionally where the newer grammar is `create NAME --from SOURCE`.  A driver
written from documentation would have failed on the box it drives, so the grammar is read from the box's own
`--help` output every time a command is built.
"""

from __future__ import annotations

import re
from typing import Any, Callable

#: One probe command per answer, all read-only.  Kept as data so the hub and the on-box probe ask the exact same
#: questions and a pin can diff them.
QUERIES: dict[str, str] = {
    "root_mount": "findmnt / -no SOURCE,FSTYPE,TARGET,OPTIONS",
    "kernel_cmdline": "tr ' ' '\\n' < /proc/cmdline | grep -E '^(root=|rootflags=)' || true",
    "cli_path": "command -v immutable || echo NONE",
    "cli_version": "immutable --version 2>&1 | head -1",
    "status": "immutable status 2>&1",
    "list_names": "immutable list-names 2>&1 | head -40",
    "privilege": "sudo -n true 2>&1 && echo PRIVILEGED || echo UNPRIVILEGED",
}

#: What a reprovision plan may ask the box to do.  Each kind is a sequence of the box's own verbs; nothing here
#: invents a verb.
PLAN_KINDS = ("fresh-overlay", "switch", "reset")

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SOURCE = re.compile(r"^(@base|@overlay-[A-Za-z0-9._-]+|[A-Za-z0-9][A-Za-z0-9._-]{0,63})$")


def name_is_safe(value: str) -> bool:
    """Is this a name the box's own tool would accept, and that cannot smuggle an argument?

    Arguments end up on a remote shell, so the two failures to prevent are a name that starts with a dash
    (`--reboot` arriving as an accident) and a name holding a separator.  Rejecting is better than quoting here:
    an overlay name that needs quoting is not an overlay name the tool would have created either.
    """
    return bool(_NAME.match(value or ""))


def source_is_safe(value: str) -> bool:
    """A source may be an overlay name, `@base`, or `@overlay-<name>` - the tool's three forms."""
    return bool(_SOURCE.match(value or ""))


def parse_root_mount(answer: str) -> dict[str, Any]:
    """The mount answer as fields: the subvolume the root is, its id, and whether it is writable."""
    out: dict[str, Any] = {"raw": answer.strip(), "subvol": "", "subvolid": "", "fstype": "", "source": "",
                           "read_only": None}
    fields = answer.split()
    if fields:
        out["source"] = fields[0]
        out["fstype"] = fields[1] if len(fields) > 1 else ""
        match = re.search(r"\[([^\]]+)\]", out["source"])
        if match:
            out["subvol"] = match.group(1)
    for field in answer.split(","):
        if field.startswith("subvol="):
            out["subvol"] = field.split("=", 1)[1]
        elif field.startswith("subvolid="):
            out["subvolid"] = field.split("=", 1)[1]
        elif field.strip() in ("ro", "rw"):
            out["read_only"] = field.strip() == "ro"
    return out


def parse_cmdline(answer: str) -> dict[str, str]:
    """`root=` and `rootflags=` as the kernel saw them."""
    out: dict[str, str] = {}
    for line in answer.splitlines():
        line = line.strip()
        if line.startswith("rootflags="):
            out["rootflags"] = line.split("=", 1)[1]
        elif line.startswith("root="):
            out["root"] = line.split("=", 1)[1]
    return out


def parse_cli_verbs(answer: str) -> list[str]:
    """The verbs this installed CLI actually offers, from its own `help` block.

    Read from the box because the installed version and the documented version differ (0.1.0 on the box, 0.5.0 in
    the lab's reference man page), and a driver that planned a verb the installed CLI lacks would fail mid-plan
    with a box half-provisioned.

    Layout is pinned by indentation rather than by assuming clap's shape: the indent of the first entry sets the
    depth, a deeper line is a wrapped description and not a verb, and a section heading at or above that depth
    ends the block (`Options:` on the measured box).
    """
    verbs: list[str] = []
    inside = False
    indent: int | None = None
    for line in answer.splitlines():
        if not inside:
            if line.strip().lower() == "commands:":
                inside = True
            continue
        stripped = line.strip()
        if not stripped:
            continue
        depth = len(line) - len(line.lstrip())
        if stripped.endswith(":") and (indent is None or depth <= indent):
            break
        if indent is None:
            indent = depth
        if depth != indent:
            continue
        first = stripped.split()[0]
        if re.fullmatch(r"[a-z][a-z-]{1,20}", first):
            verbs.append(first)
    return verbs


def parse_status(answer: str) -> dict[str, Any]:
    """The three answers `immutable status` gives without root, and whether the overlay list was readable.

    Unprivileged, the CLI prints Pool / Running / Boot default and then fails on the BTRFS search.  Those three
    answers are real and are kept; the list is recorded as unreadable with the CLI's own error, never as empty.
    """
    out: dict[str, Any] = {"pool": "", "running": "", "boot_default": "", "overlays": None, "overlays_note": "",
                           "raw": answer.strip()}
    pending = False
    for line in answer.splitlines():
        stripped = line.strip()
        if stripped.startswith("Pool:"):
            out["pool"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Running:"):
            out["running"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Boot default:"):
            out["boot_default"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Overlays:"):
            pending = True
        elif "error" in stripped.lower() and pending:
            out["overlays_note"] = stripped
            pending = False
    return out


def classify(answers: dict[str, str]) -> dict[str, Any]:
    """What this box is, from the answers alone - scheme, CLI, privilege, and whether reprovisioning is offered.

    The scheme comes from the mount, because that answer needs no privilege.  The CLI and the privilege are
    separate facts: an immutable install without the tool cannot be reprovisioned by this route, and an install
    with the tool but no non-interactive root is refused with that reason rather than attempted and failed.
    """
    root = parse_root_mount(answers.get("root_mount", ""))
    cmdline = parse_cmdline(answers.get("kernel_cmdline", ""))
    status = parse_status(answers.get("status", ""))
    verbs = parse_cli_verbs(answers.get("cli_help", ""))
    cli_path = (answers.get("cli_path") or "").strip()
    cli_present = cli_path and cli_path != "NONE"
    privileged = "PRIVILEGED" in (answers.get("privilege") or "") and "UNPRIVILEGED" not in (
        answers.get("privilege") or "")

    names = [root["subvol"], status.get("running") or "",
             (cmdline.get("rootflags") or "").replace("subvol=", "")]
    known = [name for name in names if name]
    if any(name.startswith("@overlay-") for name in known):
        scheme = "immutable-overlay"
    elif any(name in ("@base", "@base-old", "@base-old-2") for name in known):
        scheme = "immutable-base"
    elif any(name.startswith("@") for name in known):
        scheme = "subvolume-unknown-scheme"
    else:
        scheme = "plain"

    reasons: list[str] = []
    if scheme not in ("immutable-overlay", "immutable-base"):
        reasons.append(f"the box reports a {scheme} root, so there is no overlay for this hub to freshen")
    if not cli_present:
        reasons.append("no `immutable` command on this box, so its overlay verbs cannot be asked of it")
    elif not set(verbs) & {"create", "switch", "reset"}:
        reasons.append(f"the installed `immutable` offers {verbs or 'no readable verb list'} - none of the verbs "
                       "this hub knows how to plan")
    if not privileged:
        reasons.append("the box does not answer `sudo -n true`, so a reprovision would stop at a passphrase "
                       "prompt (arm the box, or run the job from a driver that supplies it)")

    overlays = answers.get("list_names", "").strip().splitlines() if not status.get("overlays_note") else None
    if overlays == []:
        overlays = None
    return {
        "scheme": scheme,
        "overlay": (status.get("running") or root["subvol"]).replace("@overlay-", ""),
        "root": root,
        "cmdline": cmdline,
        "status": status,
        "overlays": overlays,
        "overlays_note": status.get("overlays_note") or "",
        "cli": {"path": cli_path, "version": (answers.get("cli_version") or "").strip(), "verbs": verbs},
        "privileged": privileged,
        "reprovision": {"possible": not reasons, "reasons": reasons},
    }


def collect(run: Callable[[str], tuple[int, str]]) -> dict[str, Any]:
    """Ask every question and classify the answers.  `run` returns `(rc, combined output)`; it never raises here.

    The commands and their exit statuses travel with the result: a provisioning record a reviewer cannot
    reproduce is a claim, and an answer that came back rc!=0 is visible in the record rather than smoothed over.
    """
    answers: dict[str, str] = {}
    steps: list[dict[str, Any]] = []
    for name, command in QUERIES.items():
        rc, output = run(command)
        answers[name] = output
        steps.append({"query": name, "command": command, "rc": rc, "output": output.strip()[:1500]})
    rc, help_text = run("immutable --help 2>&1")
    steps.append({"query": "cli_help", "command": "immutable --help 2>&1", "rc": rc, "output": help_text[:2000]})
    answers["cli_help"] = help_text
    record = classify(answers)
    record["steps"] = steps
    return record


# ---------------------------------------------------------------------------------
# Grammar: what the installed CLI accepts, read from the installed CLI
# ---------------------------------------------------------------------------------

def parse_usage(help_text: str) -> dict[str, Any]:
    """The `Usage:` line and the long options of one subcommand.

    Measured on the box's 0.1.0: `immutable create --help` prints `Usage: immutable create <NAME> [FROM]` while
    `immutable reset --help` prints `Usage: immutable reset [OPTIONS] <NAME>` with `--from <FROM>`.  Same intent,
    different spelling, and the spelling decides how a source is passed - so it is parsed, not assumed.
    """
    usage = ""
    for line in help_text.splitlines():
        if line.strip().startswith("Usage:"):
            usage = line.strip()
            break
    options = re.findall(r"(--[a-z][a-z-]+)(?: <[A-Z-]+>)?", help_text)
    positionals: list[str] = []
    for token in usage.split():
        bare = token.strip("<>[]()")
        if token[0] in "<[(" and token[-1] in ">])" and re.fullmatch(r"[A-Z][A-Z-]*", bare) and bare != "OPTIONS":
            positionals.append(token)
    return {"usage": usage,
            "options": sorted(set(options) - {"--help"}),
            "positionals": positionals,
            "has_from_flag": "--from" in options}


def build_command(verb: str, name: str, *, source: str = "", once: bool = False, yes: bool = False,
                  usage: dict[str, Any] | None = None) -> tuple[list[str], list[str]]:
    """The argv for one verb, or the reasons it will not be built.

    Nothing runs here.  A plan is a list of argv lists plus the reasons a step is refused, so the hub can show a
    person exactly what it is about to do to a lab box before it does it.
    """
    problems: list[str] = []
    if verb not in ("create", "switch", "reset", "delete"):
        return [], [f"{verb!r} is not a verb this hub knows; the box's own `--help` is the list of what it has"]
    if not name_is_safe(name):
        problems.append(f"overlay name {name!r} is not accepted: letters, digits, dot, dash and underscore, "
                        "starting with a letter or digit")
    argv = ["immutable", verb]
    if source:
        if not source_is_safe(source):
            problems.append(f"source {source!r} is not one of the tool's three forms: an overlay name, `@base`, "
                            "or `@overlay-<name>`")
        elif verb == "create" and usage and not usage.get("has_from_flag"):
            argv.append(source)  # this CLI takes the source positionally: `create NAME [FROM]`
        elif verb in ("create", "reset") and usage and usage.get("has_from_flag"):
            argv += ["--from", source]
        elif verb == "delete":
            argv += ["--into", source]
        elif verb in ("create", "reset"):
            # No `--help` was read for this verb: use the newer grammar and say so in the plan rather than
            # guessing silently, because a positional source on a newer CLI is an argument error mid-plan.
            argv += ["--from", source]
            problems.append("the verb's own `--help` was not read, so the source is passed as `--from` (the "
                            "newer grammar); if this box takes it positionally the step will fail and say so")
    if verb == "switch" and once:
        if "--once" in (usage or {}).get("options", []) or usage is None:
            argv.append("--once")
        else:
            problems.append(f"this box's `switch` does not offer --once (its usage says "
                            f"{(usage or {}).get('usage', 'unknown')!r}), so a one-boot switch is not available")
    if verb == "delete" and yes:
        argv.append("--yes")
    if not problems:
        argv.append(name)
    return ([] if problems else argv), problems


def plan(kind: str, *, name: str, source: str = "", running: str = "", usages: dict[str, dict[str, Any]] | None
         = None) -> dict[str, Any]:
    """The steps a reprovision needs, as argv plus the reboot plus the verification - and the refusals.

    `running` is what the box says it is in, because the dangerous case is measurable: freshening the overlay you
    are standing in.  The lab's tool documents one handled case (`reset init` while booted in init, rebuilt in
    the initrd) and leaves the rest undefined, so a plan that would do it is refused and the reason names the
    state that would have to change first.
    """
    usages = usages or {}
    problems: list[str] = []
    steps: list[dict[str, Any]] = []
    if kind not in PLAN_KINDS:
        return {"kind": kind, "steps": [], "refused": [f"{kind!r} is not one of {', '.join(PLAN_KINDS)}"]}
    if kind == "fresh-overlay":
        argv, why = build_command("create", name, source=source or "@base", usage=usages.get("create"))
        steps.append({"argv": argv, "purpose": f"snapshot a new overlay {name!r} from {source or '@base'}"})
        problems += why
        argv, why = build_command("switch", name, usage=usages.get("switch"))
        steps.append({"argv": argv, "purpose": f"point the boot default at {name!r}"})
        problems += why
    elif kind == "switch":
        argv, why = build_command("switch", name, usage=usages.get("switch"))
        steps.append({"argv": argv, "purpose": f"point the boot default at {name!r}"})
        problems += why
    elif kind == "reset":
        if running and running in (name, f"@overlay-{name}") and name != "init":
            problems.append(f"the box is running in {name!r}: freshening the overlay you are standing in is not "
                            "a documented operation except `reset init`, which the tool rebuilds in the initrd.  "
                            "Plan `switch` to another overlay first, or target init deliberately")
        argv, why = build_command("reset", name, source=source, usage=usages.get("reset"))
        steps.append({"argv": argv, "purpose": f"delete and re-snapshot {name!r}"
                      + (f" from {source}" if source else " from the tool's default source")
                      + (" (this is the documented one-reboot case: the rebuild runs in the initrd using the "
                         "source's kernel and the same boot lands in the new init)"
                         if name == "init" and running in ("init", "@overlay-init") else "")})
        problems += why
        if not source:
            problems.append("no source was named: this CLI's default source is the **running** overlay, which "
                            "freshens a box onto itself - name `@base` or an overlay to freshen from")
    steps.append({"argv": ["<reboot>"], "purpose": "reboot so the boot default takes effect"})
    steps.append({"argv": ["<wait-for-session>"], "purpose": "wait for the login session the harness needs"})
    steps.append({"argv": ["<re-collect>"],
                  "purpose": "ask the box again and compare: running overlay, root subvolume and its id"})
    if problems:
        # A refused plan carries no runnable argv.  A caller that forgot to read `refused` would otherwise run a
        # half-built command against a lab box, and "the hub damaged a box because a step was built anyway" is the
        # one failure this file exists to make impossible.
        for step in steps:
            step["runnable"] = bool(step["argv"]) and not str(step["argv"][0]).startswith("<")
            step["argv"] = [] if step["runnable"] else step["argv"]
    expected = {"overlay": name if kind != "reset" else (name or ""),
                "expect_subvol_change": kind == "reset"}
    return {"kind": kind, "name": name, "source": source, "steps": steps, "refused": problems,
            "expected": expected}
