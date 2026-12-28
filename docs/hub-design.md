# The results hub: the server side of this testing

Status: **under construction** - the design is fixed by what bundles already contain; nothing here
is aspirational except the parts marked *planned*.

The hub runs on a lab box (never a workstation), accumulates every run's bundle from every test
box, and is the thing a person points a browser at to review what testing found.

## What the hub stores

`store/<host>/<run_id>/` holds what `harness/report/writer.py` produces, collected over ssh:
the bundle directory (`items/`, `manifest.json`, `resume/`, `test_report.txt`) and the
`<run_id>.tar.xz` archive.  The manifest's `run_id/status/summary/metadata` drive every index
page; nothing on the hub is trusted beyond what the bundle says.

## Reports

Static, hyperlinked, no build step: index of boxes, per-box runs, per-run report rendered from
`test_report.txt` with each item's row linking into `items/<item_id>/` evidence frames and the
bundle archive.  A reviewer follows verdict -> witness -> frame without logging into anything.

## Submit

Give the hub *user, password, host/IP, test selection* and it deploys (`scripts/deploy.sh`),
arms, launches the suite (`scripts/lab-run.sh` - its hardcoded password lines become a parameter)
and collects the result into the store.  The submitted password is used once to plant a key;
after that, key auth.

## Settings (`/config`)

Some facts about a run cannot be measured on the box that runs it: where the vision model lives (address, port,
model), which provider answers, the reply budget for one request, the screenshot tool, whether every working
frame is archived, and this hub's own resource URL.  Those are **hub settings**, edited on a page and stored at
`<store>/config.json` (0600, on the pool, therefore in the store's snapshots).

The page is wired, not decorative:

* the document has the same shape the harness reads (`harness/config/config.py`), and pins in
  `tests/test_hub_config.py` fail if the reader stops mentioning a field name the page writes;
* before a hub job starts a suite, the worker **pushes it to the box** over ssh (JSON on stdin, `umask 077`),
  merging so sections the hub does not model - the box's own peer facts - survive;
* what the box received, and which sections stayed the box's, is recorded on the run page under "Rig settings",
  because a verdict that depended on a vision model is only meaningful with the endpoint that was asked;
* a secret field is shown as a fingerprint, omitted from `/config.json` (the unauthenticated endpoint), and
  carried only in the ssh push;
* the lab address allow-list and a box's sudo passphrase are **not** editable here - the first is a
  code-reviewed boundary, the second is a submitted job secret.

## Resources (wired 2026-12-28)

The hub serves the shared test resources (`/resources/`): audio files and any other fixture a
suite plays or opens.  Boxes resolve a resource **cache -> hub -> repo copy -> synthesized
fallback** (`harness/cosmic/audio.py:probe_audio_path`), with `resources.base_url` in the box's
config.json naming the hub.  The first resources are `probe-noise-a.mp3` and `probe-noise-b.mp3`
- the low-band and high-band probe noises the sound preconditions play (peak ~-32 dBFS, chosen so
they are meter-readable at 150% amplification and inaudible across the room); their repo copies
are the seed for the hub's copies.

## Manual test registry (*planned*)

Some checklist items stay manual **by decision**, not by gap - the touchpad's "works as expected"
half (dotool's virtual mouse is not touch input), a measured lock-screen capture, and anything
else a human must drive.  The hub will carry a section listing those items, and the workflow is:

1. a person **registers a manual run** on the hub (who, when, which item, on which box);
2. from registration until the person closes it, the box runs an **evidence collector** - the
   same witnesses automated items use (config reads, `pactl`/`bluetoothctl`/`loginctl` answers,
   periodic frames) plus, at registration, a **version evidence block**: `dpkg -l` / `apt-cache
   policy` for the relevant packages, verbatim.  The apt version strings on this OS embed the
   source commit hash (`1.12.0~1795559883~24.04~33991c1` - `33991c1`), so a recorded version
   *is* a recorded commit; the hub parses that suffix out and links versions to runs;
3. the person records the finding against the evidence; the bundle lands in the store like any
   automated run, marked `manual`, with the operator's identity in its metadata.

Version evidence belongs in automated runs too - the manifest should carry the same package
block - so any verdict can always be read against "which cosmic-settings commit produced this"
(stated 2026-12-28, with the `apt-cache policy` output as the model).
