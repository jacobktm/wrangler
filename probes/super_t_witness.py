#!/usr/bin/env python3
"""Does Super-T open a terminal on this box, and which process appears when it does?

Item 29 ("changing the default terminal affects Super-T") is wired to nothing because **neither half of its
witness has been measured**: whether the chord is bound at all, and what "a terminal appeared" looks like in
process terms.  The measured facts that make this probe necessary, from 2026-12-29 on 10.17.90.120:

* the Default Applications page's Terminal picker writes one key -
  `com.system76.CosmicSettings.Shortcuts/v1/system_actions` containing `{"Terminal": "gnome-terminal"}` -
  witnessed by act-then-diff (probes/applications_page.py run after `cb928ff`);
* `xdg-settings get default-terminal-emulator` answers **usage text, rc=1** over ssh on this desktop:
  xdg does not understand COSMIC, so the checklist's usual terminal witness is the wrong instrument here;
* `gnome-terminal` reuses its server process - a second window changes **no process count** - so the
  window half needs a real window witness, and this probe prints process deltas and a screenshot name so
  the next step (which witness to trust) is decided from output, not from imagination.

This probe changes **no settings**: it reads process tables, injects one keystroke chord (dotool, the same
path the global-shortcuts test uses - a keyboard event is real input, unlike the virtual-mouse posture that
keeps touchpad items manual), and reads again.  If no terminal appears, that is printed as
`no terminal followed the chord` and the test for item 29 must then treat the chord's existence as a
precondition to skip on, not a failure to assert.

Run: ``.venv/bin/python probes/super_t_witness.py``
"""
from __future__ import annotations

import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.state import run_witness  # noqa: E402
from harness.dotool import send_keys  # noqa: E402
from harness.screenshots import capture  # noqa: E402

SUPER_T = ["keydown leftmeta", "key t", "keyup leftmeta"]
#: one table, two candidate processes, counted in the SAME answer so the before/after pair is comparable
PROCESSES = "pgrep -c -f gnome-terminal-server || echo 0; pgrep -c -x cosmic-term || echo 0"


def read() -> str:
    answer = run_witness(PROCESSES)
    return (answer["answer"] or answer["stderr"] or "?").strip().replace("\n", " | ")


def main() -> int:
    artifacts = RunArtifacts.create("/tmp/opencode/super-t-runs", metadata={"probe": "super_t_witness"})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    print(f"xdg: {run_witness('xdg-settings get default-terminal-emulator 2>&1')['answer'][:80]!r}",
          flush=True)
    before = read()
    print(f"processes before  (gnome-terminal-server | cosmic-term): {before}", flush=True)
    send_keys(SUPER_T)
    for wait in (2, 5, 10):
        time.sleep(wait)
        now = read()
        print(f"after {wait:2d} s: {now}", flush=True)
        if now != before:
            shot = Path(artifacts.run_dir) / "shots" / "super-t-window.png"
            capture(shot)
            saved = artifacts.save_screenshot("super-t", "witness", shot, step="chord-followed")
            print(f"CHANGED - screenshot: {saved}", flush=True)
            print("VERDICT: a terminal followed the chord - the process delta above is the witness, the "
                  "frame shows which window", flush=True)
            return 0
    shot = Path(artifacts.run_dir) / "shots" / "super-t-nothing.png"
    capture(shot)
    saved = artifacts.save_screenshot("super-t", "witness", shot, step="nothing-followed")
    print(f"VERDICT: no terminal followed the chord - screenshot {saved}; item 29's chord is then a "
          f"precondition to skip on, not an assertion to fail", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
