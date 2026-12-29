#!/usr/bin/env python3
"""What kind of install is this box, and what would freshening it mean - asked of the box, changed by nothing.

    ./probes/provisioning_state.py
    ./probes/provisioning_state.py --plan fresh-overlay --name campaign-a --source @base

The lab boxes run a Pop!_OS **immutable** install: the root is a BTRFS subvolume named `@overlay-<name>`, and
`immutable(1)` manages disposable overlays over a read-only `@base`.  That is the lab's choice, not a property of
"a target box", so the framework asks rather than assumes - and the answer decides what the hub is allowed to
offer.  This probe is the measurement half of that rule; the hub's reprovision action is the acting half, and it
refuses unless a record like this one says the box can do it.

Read-only by construction: the queries are `findmnt`, `/proc/cmdline`, `command -v`, `--version`, `status`,
`list-names` and `sudo -n true`.  `--plan` prints commands, it does not run them; the only way anything here ever
reaches a mutating verb is a person running the hub's job, which records each step.

Two measured facts this probe exists to keep true:

* unprivileged, the CLI answers Pool / Running / Boot default and then fails its BTRFS search, so the overlay
  inventory comes back as a permission error.  "I could not read it" is not "there are none", and the probe says
  which of the two happened;
* the installed CLI is **0.1.0** while the lab's reference man page describes **0.5.0**, and they spell the same
  intent differently - `create NAME [FROM]` versus `create NAME --from SOURCE`.  Every command in a printed plan
  is built from the grammar this box reports, so a plan shown here is a plan this box's tool would accept.

| verdict | meaning |
| --- | --- |
| `immutable overlay install` | the box has an overlay scheme; a freshen is expressible here |
| `plain install` | no overlay to freshen: the hub must not offer the action for this box |
| `tool absent` / `verbs unknown` | the scheme may be there but the CLI is not, so nothing is offered |

Root is reported, not gated: the record says which route this box grants it (passwordless for the verb, a
command-specific sudoers grant that does not cover it, or a passphrase the job must carry on stdin).  An overlay
install is offered the action whichever route it uses, because a hub job can bring a passphrase.
"""
import argparse  # noqa: E402
import json  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.provision import QUERIES, collect, parse_usage, plan  # noqa: E402

ITEM = "lab.provisioning_state"


def run(command: str) -> tuple[int, str]:
    """One shell line, its combined output, and its exit status.  Nothing here writes to the box."""
    done = subprocess.run(["bash", "-c", command], capture_output=True, text=True, timeout=60)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--plan", choices=("fresh-overlay", "switch", "reset"), default="",
                        help="print the steps this box's own grammar would need; nothing is run")
    parser.add_argument("--name", default="", help="overlay name for --plan")
    parser.add_argument("--source", default="", help="source overlay or @base for --plan")
    parser.add_argument("--json", action="store_true", help="print the record as JSON at the end")
    parser.add_argument("--no-bundle", action="store_true",
                        help="print only: no run directory. The hub calls the probe this way when it is "
                             "collecting a box's state, because a state question asked fifty times should not "
                             "leave fifty bundles behind")
    args = parser.parse_args()

    artifacts: RunArtifacts | None = None
    if not args.no_bundle:
        artifacts = RunArtifacts.create("/tmp/opencode/provisioning-runs",
                                        metadata={"probe": "provisioning_state", "plan": args.plan,
                                                  "name": args.name, "source": args.source})
        print(f"BUNDLE {artifacts.run_dir}", flush=True)

    def save(name: str, payload: str) -> None:
        """Archive into the bundle when there is one; print-only collections keep nothing on disk."""
        if artifacts is not None:
            Path(artifacts.run_dir, name).write_text(payload, encoding="utf-8")

    record = collect(run)
    lines = ["=== every question this probe asked, and the box's verbatim answer ==="]
    for step in record["steps"]:
        lines.append(f"\n$ {step['command']}   rc={step['rc']}")
        lines.extend(f"  {line}" for line in step["output"].splitlines())
    text = "\n".join(lines)
    print(text, flush=True)
    save("provisioning-answers.txt", text + "\n")
    save("provisioning-record.json", json.dumps(record, indent=2) + "\n")

    print("\n=== what that means ===", flush=True)
    print(f"scheme: {record['scheme']}", flush=True)
    print(f"running overlay: {record['overlay'] or 'not named'}   root subvolume: "
          f"{record['root']['subvol'] or '?'} (id {record['root']['subvolid'] or '?'})   "
          f"read-only root: {record['root']['read_only']}", flush=True)
    print(f"kernel rootflags: {record['cmdline'].get('rootflags', 'not recorded')}", flush=True)
    print(f"pool: {record['status']['pool'] or 'not recorded'}   boot default: "
          f"{record['status']['boot_default'] or 'not recorded'}", flush=True)
    print(f"CLI: {record['cli']['path'] or 'not found'}  {record['cli']['version']}", flush=True)
    print(f"verbs this CLI offers: {', '.join(record['cli']['verbs']) or 'unreadable'}", flush=True)
    if record["overlays"] is not None:
        print(f"overlays on this box: {', '.join(record['overlays'])}", flush=True)
    else:
        print(f"overlays on this box: NOT READABLE - {record['overlays_note'] or 'no reason given'} "
              "(this is not 'there are none')", flush=True)
    print(f"root route: {(record.get('root_access') or {}).get('mode', 'not asked')} - "
          f"{(record.get('root_access') or {}).get('note', '')}", flush=True)
    if record["reprovision"]["possible"]:
        print("VERDICT: immutable overlay install, CLI present - the hub may offer a reprovision for this box",
              flush=True)
    else:
        print("VERDICT: the hub must NOT offer a reprovision for this box:", flush=True)
        for reason in record["reprovision"]["reasons"]:
            print(f"  - {reason}", flush=True)

    status = 0
    if args.plan:
        usages = {}
        for verb in ("create", "switch", "reset"):
            if verb in record["cli"]["verbs"]:
                rc, help_text = run(f"immutable {verb} --help 2>&1")
                print(f"\n=== `immutable {verb} --help` (rc={rc}) ===", flush=True)
                print("\n".join(f"  {line}" for line in help_text.splitlines()), flush=True)
                usages[verb] = parse_usage(help_text)
        made = plan(args.plan, name=args.name, source=args.source,
                    running=f"@overlay-{record['overlay']}" if record["overlay"] else "", usages=usages)
        print(f"\n=== plan {args.plan!r}: {len(made['steps'])} step(s) ===", flush=True)
        for step in made["steps"]:
            # Three kinds of step, and printing them with one word would blur them: a command this hub would run,
            # a step the hub performs itself (a reboot, a wait, asking again), and a command the planner refused
            # to build - whose argv is shown only so the reason can be checked against it.
            if step.get("runnable"):
                lead = f"  will run: {' '.join(step['argv'])}"
            elif step["argv"] and str(step["argv"][0]).startswith("<"):
                lead = f"  hub does: {step['argv'][0][1:-1]}"
            else:
                lead = f"  NOT RUN: {' '.join(step.get('withheld') or []) or '(nothing was built)'}"
            print(f"{lead}\n      {step['purpose']}", flush=True)
        if made["refused"]:
            status = 1
            print("REFUSED - this plan will not be run:", flush=True)
            for reason in made["refused"]:
                print(f"  - {reason}", flush=True)
        else:
            print("the plan is buildable from this box's own grammar; it still needs a person to run it, and "
                  "the hub records every step and re-asks the box afterwards", flush=True)
        # Same marker discipline as the record: the hub reads this block out of a stream that also carries the
        # box's verbatim answers, so its start and end are named, not inferred.
        print("\n##PROVISIONING-PLAN-BEGIN", flush=True)
        print(json.dumps(made, indent=2), flush=True)
        print("##PROVISIONING-PLAN-END", flush=True)
        save("provisioning-plan.json", json.dumps(made, indent=2) + "\n")

    if args.json:
        # Markers, not a bare object: this output also carries the box's verbatim answers, and a parser that
        # guesses where the JSON starts is a parser that will read an answer as a record.
        print("\n##PROVISIONING-JSON-BEGIN", flush=True)
        print(json.dumps(record, indent=2), flush=True)
        print("##PROVISIONING-JSON-END", flush=True)

    if artifacts is not None:
        artifacts.record_item(ITEM, status="passed" if not status else "failed",
                              metadata={"scheme": record["scheme"], "overlay": record["overlay"],
                                        "privileged": record["privileged"],
                                        "reprovision": record["reprovision"],
                                        "overlays_note": record["overlays_note"]})
        artifacts.finalize(status="passed" if not status else "failed")
        print(f"\nBUNDLE {artifacts.run_dir}", flush=True)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
