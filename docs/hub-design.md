# The results hub: the server side of this testing

Status: **under construction** - the design is fixed by what bundles already contain; nothing here
is aspirational except the parts marked *planned*.

The hub runs on a lab box (never a workstation), accumulates every run's bundle from every test
box, and is the thing a person points a browser at to review what testing found.

## The pages this hub serves (issue #1, section 8, migrated 2026-12-31)

Six pages, one vocabulary, one comparison rule.  The nav labels are the URL's words:

| page | route | what it answers |
|---|---|---|
| Campaigns | `/campaigns` | the front door: each campaign's release answer (proven count, regression list) without opening anything |
| Checklists | `/checklists` | the contract only - upstream's lines, this project's additions, each item's mode and decision prose |
| Boxes | `/boxes` | every configured box by model, in a named state, with the add-a-box flow and what is in flight on it |
| History | `/history` | every run, and the two-run comparison and baseline picking that work off them |
| Settings | `/settings` | hub defaults, one form per scope, and the published-files block |
| Glossary | `/glossary` | every status word the site prints, defined once (`hub/vocabulary.py`) |

A **campaign** is one pull request - repo plus branch - stored as a small record of references
(`hub/campaigns.py`: the baseline run picked, the candidate runs in order, the checklist revision each
answered).  Everything derived - the comparison table on the campaign page, the ad hoc
`/compare` page, and `GET /campaigns/<id>/checklist.md` - comes from one rule
(`hub/vocabulary.compare`, reached through `hub/comparison.py`), which is why the page and the export
cannot count the same campaign two ways.

The decisions section 8/§12 required to be stated rather than silently taken, all taken:

* a retired page answers **303 to where its content went**, never 404: an old bookmark should reach
  the rule, not a dead end (`/coverage` -> `/checklists`, `/export*` and `/running` -> `/campaigns`,
  `/jobs[/<id>]` -> the campaign or box page holding that job, `/items` and `/item` -> `/history`,
  `/manual` -> `/history`, `/resources` -> `/settings`, `/start` -> `/campaigns#create-campaign`);
* a retired **action** answers **410 with its reason**, not silence: `POST /submit` (a run is asked
  for from a campaign page now), and `POST /manual/register`, `POST /manual/<id>/record`,
  `POST /manual/<id>/close` (an observation is recorded in a manual session on a campaign side);
* there is exactly **one way to ask for a run**: the form on a campaign page.  A list page - the
  campaigns home, history, a box page - never carries the control that makes something happen, and
  the queue endpoint behind the old switch is gone rather than kept as an invisible second door,
  because a job attached to no campaign can never join a comparison;
* **legacy manual entries are read-only history** (`/history/manual/<id>`, marked unattributed).  They
  keep their version block and their witness answers on the page, and they never count toward proven,
  because an entry attached to no campaign side cannot say which build it observed;
* the **restart prose moved with the run form** rather than being dropped with the switch page: a
  campaign page says what has to restart before an installed build is the thing under test, and prints
  the class from `hub/restarts.py` as a machine fact (a `<code>`, not a badge - badges are the glossary's
  closed vocabulary of verdicts, absences, comparisons and session states);
* the dashboard's run list, its "needs a look" count and its elapsed-job column are **gone with the
  dashboard**: History carries runs, campaign and box pages carry live jobs, and the front page counts
  campaigns.
* what those pages carried **moved rather than went quiet**: the box-switch tick, the pair tick (asking
  for the campaign's other side as a second job on the same box - §5.2.4's same-box-or-different-box
  choice), the selection-is-passed-verbatim warning, and the honest limit of a live list ("only work this
  hub was asked for appears here ... not that nothing is running") are all on the campaign page or the
  box page now, and the claims gate holds those sentences.
* no page tells a reader to **use** a retired page.  The run page's gap sentence used to say "tick the
  box-switch on the submit form", and Settings' help and a worker refusal both said "Resources page";
  they name Settings' *Files the boxes fetch* block and the campaign page's *Start a run from this
  campaign* block instead, because an instruction that points at a 410 is not an instruction.
* **per-item build attribution was fixed on the way**: the checklist item page read `entry["side"]`, a key
  the store has never written (the item index carries `build` and `build_verdict`), so every verdict row
  printed "no build attributed" proved or not.  The item page now uses the renderer that reads the real
  keys, which distinguishes a proved side from an unproved one from a run collected before the hub asked.

Still planned, not migrated: naming which build a campaign's candidate is, by resolving the branch
against the box's own OS (issue #1 §5.2 and §12.1) - the measurement behind it is this file's section
"A side can be a branch, and then the box reports the version".

## How the hub is started, and how its code gets there (issue #6, recorded 2027-01-01)

The service runs the repo in place, with no build step and no virtualenv:

```
Environment=GUI_TESTING_HUB_ROOT=/srv/hub-store/wrangler   # the store, on the ZFS pool
ExecStart=/usr/bin/python3 -m hub.serve --repo /srv/hub-app/wrangler --port 8080
Restart=on-failure
```

`GUI_TESTING_HUB_ROOT` decides which store a `Store()` opens; `--repo` decides which `checklists/` and `resources/`
the pages read.  A hand-run instance takes the same two knobs - `GUI_TESTING_HUB_ROOT=/path/to/store python3 -m
hub.serve --repo /path/to/checkout --port 8099` - which is how a candidate revision is run beside the live one
without touching it.  The hub CLI is `python3 -m hub.cli <command>`; `hub` is a package with no `__main__`, so a
page that prints `python3 -m hub identify` is printing a command that fails, and
`tests/test_printed_commands.py` runs every command the pages and this document print to make sure none of them do.

**Nothing deployed this code, and now something does (issue #6, script wired 2027-01-01).** The live hub's app
directory is a plain copy, not a git checkout: measured 2027-01-01, the service was serving files dated 2026-12-29 with
no `hub/archives.py` in them, a week of merged work away from what people saw, and nothing about the running hub named a
revision.  `scripts/deploy_hub.sh` is the path, and the four properties that make a deploy reviewable afterwards:

* it deploys a **named revision** and writes it to `<app>/REVISION` - revision, describe, date, who ran it, the store it
  was deployed beside, and whether the tree was clean - so "which build is this hub?" is a `cat` away;
* it copies **tracked files only** (`git ls-files` into `rsync --files-from`), with `-c` checksum comparison for the
  reason `scripts/deploy.sh` records, and it does **not** `--delete`: a file already on the server that this revision
  does not own is reported, not removed;
* it **backs the app directory up first**, to a name carrying the moment it was taken, and keeps that backup in the
  store's `backups/` - the redundant, hourly-snapshotted pool - because a rollback stored on the single drive whose code
  is being replaced is no rollback if that drive is the problem.  Milliseconds in the name, because two attempts in one
  second must not overwrite each other's rollback (found by a pin, not in review);
* it **refuses the shapes where the receipt would be a lie**: a dirty checkout unless `--allow-dirty` labels the record
  `committed=no`, an app directory inside the store (code and evidence live on different disks - see
  `docs/hub-storage.md`), and a directory with no `hub/serve.py`.

It never writes to the store.  The one store operation it will perform is the box-registry migration of issue #5, and
only with `--migrate-store` said out loud - which is the order that matters, because the redesign reads
`store/registry/` while an older store keeps its boxes in `config.json`'s `hosts` and `provisioning/`, so deploying the
code without that leaves a hub that comes up with no boxes it can name a version for.

The last step is still a person's, and the script says so rather than pretending otherwise:

```
systemctl restart guitesting-hub        # needs root; the hub user can write the app directory but cannot restart
```

`--restart` tries it and reports honestly when `sudo` needs interactive authentication.  After a restart, the pair that
answers "did the restart pick up what was copied" is
`systemctl show guitesting-hub -p ExecMainStartTimestamp` next to `cat /srv/hub-app/wrangler/REVISION` - which is why the
record matters more than the copy.

`tests/test_hub_deploy.py` runs the script against a temporary repository and a temporary app directory - no hub, no
ssh, no store - and pins those properties, including that a dry run creates nothing and that a refusal leaves no receipt.


## What the hub stores

`store/<host>/<run_id>/` holds what `harness/report/writer.py` produces, collected over ssh:
the bundle directory (`items/`, `manifest.json`, `resume/`, `test_report.txt`) and the
`<run_id>.tar.xz` archive.  The manifest's `run_id/status/summary/metadata` drive every index
page; nothing on the hub is trusted beyond what the bundle says.

### Where a box lives, and what happens to a store that predates it (issue #5, wired 2027-01-01)

A box is `store/registry/<address>.json`: address, user, state, when it was added, the setup steps and the failure if it
has one.  That is the row `POST /boxes` writes and the row `POST /boxes/<address>/retry` needs - the retry takes no
password precisely because the row already says who to dial.

Stores written before this redesign kept their boxes somewhere else, and the redesign read neither place:
`config.json`'s `hosts` map (address to a settings blob, with **no user and no state** in it) and
`provisioning/<address>.json`.  Measured on the live hub, that meant: one of its two lab boxes vanished from the site
(the other survived only because `Store.boxes()` also unions addresses that have `runs/` or provisioning records), no
`user` or `state` for either, no `machine` record for either - and so no campaign could resolve a version, because
criterion 11 reads a campaign's two versions from a box's recorded release.  The one route that could have repaired it,
the passwordless retry, refused both machines: *"This hub has no box by that address."*

`hub.boxes.migrate_boxes` is the repair, and a box row is a claim about a machine, so it is constrained to what is known:

* addresses come from `config.json`'s `hosts` (either shape) and from `provisioning/`; **an address that has only ever
  reported a run gets no row**, because `Store.boxes()` already lists it and a run is not a claim that the hub configured
  that machine;
* the state is **`not checked`** - a new box state, in the glossary, grey like the other absences.  `ready` would claim a
  contact that was never made, and `unreachable` would claim an attempt that never happened;
* the user is the hub's default, and the row carries `migrated.user` saying it was **assumed**, not read;
* a row a person wrote is never touched or annotated - migration writes where there is nothing and reports what it kept;
* the provenance is in the record (`migrated.at`, `migrated.from`) **and on the boxes page**, because a row nobody
  created by asking should not read like one somebody did.

It runs at startup only when the registry is empty and the older records exist - so a hub can never come up box-less -
and as `python3 -m hub.cli migrate-boxes` for anyone who wants to see it first.  What it deliberately does not do is pretend
the machine is understood: the row says the hub has asked it nothing since, and the next step is a retry or
`python3 -m hub.cli identify <address>`.

The older `hosts` key is left where it is rather than deleted.  Deleting it would make a rollback lose the list again,
and reading both would put two sources of truth in one store; the registry is the only thing read from now on, and the
migration is what makes it non-empty.

## Reports

Static, hyperlinked, no build step: index of boxes, per-box runs, per-run report rendered from
`test_report.txt` with each item's row linking into `items/<item_id>/` evidence frames and the
bundle archive.  A reviewer follows verdict -> witness -> frame without logging into anything.

The markdown exports are the same comparison table the campaign page shows, and three rules keep them
from drifting from it (changed 2026-12-31, with pins):

* **a mark is keyed by the line's position in the document, not by its text.**  Upstream's own checklists
  repeat themselves - `system76-power` has two `Laptop with switchable graphics:` parents and thirteen
  `Switching from …` lines - and keying the marks by the slugified text printed one row's state on every
  line sharing it, so the document checked a box its own table had left unsettled.  The joins elsewhere
  still hang from the slug, because position is not stable across an upstream edit; inside one document in
  one export run it is the only key that cannot collide.
* **the rule label may not say more than the row does.**  A fixed `*no verdict on either side*` beside a row
  whose own reason was "baseline passed, candidate unknown" was the export arguing with the table it was
  generated from, so the label for that class is gone; `hub.vocabulary.compare` writes one sentence per row.
* **a per-bundle export links its evidence.**  One run, one build, a weaker mark - but the same links into
  the bundle's item folders and the run behind them.  A run that never matched a declared build is labelled
  "this run's" evidence rather than A or B: the label is a claim the run did not earn.

### What a count counts (criterion 6, wired 2026-12-31)

Criterion 6 asks that sub-step fragments never appear as top-level counts, and the checklists make that a real problem
rather than a hypothetical: `system76-power` has two headings upstream wrote as checkboxes, with 27 lines underneath
them, and the hub had been reporting that checklist as 37 of everything.

* **a comparison's counts are over claims, not rows.**  `comparison.headline` counts the lines that are not someone
  else's sub-step - standalone lines and the heading itself, which already carries its children's worst class.  The
  sub-items are counted apart, in `subitem_counts`, never folded into the headline.  `attention`, `regressions` and
  `failing_both` still span every row: a fragment that regressed is something to look at even though it does not add to
  the number of things the campaign had to prove.
* **the sentence explaining the split is written once**, in `comparison.counts_sentence`, and the campaign page and the
  markdown export both quote it.  Criterion 7 asks those two documents to show identical counts; two sentences that
  mean the same thing and are typed twice are how they stop agreeing.  The export's "of N claims (X upstream, Y this
  project added)" is counted over the same claims, because a sentence that mixes the two levels is the mixture the
  counts line exists to refuse.
* **the checklist page splits its own line count by level too.**  It counts a different thing - lines of a document,
  not comparisons - but a reader moves between the two pages, and "37 checkbox lines (10 claims of their own, 27
  sub-items under a heading)" is the same distinction in the same words.  A flat checklist says nothing about sub-items.
* **the glossary defines it**, because criterion 9 makes that page the only place a status word is explained, and
  "proven 1" is a claim about which rows were counted.

Two follow-ups from that same audit, both settled 2027-01-01:

* **a checklist page says what its own counts measure** (issue #2).  `checklist.counts()` had computed
  `paired on both builds`, `baseline (A) only` and `candidate (B) only` on every listing and no page printed them - dead
  code whose docstring promised a claim.  It is wired rather than deleted, with a fourth non-overlapping category
  (`measured on neither side`), because "how much of this checklist has been measured on both builds?" belongs on the
  page that lists the checklist.  `not attributed to a build` overlaps those four on purpose - a line can have a build
  side *and* a verdict from a run that named no build - so the page states it in its own sentence rather than folding it
  into the arithmetic.  And because a checklist count and a campaign count look alike, the sentence names its unit:
  **checkbox lines**, not claims, with the glossary's "a count counts claims, not fragments" linked from it.
* **a heading's sentence counts answers, not just proofs** (issue #3).  `_apply_parents` used to write
  "1 of 2 sub-items proven" for a heading with one `fixed` child and one `proven` child, which made an answer look like a
  gap - and for a heading with a regression among its children, "13 of 14 sub-items proven" left the regression out of
  the sentence entirely while the box beside it was unchecked.  It now writes "n of m sub-items answered" and names the
  classes in `COMPARISON_ORDER` (worst first): `2 of 2 sub-items answered (1 fixed, 1 proven)`,
  `0 of 2 sub-items answered (2 no verdict)`.  The all-proven case keeps the old wording, and the markdown export reuses
  the same reason string, which is what keeps criterion 7's "the document and the page agree" true.

## Submit

Give the hub *user, password, host/IP, test selection* and it deploys (`scripts/deploy.sh`),
arms, launches the suite (`scripts/lab-run.sh` - its hardcoded password lines become a parameter)
and collects the result into the store.  The submitted password is used once to plant a key;
after that, key auth.

Changed 2026-12-31 (issue #1, section 8): the fields are unchanged and so is the machinery, but the
form is no longer a page of its own.  It sits on a campaign page, which supplies the suite and the
side, and the job it creates is recorded against that campaign; `POST /submit` answers 410 with that
sentence rather than queueing a run that belongs to nothing.

### What a job id says (changed 2026-12-29)

Asked after reading the live queue: "as far as job identifiers, the timestamp is useful but program names and
version tested is friendlier". A queue of `job-20261229T175422Z` rows is a list nobody can tell apart, and a pair
queues two of them a second apart. So an id is now read in three parts:

```
job-20261229T175422Z-cosmic-settings-candidate-1.12.0-33991c1
    └── when ────────┘└─ program ───┘└─ side ─┘└─ version ─────┘
```

* **the timestamp stays first** - it is what orders the column and keeps two requests apart;
* **the program** is the package the suite's verdicts are a claim about (`hub/builds.py: subject_for`), not the
  directory name;
* **the side** is `baseline`/`candidate`, so the two halves of a pair say which is which instead of both reading
  `-other-side`;
* **the version** is the tail of the version *this hub declares for that box and side* - package version plus the
  commit that `apt-cache policy` embeds, because the epoch and release repeat what the box and timestamp already
  say. Per box, because the 24.04 and 26.04 lab machines are declared different builds;
* a reprovision job's id names the overlay it will create (`…-overlay-campaign-a`), since it changes the machine
  rather than running a suite.

Two rules keep that honest. **A slot is never filled with something nobody declared:** a side with no version on the
Settings page gets `no-version-declared` in its own id - the same fact the install step refuses on - rather than a
plausible build number. **Existing ids are never rewritten:** an identifier is a citation that job records, run
pages and notes already quote, so jobs submitted before this format keep their ids. Uniqueness moved into the store
(`Store.next_job_id`), because two submissions in the same second would otherwise overwrite each other's file; the
second gets a `-2`, which still says what the job is.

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

## Checklist coverage, rendered (wired 2026-12-28)

The project's contract is an upstream checklist - `pop-os/system76-power/TESTING.md` and
`pop-os/cosmic-settings/TESTING.md`, each a list of checkboxes - so a hub that reports "30 items passed" without
saying **which checkbox that answers** has thrown away the reason to run them. The hub therefore renders the
checklist itself, on `/coverage`:

* the item text comes from the project's own documents (`docs/cosmic-settings-checklist.md`'s item map, the
  `item -> test -> id` tables in `docs/checklist-coverage.md`), so the wording cannot drift from the prose;
* `checklists/<suite>.json` is the generated machine view - each item's **mode** (`automated`, `manual`,
  `user-stand-in`, `not-automated`), the bundle ids that carry its verdict, the test, and the *reason* for a
  decision. It is generated by `scripts/checklist_map.py` and reviewed; `--check` fails when it no longer matches
  the documents, and `tests/test_hub_checklist.py` pins the same thing from the other side;
* the mode decisions live in `checklists/decisions.json` with a date and an argument, because "finger/touchpad
  behaviour is manual" is a measurement about libinput's touch pipeline, not a preference, and the next reader is
  going to ask;
* every row's verdict comes from the store's item index, which comes from a collected bundle. Three absences are
  kept apart, because they are three facts: **no test covers this item**, **no verdict is recorded** (a test
  exists, nothing collected ran it), and **manual** (a person's entry, linked). None of them is rendered as a pass.

A run also records *which checklist revision* it is a claim against - the manifests' digest and each suite's item
count at the time (`meta.checklist`) - because "the Sound items pass" means different things in different months.

### The checklist is the contract; the dashboard is a summary (changed twice on 2026-12-29)

Two asks on the same day, in this order, and the second revised the first's implementation rather than its intent:

> *the primary view for the tests should be the checklist ... we want a user friendlier default primary view of
> results, more details should be accessible*

> *the dashboard is still cluttered, I just want the overall runs on the dashboard not a rundown of each checklist,
> we should need to click into that, there should just be a very brief summary of each run, start time, duration,
> and counts of test results for the checklist*

So the plain-words requirement moved off the dashboard and onto the page a reader goes to for it:

* **`/checklist` is a list of checklists - one row per suite** (name, its upstream document, checkboxes, with a
  verdict, passed, failed, no verdict, needs a person) - and not every checklist laid out end to end.  Asked a few
  minutes after the dashboard change, in the same direction: *the checklist page is too cluttered, that should be a
  list of checklists not all of the checklists laid out*.  Two suites at 36 and 35 items is 71 rows on one page.
* **`/checklist/<suite>`** is the readable rundown - one line per checkbox, grouped by section, in a plain
  sentence, with its state and a detail link - and **`/checklist/<suite>/<n>`** is one item's page: the checkbox's
  upstream wording, what our test does when the coverage is ours, the decision prose, what the item still
  needs, the verdicts recorded under each bundle id, and the evidence files.  A suite name that does not exist is
  answered with the names that do.  The harness's vocabulary (`added.sound_apps_streams_visible`, `sound.balance`)
  is absent from the summary pages; pins fail if an item id appears there.
* **`/` keeps the checklist's numbers and drops its sentences.**  One card per suite: checkboxes, with a verdict,
  passed, failed, no verdict, needs a person, no test yet, plus one line about how many items are paired on both
  builds.  The kinds of absence stay separate on purpose - "13 of 36 settled" hides whether the rest are unwritten
  tests, deliberate human checks, or runs nobody collected, and those need different work.
* **A run row on `/` is a brief summary**: the run verdict, when it started (linked to its page), how long the
  record says it took, what it counted for the **checklist**, what it counted for **pytest**, which side of the A/B
  pair it is, and proof links that appear only when the bundle is actually there.  `history` and the run page keep
  the wider columns - the selection expression and the hub's own source address - because those are facts about one
  run, not facts a person scanning twelve runs needs.
* **"Job window", not "test duration"** (measured against the deployed store): a run's `meta.json` carries
  `started` and `finished`, and those bracket the hub's own work - deploy to the box, arm it, wait for the session,
  run the selection, pull the bundle.  The bundle's `manifest.json` carries only `created`: no start, no end, no
  duration field.  So the hub states the job window and labels it, says `no end recorded, so no duration` when the
  end stamp is missing, and never derives a "test time" from when a file happened to be written.
* **Every item still carries `friendly`**, and every item covered by a test this project added (`added.*`) still
  carries `coverage_friendly` - what that test actually checks, including the half of the checkbox it does not
  settle.  `scripts/check_checklist_friendly.py` (in `hooks/pre-commit`) refuses an item with no such line, a line
  that is a fragment, the checkbox cell copied, or a line containing code identifiers, and an added test with no
  description.
* **A file in `checklists/` is a suite manifest or it is named in `NON_SUITES`.**  `decisions.json` and
  `beyond-checklist.json` are registries; treating them as suites made the hub print "this suite's manifest could
  not be read" about files that were never manifests - a false alarm about the hub's own files, on a page whose job
  is to report facts about the lab.  `scripts/check_checklist_friendly.py` skips the same names and a pin keeps the
  two lists identical.
* **The claims are now checked, offline and live**: `scripts/check_page_claims.py` holds each page to the sentences
  it is meant to carry - including "how it checks it" being on `/checklist/<suite>` and *not* on `/`, and the
  dashboard's count columns being there - and the deploy gate runs the same table against the running hub.

## The A/B pair: which build a run is a claim about (wired 2026-12-28)

A regression checklist is a comparison. "Passes" is meaningless until the same item has a verdict on the
**baseline build (A)** and the **build under test (B)**. So:

* the expected version and commit for each side are **declared per suite on the Settings page**
  (`targets.<suite>.<side>.{version,commit}`), and a box can override them in its own profile, because a 24.04
  machine and a 26.04 machine genuinely run different builds. `scope: "target"` keeps them on the hub: a box's own
  `config.json` must not read as the hub's belief about the box;
* **one declaration per suite and side, and it judges the subject package** - `cosmic-settings` for the settings
  suite, `system76-power` for the power suite. Its companions (`cosmic-settings-daemon`, `cosmic-panel`) are
  recorded beside the verdict and *not judged*, measured: on the lab box `cosmic-settings
  1.12.0~1798041764~24.04~93fdf5e` sits next to `cosmic-settings-daemon
  1.12.0~1797612346~24.04~966416c`, each stamped from its own build. Judging the daemon against the app's
  declaration would refuse a box that is exactly right, and a check that refuses correct runs is a check people
  stop believing;
* a submitted job names its side, and before anything is launched the worker asks the box itself
  (`apt-cache policy` for that suite's packages) and compares. `hub/builds.py` returns one of five verdicts and
  the run page says which in a full sentence: **matched**, **mismatched**, **not declared**, **not recorded**,
  **unverifiable**;
* on **mismatched** the job fails *before the box is armed* - no deploy, no settings push, no driver - and the
  record names both versions.  That refusal is unconditional: an earlier `force_build` escape hatch existed in the
  code with no form, page or document offering it, which is a door a reviewer reads as a guarantee and a lab uses
  to break one.  The sanctioned way to run a box that is on the wrong build is the box-switch tick, which moves the
  machine and records every step;
* a run on a side nobody **declared** still runs, and its verdicts are recorded as observations rather than sides.
  Refusing would throw away real measurements to tidy one column; what the hub will not do is file a measurement
  under a build it never confirmed;
* nothing is ever called matched on an absence: no declaration is `not declared`, a box that did not report the
  subject package is `not recorded`, a box that would not answer is `unverifiable`, and a declared commit inside a
  version string that carries no commit is `unverifiable`, not a pass;
* `/coverage` shows each item's newest verdict **on each side**, and counts `paired on both builds` separately
  from `candidate (B) only` / `baseline (A) only`. A one-sided item is a single observation, and the page says so;
* **a verdict joins a side only when the run that made it was verified to be on that side** (`build_verdict ==
  matched`).  A verdict from a run that never proved its build - recorded before the hub asked, on a side nobody
  declared, or on a box that would not answer `apt-cache policy` - is counted as `not attributed to a build` and its
  two side cells read `no verified build` rather than `none`.  Defaulting an unknown run to the candidate side would
  turn one unverified observation into a claim about the build under test, which is the one thing this page must not
  do.

### One sentence for what a run proved about its build (changed 2026-12-31)

Those five words used to have three different wordings on three surfaces - the run page's banner, the campaign page's
bare word, and the export's version cell - and the campaign page printed `matched` with no explanation.  They now have
one wording, `hub.builds.BUILD_SENTENCE` behind `build_claim()`, quoted by the run page, the campaign page's side facts,
the campaign export's side row and a bundle's own export header.  It prints as `<code>`, never in a badge: the glossary's
words are verdicts, absences, comparisons, campaign states and sessions, and a claim about a package is none of those,
so badging it would both add six words to criterion 9's vocabulary and let a reader weigh "this box ran a different
build" like a test result.  The glossary defines the five in their own section, apart from the badge table, and says why.

Two consequences worth their pins:

* **a measured side that never established its build is stated, not hidden.**  A campaign whose candidate ran some other
  build still prints that run's verdicts - they are real readings of a real box - but the campaign is `draft`, its note
  names the run, and both the page and the export say the counts are not a release answer.  Choosing a baseline is a
  person's decision, so `choose_baseline` refuses such a run; a candidate arrives on its own when a PR is updated, and
  criterion 10 wants it in the same campaign, so the refusal there would lose evidence instead of a claim.
* **the commit tail and the build check are different claims.**  A version string with no commit tail says the commit
  was never checked; a side declared and matched by version says the build was proved.  The old export text called both
  "the build is not proved", which argued with the verdict beside it.

### Where a version comes from (criterion 11, wired 2026-12-31)

`hub/archives.py` reads the two versions a campaign is about out of the vendor's own public indexes: the candidate's
from `staging/<branch>/dists/<codename>/main/binary-amd64/Packages.gz`, the baseline's from the same path under
`release/`.  Nothing is typed, and no box is dialled to answer: the release comes from the box's own recorded
`machine.os`, and the branch's `dists/` listing has to agree - a 26.04 build measured against a 24.04 baseline is not a
comparison.  Freshness is declared per archive (a staging branch is rebuilt when the branch moves: an hour; the release
archive moves slowly: a day), and a failed refetch returns the cached answer **with its age and a warning** rather than
as a fresh fact.  Failure is one of four sentences - no directory for the branch (staging branches age out; that is
normal), published for another release, no stanza for the judged package, archive unreachable.

The flow is one field and one extra step on the create form.  The field points at a **box** - never a release, never a
version, because the release is something that hub already asked that machine; the step is a confirmation page showing
both versions with their commit tails, how old the answer is, and the failure sentence for anything that could not be
read, with the page stating that nothing has been stored and no box contacted.  Starting anyway is allowed - creating a
campaign runs nothing, and a branch whose build has aged out is still that branch's campaign.  A campaign opened without
a box has no archive answer, and its page says so beside the sentence naming what its runs will be judged against
instead.  No campaign page fetches: resolution happens when the campaign is named, and a view prints what is stored.  A
page that refreshed the archive would make a page load depend on the vendor's uptime and would quietly change what a
stored campaign meant between two views of it.

The version then travels.  It goes onto the job (`expected`, `expected_from`), into the job's own id, and into the build
check, which prefers it over the Settings declaration - the campaign's answer is the one a person read before starting
the run.  The run's build block records which of the two was used and the run page prints that sentence, because
`matched` and `mismatched` are claims about a promise and the reader has to know whose promise broke: the branch
published something else, or a number on the Settings page went stale.

That resolution is now the *only* one, and the install ladder is inside its scope rather than outside it.  Until
2027-01-01 the ladder sat outside deliberately - it installed a declared `.deb` or a declared branch, and a version read
out of an index was neither, so an archive answer was enforced as a check and never as an apt command.  Measured on the
live hub, that split made an archives-resolved campaign unable to pass its own box-switch: the job asked the box to
install `1.12.0~1798041764~24.04~93fdf5e` (the Settings page's number) while the same job was judged against
`1.12.0~1798480931~24.04~1a796a7` (the campaign's archive answer), so the box came back - correctly - as not running the
build it had been asked to compare, and the after-switch re-check used the Settings number again.  Now the same pair of
values is handed to the install and to the re-check, and the switch record carries `expected_from` like the build check
does.  This does not mean the hub invents a package to install: `scripts/switch_build.sh` reads the archives itself
before touching apt and exits 12 when the version is not there, so an archive-read version is still verified by the
machine that has to install it.

One job that could not start must be recorded as a failure, not as a finish.  Measured in the same record: after the
switch failed, the worker stored `state="failed"` with the two versions and the remedy, and the queue loop then wrote
`state="done"` with the fragment "build switch failed" on top of it - so the queue showed a completed job, the job page
quoted no reason, and the campaign page showed no attempt.  `hub.serve.record_job_outcome` is now the one place that
decides that state: an error with no collected bundle is `failed` and keeps the detailed note, and a run that came back
with a problem is `done` with the problem named in its sentence.  Pinned in `tests/test_job_outcome.py`, which also
drives `worker_loop` itself so the rule cannot be inlined away.

The fetch seam is `hub.archives.GETTER`, a module attribute in the module that owns fetching, not a knob on the server.
That placement is measured rather than styled: while the seam was a server-level value that each caller had to remember
to pass, a pin that called a resolve without it dialled the vendor while claiming to be offline.  A fallback that is
correct-by-default is the only kind a test suite can rely on.  The fetched lists are kept under the store
(`cache/archives`) and the freshness windows decide what is re-read, with one exception: an explicit re-read bypasses
the cache, because answering someone with the answer they already have is not what they asked for.  `dists/` is still
asked each time, since which releases a branch publishes is exactly the thing that changes.

An unmeasured side names the build it is waiting for, on the page and in the export: "not measured" says something is
missing, the version says what would count.  A side the archives could not answer promises nothing, and says which of
the four failures left it that way.

### A collected run joins the campaign that asked for it (measured 2027-01-02)

The campaign for `testing-cosmic-settings-pr2333` had six jobs against the 24.04 box and `candidate_runs: 0`.  That
was not the lab failing to produce a run: the hub's own collect path writes `meta["campaign"]` on the run and never
hands the run to the campaign.  `hub.campaigns.add_candidate` - the function that appends to `candidate_runs`, which
**is** the campaign's candidate side - had no caller, while its sibling `choose_baseline` was wired to two routes.
The consequence reached three criteria at once, because all three read that side: `compare_runs` could only answer
"both sides need a bundle with a manifest" (criterion 5), a newer candidate could never supersede the one that found
the regression (criterion 10), and `manual.recordable` refused a hand verdict with "this campaign has no run on that
side yet" - which is how the manual-session workflow came to look "code-only, never exercised" for two weeks.  Each
of those criteria had been pinned against a campaign populated by hand in the fixture, which is exactly the kind of
pin that cannot notice a missing caller.

`worker.join_campaign` is now called from the collect tail and from the recovery path, and its answer is stored on
the run as `campaign_join`, which the run page prints - a run that joined nothing has to be able to say why.  The
baseline is deliberately **not** auto-filled: which run is the baseline is a person's choice on the campaign page, and
`choose_baseline` refuses runs measured against a different checklist revision for exactly that reason, so having the
hub take "whichever run arrived first with `side=baseline`" would make that choice for them.  A candidate run of the
wrong suite, or one whose bundle never arrived here, is refused by the campaign's own sentence, unrewritten.

The **order** matters more than the call: `campaigns.add_candidate` asks the store what the run is (`run_brief` reads
`meta.json`), so a join attempted before the record is saved is refused with "that run tested no suite, and this
campaign is about cosmic-settings" - a sentence that is false of the run in front of it.  `worker.store_run_and_join`
saves the record, joins, and saves again with the answer.  That ordering is pinned, because the first version of this
fix joined first and no pin noticed: the fixture had already saved the record, so those pins were answering about a
record the collect path never builds.  Same blind spot as the missing caller, one level down, and worth writing down -
a fixture that sets up the state a path is supposed to produce hides exactly the defect that path has.

Pinned in `tests/test_campaign_join.py`: 32 pins in that family now.  Seventeen came with the join and its ordering (the
`tests/test_hub_config.py` precedent for the four that can only be driven by reading the call sites, since the rest need
a box); nine came with the recovered-run rule below; six came with the failed-collection rule after that.  Each group
fails against the tree before its own change, and the refusals carry controls so they cannot pass for the wrong reason.

### What a recovered run can and cannot claim about its build

`recover_run` pulls a bundle the dead worker's suite finished writing.  Until now the recovered record carried version
output and no verdict, so the campaign page could see which build the run was *asked* to be about and not what the box
answered.  It now runs the same comparison the normal collect runs, from the `apt-cache policy` answer the recovery
itself pulled (`worker.recovered_build`), and it also records the checklist revision — without which the campaign
refuses the run as a baseline, correctly, and the run is only history.

The difference is kept visible rather than smoothed over.  A normal run's build answer is a **preflight**: the box was
asked before the suite started, so `matched` supports "these verdicts were measured on this build".  A recovered run's
answer is read when the bundle is pulled, which can be hours later and after any number of installs, so the same word
supports only "this box reports this version now".  Three places say so, in one shared wording:

* the run page prints "This build answer was read after the run, when the bundle was recovered… it does not say what
  this run was measured on";
* the campaign page and the campaign export print the side's build claim with "(read after the run, when the bundle was
  recovered)";
* `choose_baseline` **refuses** such a run — an unqualified `matched` cannot make a side of a comparison, because the
  one thing a side has to establish is which build it was measured on — and `campaign_comparison` lists that side in
  `unverified_builds`, so the campaign's state says its counts are not a release answer.

The asymmetry is deliberate and pinned: a recovered run **does** join the campaign as a candidate (its verdicts are
real evidence about that box, and criterion 10 keeps earlier runs visible) while it **cannot** become the baseline.
Nine pins in `tests/test_campaign_join.py` hold that, including the controls — a run whose build was answered *before*
it ran is accepted as a baseline and leaves the campaign settled — so the refusals cannot quietly become vacuous.


### A manual session is opened on a build, not on a hope (measured 2027-01-02)

Section 5.4.3 asks hand verdicts to carry "package-version attribution identical to automated verdicts".  The
attribution *looked* identical - a session is stored under its run, and inherits that run's host, run id, package
version and checklist digest - and it was not.  An automated verdict's build answer is **read from the box before the
suite is armed**, which is what makes it a claim about that build; `campaign_comparison` then refuses to treat a side
as a release answer when that answer is missing (`build_unsettled`).  A manual session had no such reading step: it
inherited a build answer that a job had established at some earlier moment.

The two are not the same moment.  Between a run and a session a lab box gets a box-switch, a re-image, or a hand
`apt-get install` - all of them ordinary in this lab, and all of them recorded as jobs on other campaigns.  A session
opened after one of those files its verdicts under a build the box was never on, in the comparison table, in the
export, and in the counts, with nothing anywhere saying so.

So `sessions.start` now asks the box what it is running, at the moment the session opens, and compares that with the
version the side's run measured:

* no box answer at all is a refusal, not a blank field - a caller that forgot to ask would otherwise open sessions
  that look attributed (`the box's current build was never read`);
* a box on another build is refused in words naming **both** versions and the run that measured the other one, with
  the two moves that would work beside it: put the box back on the side you are checking, or start a run and a session
  for the build the box is actually on;
* a side whose run never recorded a version is refused by that name, because it is a hole in this hub's own record,
  not a box that will not answer;
* a box that will not answer can be chosen past with an explicit tick on the campaign page - the person at the box
  sometimes needs the verdicts filed now - and then the session is *not attributed*: `build_read: false` on the
  session, a line in its own event log, a banner on the session page naming the version that was never confirmed, and
  the campaign's honesty table (`unverified_builds`) carrying the session by id with the sentence "recorded without
  this hub reading the build the box was on", which puts the campaign in the same state as a run that never proved its
  build: `draft`, whose docstring reason is the same open - the side is not resolved.

`worker.session_build` is the reading step: one `apt-cache policy` for the packages this suite is a claim about,
read-only, no root, the same command a run's build block is made of, and the same rule as `parse_branch_probe` - a key
the box did not answer is not read as a "no", because a probe that failed halfway and a box without the package are
different facts.

**What is not claimed here.** The gate's shape is pinned offline with fixture box answers, and no live campaign in this
lab currently has a measured side - the live campaign's baseline still reads `source: requested` and its candidate side
is empty - so the gate has never yet refused a real session, and no real box has yet answered it.  That measurement
happens when a side gets a run and someone opens a session on it.

Pinned in `tests/test_session_build_gate.py`: 19 pins; all 19 fail against the tree before this change (14 of them
because `sessions.start` did not accept a box answer at all, which is the capability being absent, not a wording
difference).  The controls are pinned beside the refusals: a box on the side's own build still opens, an attributed
session is *not* put in the honesty table, and the unattributed tick does not let a *mismatched* build through.


### A campaign can rebuild its failures from its own job records (measured 2027-01-02)

Wiring `record_failure` fixed the future and left the past: the hub had already run six jobs for the lab's campaign and
every one of them ended before the deploy, so the campaign still reads `failed_runs: 0` beside four `failed` jobs, one
`abandoned` one, and one `done` job whose `run_id` is `null` and whose note says "build switch failed".  The page's new
failure banner, its "waiting on a retry or a decision" note and its `error` state were correct and unreachable, for the
same reason as before - the fact was never written down.

The job records are the only remaining witness, so `campaigns.missing_failures` asks them the question ("which of this
campaign's jobs ended with no run and are not in this record?") and `backfill_failures` writes the answer, under four
limits, each of them pinned:

* a job that produced a run is **not** a failure - it has a run to join, whatever its state says;
* a job that has not ended (`queued`, `running`) is not a failure either - that is a run still coming;
* the test is the **run**, not the word in the state column.  That `done` job with no run under it is the shape
  `record_job_outcome`'s predecessor produced, before this repo fixed it on 2027-01-01, and a repair that trusted
  vocabulary rather than facts would leave the campaign waiting on a run nobody will start;
* a failure the live path already recorded is not added twice, and the repair is safe to press twice.
* every row it writes carries `rebuilt`, in words - "written into this campaign on this date from the job record,
  because the hub that ran the job did not yet tell campaigns about failed collections" - printed beside the failure on
  the campaign page, and the reason is the job's own `note` plus its own state, never an explanation of our own.

It is offered, not performed: the campaign page shows the offer only while `missing_failures` is non-empty, because
adding rows to a record is a change and a page load is a reading.  After it, that campaign reads as what it was -
a campaign that failed five times and is waiting on a retry or a decision.

Pinned in `tests/test_campaign_join.py`: 8 pins in `TestACampaignCanRebuildItsFailuresFromItsJobs`; the 6 that need the
record layer fail with it reverted, and the two about jobs still in flight pass either way because they hold the rule
that a run which has not finished is not a failure.  The control is the campaign with no such jobs: nothing is added,
and its failure list stays empty - the pin that stops the rest from passing because a repair became a fabrication.


### A campaign holds its failed collections (measured 2027-01-02)

`campaigns.record_failure` — the function that puts a failed collection into the campaign, which section 5.3 asks for
("a failed collection used to be a row in a job table the reviewer had to go and triage somewhere else") — had no
caller in the product either.  Measured on the live hub: six jobs for `testing-cosmic-settings-pr2333`, four of them
`failed`, and `failed_runs: 0`.  So three things that all read that field were unreachable at once: the campaign page's
"N run(s) on this campaign failed to collect" banner, its "waiting on a retry or a decision" note, and the `error`
state the campaigns home sorts to the top.  **A campaign that had been failing six times rendered exactly like a
campaign nobody had ever started a run for.**

`serve.record_campaign_failure` is now called from both places that decide a job is over without a bundle: the
normal outcome writer's no-bundle branch, and the worker's own `except` path — a crash in the hub's code is also a run
that is not coming, and the campaign is where a person would learn that.  A job belonging to no campaign records
nothing there, which is correct: that absence lives on the job.

The **decision** half of "waiting on a retry or a decision" had no control at all.  `clear_failure` existed with no
caller, so a campaign whose box has been retired — where no superseding run will ever arrive — was held in `error`
forever, and `error` is the state the campaigns home puts first.  The campaign page's failure table now has a
"Clear this failure" action posting to `/campaigns/<id>/clear-failure`, and the campaign's event log records that a
person ended it rather than a run, because that difference is the whole claim being made.  Clearing says nothing about
the box: it is not a verdict, and the page says so beside the button.

Three list-building and event-writing duplicates in that area are now one function, `supersede_failures`, which names
what ended the failure ("a later run on that box" / "a decision on this page, not by a later run").  They had drifted:
one copy wrote the superseding event, the other did not.

Pinned in `tests/test_campaign_join.py`: 32 pins, of which 6 hold this and 5 fail with the wiring reverted.  The sixth
(job with no campaign → no campaign failure, job still `failed`) passes either way **on purpose**: it is the control
that keeps the other five from passing because a refusal became unconditional.


### Closing a gap: the hub may move the box, when the submitter says so

An item with a verdict on one side only needs a run on the other build, which usually means installing a
different package version. That is now an explicit, recorded step rather than something a person does in a
terminal and forgets to mention:

* the submit form has a **box-switch** tick. Unticked (the default) nothing is installed and a mismatched job is
  refused; ticked, the hub runs `scripts/switch_build.sh` on the box - which checks the archives *first*,
  installs with `apt-get install --allow-downgrades <pkg>=<the version this run is a claim about>`, and then
  re-reads the box's own `apt-cache policy` answer as the proof - reboots through `scripts/reboot_box.sh`, and waits
  with `scripts/wait_for_session.sh` before launching anything;
* every exit code means one thing (`12` the archive does not carry that version, `13` apt refused, `14` apt said
  success and the box still reports something else), and the job record keeps the command, the tail, the version
  answers and the reboot/session steps. A version that has left the archive stops the pair with that sentence: an
  A side nobody can install is a fact about the lab, not a failed test;
* a **pair** submission runs one side and then queues the other as a **second job** (`parent_job` links them),
  rather than one long job: two bundles, two checklist claims, two recovery points, and the one-suite-per-box gate
  keeps them off each other's desktop. A side is only queued when the first run actually produced a bundle;
* the run record keeps `left_on` - which side the box's *own* answer says it is on after the run - and the run
  page states it, because a pair job leaves the machine on a different build and the next submission is measured
  against whatever is actually installed. If the two sides were declared identically, `which_side` returns "cannot
  be said", which is a settings fault and is shown as one.

`hub/worker.py` never guesses a build to install: the version always comes from the declaration, the sudo
password goes to the box over ssh stdin (never its command line), and `scripts/switch_build.sh` refuses to run on
a machine with a `192.168.*` address, the same guard `reboot_box.sh` carries.

The submit form does not offer a **fresh overlay** tick, and never did honestly: an earlier version of the page
offered one and no code path honoured it, which is the kind of control that teaches people to distrust the page.
What the hub does instead is *ask the box*: the deployed tree's `harness/provision/immutable.py` reads a box's
mount, kernel command line and its own `immutable` CLI, and `probes/provisioning_state.py --json` prints the
answer. The hub stores that answer per box (dated), and only when it says *this box offers a reprovision* does
`/box/<host>` put the control there. `harness/provision` also builds the commands, reading each verb's `--help`
off the box: the installed CLI on `10.17.90.120` is 0.1.0 and takes `create NAME [FROM]`, while the lab's
reference man page describes 0.5.0's `create NAME --from SOURCE`, so grammar is parsed rather than remembered.

**Today only the lab boxes that were set up that way run the scheme, and that is the reason for the design.** The
hub never assumes an image layout: a plain install is classified `plain` and gets no overlay control at all, a box
with the tool but not the scheme is `tool-without-overlay`, and a box the hub has never asked is offered nothing.
So when another machine adopts the immutable overlay scheme, nothing in this project changes - the next question
the hub asks it returns an overlay root and the verbs, and the control appears on that box's page. The same rule
that keeps the harness portable across Pop!_OS releases is what keeps this feature from becoming a second,
private lab.

A reprovision job (`kind: reprovision`) is refused before it opens a connection unless: the address is a lab box,
the hub is idle (it reboots the machine the next run would use), the plan is one the hub names, the stored record
says the box offered the action, and the person typed the overlay name back. The box's planner adds the refusals
that only it can know - freshening the overlay the box is standing in, or an unnamed source, which this CLI takes
from the **running** overlay. Then each verb runs as its own recorded step, the box is rebooted, the session is
waited for, and the box is **asked again**: the job's result is the overlay and root subvolume the box reported
afterwards, never an exit code, because `immutable switch` returns 0 whether or not the next boot obeys it. The
Jobs row shows `before_subvolid → after_subvolid`; an unchanged id means the box was freshened onto itself.

Every collected run also records the machine it came from (`meta["provisioning"]`: scheme, overlay, root
subvolume and id, CLI version), and the run page compares that with the previous run on the same box. The
comparison has a trap in it that only the subvolume id catches: `immutable reset` re-snapshots the **same overlay
name** as a new subvolume, so two runs "in `@overlay-test`" can be a box that was wiped in between.

### A side can be a branch, and then the box reports the version (wired 2026-12-29)

Asked for the ability to name a side by branch instead of by a remembered version: *"we need to be able to specify
the branch to test and it can check versions from that. Before running tests it should full-upgrade and reboot the
target system then it can sudo apt-manage add -y popdev:<branch> to add the version to test to repos then apt policy
can show both the release version and the version to test."*  And the correction that made the sequence work:
*"after apt-manage it needs to apt update to pull the new packages."*

Everything about the mechanism was read off the lab box and the tool installed on it, not from documentation:

* **the box is asked before it is changed** (wired 2027-01-02, after the issue #11 audit found the call unwired).  The
  same script has a read-only first step, `apt_branch.sh probe`, and `enable_branch` now runs it before the
  `full-upgrade` rung that reboots the machine: is `apt-manage` installed, does that build know `popdev:`, does its
  `add` take the terse flag, which branch sources and pins are already configured, and does the declared branch's
  archive publish this box's release.  Three refusals come out of that answer with nothing changed on the box - no
  `apt-manage` (rc 13, quoting `builds.branch_hint`'s lines and the box's own release), no archive for this release
  (rc 12, "ask for this side as a version instead"), and no `apt_branch.sh` on the box at all (rc 127, a deploy fact).
  The step list marks the probe `read_only: true`, because a page that prints "probe", "full-upgrade", "branch install"
  alike teaches a reader that asking is a mutation;

* `apt-manage` is `repolib` 2.2.2 (`python3-repolib`), and `popdev:<branch>` is its own shortcut: URI
  `http://apt.pop-os.org/staging/<branch>`, Suites = the box's codename (`resolute` on the 26.04 box), Components
  `main`, and it writes a pin file `/etc/apt/preferences.d/pop-os-staging-<branch>` with `Pin-Priority: 1002` for
  `o=pop-os-staging-<branch>`, registering the source as `popdev-<branch>`;
* `-y` on `add` is repolib's **terse** flag (skip the "here is what you are about to add" prompt) and on `remove`
  it is `--assume-yes` - the same letter, two different flags, which is why the verb grammar was read from
  `apt-manage add --help` on the box rather than assumed;
* the priority arithmetic is the reason the order matters.  Measured with apt pointed at a scratch lists directory
  (no root, nothing on the box changed): the release archive's entry sits at **1001** - a pin, not apt's default -
  and a staging branch unpinned is **500**, so `apt-manage`'s 1002 pin is exactly what makes the branch build the
  candidate.  The same answer, in one table:

  ```
   *** 1.12.0~1798041764~26.04~93fdf5e 1001     <- installed, from http://apt.pop-os.org/release
         1001 http://apt.pop-os.org/release resolute/main amd64 Packages
      1.12.0~1798469446~26.04~081599f 500       <- the branch's build, unpinned
         500 http://apt.pop-os.org/staging/testing-cosmic-settings-pr2378 resolute/main amd64 Packages
  ```

  Those bytes are kept as `tests/fixtures/apt_policy_two_origins.txt`, and `parse_apt_policy` now keeps the whole
  version table with each row's origins, because "which archive offered this version" is the question a branch run
  turns on;
* a branch's existence is askable read-only: `http://apt.pop-os.org/staging/` publishes 278 branch names, and
  `.../staging/<branch>/dists/<codename>/Release` answers 200 for a real one (measured:
  `testing-cosmic-settings-pr2378` → 200, publishing `cosmic-settings 1.12.0~1798469446~26.04~081599f`).  Those 278
  names use letters, digits, dots and dashes only, which is what the settings field accepts, and a name carrying the
  `popdev:` prefix is refused because the hub adds it - storing it would ask for `/staging/popdev:foo`.

So `targets.<suite>.<side>.branch` names a side, and the sequence `scripts/apt_branch.sh` runs on the box is the
asked-for order: **full-upgrade and reboot first** (a branch is pinned above the release archive, so upgrading
afterwards would take branch builds of the whole machine), then `apt-manage add -y popdev:<branch>`, then
**`apt-get update`** - without which the policy answer still shows one version and the branch looks empty - then the
version is read from the box's own `apt-cache policy` answer and that exact version is installed.  A declared
version still wins over a declared branch on the same side, because a version is a claim about one build.

Nothing fills a slot the box has not answered.  A branch the box has never read is reported `unverifiable` with the
archives it *does* list, which keeps "source added, lists not read" a different fact from "branch exists but does not
build this package" (exit 15).  A box with no `apt-manage` (exit 10) or with a repolib too old to know `popdev:`
(exit 11) is refused rather than having a deb line written by hand, and a job with no password stops before any
step, because every rung here is privileged.  And a job id for a branch side says `…-branch-<name>`, never a version
the hub guessed.

Two things about this path were measured on 2027-01-02 by trying to use it, and both are the kind you only find by
reaching the mutating half:

* **A version read out of the vendor's archive index is not automatically installable on a box.**  The campaign for
  `testing-cosmic-settings-pr2333` resolved candidate `1.12.0~1798480931~24.04~1a796a7` from the archives over https,
  and `scripts/switch_build.sh` on the 24.04 box answered `NOT-AVAILABLE … This box's archives carry:
  1.12.0~1798041764~24.04~93fdf5e` - rc 12, nothing installed, exactly the designed refusal.  The box had no staging
  source configured at all (`apt_branch.sh probe`: `SOURCE none`, `PIN none`), so the build the campaign named was
  publishable but unreachable from that machine.  Registering the branch (`apt_branch.sh add <branch>`) is what closes
  the gap, and it is a decision the hub does not make silently: the campaign's expectation carries the version and
  commit it read, not the branch that build came from, so today the branch has to be registered by a person or by a
  job that declares the side by branch.  Whether a campaign should carry its branch and be allowed to register it is
  an open question, not a settled one.

  Registering it by hand was then measured on 2027-01-02, with the fixed script: the box took the source, `apt-get
  update` read the branch, and its own `apt-cache policy` answer put the candidate at pin 1002 over the release
  archive's 1001.  The next campaign job installed it - 17.0 MB fetched, `dpkg` configured
  `1.12.0~1798480931~24.04~1a796a7` at 00:18:02Z, the box's own re-read agreeing - and the staging branch turned out to
  carry `cosmic-settings` only, which the build check recorded as it always does: the daemon's version printed as
  context, not judged, because the campaign's claim is about the subject package.
* **`as_root` in `apt_branch.sh` ate the first word of every command it ran.**  `as_root apt-manage add -y popdev:…`
  printed `CMD apt-manage: add -y …` and then executed `add` - `add: command not found`, rc 127 - and `apt-get update`,
  the install and the remove were broken identically, because the helper took its first argument as a label for the
  line it prints.  No privileged rung of the branch path had ever run end to end.  It survived because every pin of
  this script drove `probe`, which is read-only and never calls the helper: a module whose tests exercise only the
  half that reads is as dangerous as one with no tests, because it looks covered.  `TestThePrivilegedRungsActuallyRun
  TheirCommands` now runs the script with `apt-manage`, `apt-get` and `sudo` replaced by recorder stubs on `PATH` and
  asserts the argv each would receive - and fails against the old script with the box's own message.

The same evening found the same shape of bug in three files at once.  `apt_branch.sh`, `switch_build.sh` and
`restart_effect.sh` each open their privileged work the same way - probe `sudo -n true`, and if that fails, take the
passphrase from stdin - and then asked **how long the sudo array was**, comparing it to three, when `SUDO=(sudo -S -p
'')` is four elements (`sudo`, `-S`, `-p`, the empty prompt).  In `apt_branch.sh` the branch that reads the passphrase
never ran, so adding a staging branch answered `REFUSED: sudo needs a password and none arrived on stdin` to a command
that had the passphrase on stdin.  In the other two the "needs a password" refusal was unreachable code, and the
privileged call went out with an empty line piped at `sudo -S`.  `restart_effect.sh` had one more: in the passwordless
branch it ran `systemctl restart <unit>` with no `sudo` at all, which is not a thing systemd allows for a system unit.
All three now set a `NEEDS_PASSWORD` flag from the probe, consult that instead of counting, and send every privileged
call through `"${SUDO[@]}"`.  `TestThePasswordLadderIsTheSameShapeInEveryBoxScript` pins the shape across the three
files deliberately: the defect was in the copying, so the check is about the copies.  And `TestTheInstallLadderRuns`
drives `switch_build.sh`'s install against recorder stubs for `apt-cache`, `apt-get` and `sudo`, asserting the argv apt
receives, that the passphrase handed over on stdin is the one that authenticates, that a build this box cannot obtain
is refused before anything changes (rc 12, and no apt call at all), and that an unauthenticated install stops with the
designed sentence rather than reaching apt.

### What has to restart, and what proves it (wired 2026-12-29)

Asked to make the hub aware of *"what programs need a reboot after install to be available and which don't"*.  It
used to reboot after every build switch - safe, slow, and silent about why, which teaches a reader that the reboot is
what made a run valid.  The classes, all measured on the lab boxes on 2026-12-29:

| package | class | how that was read |
|---|---|---|
| `cosmic-settings` | `launch` | `dpkg -L` ships **no** unit; the harness opens the window, so the next exec is the new binary |
| `cosmic-settings-daemon` | `session` | ships only `/usr/bin/cosmic-settings-daemon` - no unit, no D-Bus activation file - so the session owns it |
| `cosmic-settings-defaults` | `none` | data on disk, no running code of its own |
| `system76-power` | `service` | ships `com.system76.PowerDaemon.service`, and its `postinst` calls `deb-systemd-invoke` on it |
| kernel / nvidia / firmware | `reboot` | loaded at boot; no unit restart reaches them |
| anything else | `reboot`, flagged unmeasured | assuming "no restart" is the failure that measures the old binary and files it under the new one |

`needrestart`, Ubuntu's own tool for this question, is **not installed** on either lab box, so the questions are
asked of the packages and `/proc` directly (`scripts/restart_effect.sh probe|witness|apply`).

The class is only a plan; the **witness** is what a run may claim.  After the install the hub compares the running
instance's start time with the moment the install finished - `systemctl show -p MainPID` then `stat -c %Y /proc/<pid>`
(measured: pid 1245, `started=1798494288`), since `ExecMainStartTimestamp` prints
`Mon 2026-12-28 14:44:48 MST` and `date -d` refuses the bare timezone.  A file's mtime is never the witness:
measured, `/usr/bin/cosmic-settings` carries a December 23 mtime for a package built later, because dpkg preserves
the tarball's timestamps.  The script's exit code and the hub's own reading of the same timestamps must **agree**;
if they do not, the job stops with both notes rather than picking the friendlier one.  A session class reboots the
box in this lab, and the page says why: restarting a COSMIC session over ssh is not something this project has
measured a safe way to do.

That reboot has a consequence the lab has to meet halfway, measured 2027-01-01 on the 24.04 box: after the reboot the
box's own `loginctl list-sessions` showed `cosmic-greeter` holding `seat0` and the test user present only as an ssh
login, so there was no desktop session to witness and `wait_for_session.sh` timed out.  The hub now stops there,
records the box's session list as its own step, and says which situation this is - greeter (log in, or give the test
user autologin), desktop-not-yet-up (wait, do not re-install), or nobody logged in at all - instead of going on to a
witness that can only report the same fact as a missing start time.

Arming the box is what answers that, and it was re-measured on 2027-01-02: after `scripts/arm_gui_session.sh` enabled
autologin and linger, the same reboot's session step came back `READY: session usable` with
`socket: wayland-1 (created 2027-01-01 17:18:37)` and `compositor: cosmic-comp pid 1646` - the box was back in a
graphical session about 17 seconds after it was reachable again, with nobody at the machine.

That same job - the first one ever to install a campaign build - found a defect in the witness judgement, and it is the
same shape as the ones above.  The box had been rebooted 20 seconds earlier, so nothing of either package had started
yet, and `restart_effect.sh` said so in as many words, twice, and exited 0:

    WITNESS pkg=cosmic-settings version=1.12.0~1798480931~24.04~1a796a7
      NO-INSTANCE pkg=cosmic-settings: nothing of this package is running on this box

The hub's own reading of that witness answered "a session is required and this box gave no start time for the running
instance", twice, and the job recorded `build switch failed` over an install that had worked.  Two mistakes in one
loop: it asked **every** package in the witness for a start time, when the plan's restart verb is deliberately the
maximum over the set - so `cosmic-settings`, whose entire class is "the next launch is the binary on disk", was being
asked for a resident instance it is not supposed to have; and it read "the box looked and found nothing" as "the box
never answered", the same conflation this project keeps apart everywhere else.  The script's own comment says an absent
instance "leaves the claim to the plan that knows the package"; the judge that knew it ignored that.  `witness_ok` now
judges each package by its own class, accepts an explicit absence for the classes where nothing has to be resident,
still refuses it for a `service`-class unit that should be serving, still refuses a package the witness named but never
answered about, and says in the note that an accepted absence "is not a timestamp".  The `IN-EFFECT` lines carry
`started=` now, because the hub re-reads the witness in order to check numbers, and a line that states the conclusion
without the number behind it hands over nothing to check.

Both new scripts are held to the parsers that read them by `scripts/check_probe_protocol.py` (in `hooks/pre-commit`),
which also flags the shell quoting that `bash -n` cannot see - an escaped apostrophe inside single quotes, or a
single-quoted word spanning lines.  The first real instance of that defect was in `apt_branch.sh probe` itself: an
echoed word containing `\'` silently turned the next four lines into a string, the script exited 0, and two probe
keys vanished; a hub page would have printed their absence as a fact about the box.


### A run that named no bundle is a refusal, and it keeps what it learned (measured 2027-01-02)

The campaign job that finally put the candidate build on the 24.04 box failed twice over, and the second failure was
the hub's own doing.  The driver ran and named no new bundle, so `run_id` came back empty; the collect tail went
straight on to write `versions.txt`, into a run directory that only `save_run` creates, and under a fallback name
(`unidentified`) that was not the one the record itself would use (the job id).  `Path.write_text` raised
`FileNotFoundError`, the exception left `process_job` before anything had been stored, and what that run had gathered -
the deploy step, the driver's streaming output, the box's version answers, its machine facts - was discarded with it.
The job's recorded reason became:

    FileNotFoundError: [Errno 2] No such file or directory: '…/runs/10.17.90.120/unidentified/versions.txt'

which describes the hub's file handling and not the lab, while the sentence a person could act on - *the driver named
no new bundle* - had been written one line earlier in `process_job` and was thrown away along with everything else.
Two rules that already existed did not cover this shape: the queue calls a job `failed` when it has an `error` **and**
no run, and a job that gathered nothing usually has no `error` at all, so it would have been written `done`.

Three rules hold the shape now.  `Store.save_run_text` writes a run's verbatim files inside the directory that holds
its record, making that directory when needed, and a run's record and its files share one fallback identity rather than
two.  A run-kind job with no bundle is `failed` whether or not anyone wrote an `error` string, and the reason shown is
the worker's own sentence from the meta it returned.  What a bundle-less job did learn stays on the **job** - a run is
a bundle, and a history that counts a launch-that-never-happened as a run miscounts the lab - and the queue row prints
the driver's last line beside the recover control, because the state word alone answers nothing.

A `reprovision` job is kept out of those two rules by its `kind`, and pinned in both directions: a finished plan must
not be relabelled `failed` for having produced no bundle, and it must not lose its own sentence ("reprovisioned
10.17.90.120: now running overlay `@base`") to a rewritten `status None`.

The queue's own `except` branch - the thing that wrote that record - was wrong in the same way, and is now a function
of its own, `record_crash_outcome`.  It used to write two fields (`state`, `error`) and skip the rest: no `finished`,
so a dead job sorts in with live work; no `note`, so the row has nothing to say; and the reason quoted the hub's file
handling.  It now writes a lab sentence ("the hub stopped part-way through this job… this row is not a verdict about
the box"), keeps the type and message for whoever debugs the hub, and stores the traceback in the job's own JSON -
`0600`, never rendered on a page - with the submitted passphrase cut out of it by the same redaction every other kept
log goes through.  Both outcome writers now also drop the passphrase, because the decision that a job is over and the
cleanup of its secret should not depend on the caller remembering a `finally`.  Pinned in `tests/test_job_outcome.py`,
including the case where the exception's own message repeats the passphrase.


### One setting, one form

`apply_fields` treats a present-and-blank submission as **remove this setting** - that is how a person turns a
setting off in a form that shows all of them.  The rule is only safe when one form owns one setting, so each
settings page gives a setting to exactly one form, and the destination matters more than the name: a defaults
field and the same field in a box's form share a name legitimately, because one writes `defaults` and the other
writes `hosts.<box>`.

On 2026-12-29 the deployed hub broke that rule for the eight `targets.*` inputs - they were rendered in the A/B
block **and** in the universal-defaults form, both posting to `/settings`.  Saving the defaults form with those
boxes blank would have deleted the declared builds, and the next run would have reported `not declared` as if
nobody had ever declared a build: a lost lab fact, reported as a missing one.  `scripts/check_form_duplicates.py`
now reads the live pages and fails a deploy if one document can be written twice from one page; the same rule is
pinned offline by `tests/test_hub_render.py` and from the other direction (that the checker would have spoken) by
`tests/test_form_duplicates.py`.

### One document, three scopes, and only one scope travels

Every field in `hub/config.py` carries a scope, and the scope decides where the value may live and who may ever
see it:

* **setting** - a rig setting a suite reads (`llm.*`, `resources.base_url`, `screenshot_tool`, `artifacts.*`).
  These are what a box receives;
* **target** - the lab's belief about a build (`targets.<suite>.<side>.*`).  Stored so `builds.declared` can
  resolve it hub-wide or per box, and **never delivered**, because a box's own file being read as the hub's belief
  would let the machine being checked also be the thing that declares what it should be running;
* **hub** - the hub's own socket choice (`hub.bind_address`).  Never delivered, never a default, never a box's
  difference: it says how the hub reaches the box, and a suite on that box has no business reading or steering it.

Two things had to be true for that to be more than a comment, and on 2026-12-29 neither was:

1. **Stripping has to be depth-aware.**  `for_box` dropped `hub` and `targets` *at the top level* only, while both
   sections legitimately nest - `targets` under `defaults` (a hub-wide declaration) and under `hosts.<box>` (a
   per-box one).  A nested copy rode along inside a section that is delivered.
2. **A box has to receive its own resolved document.**  The push delivered `defaults` plus an inert `hosts` map that
   a box's flat reader never consults, so a difference somebody set for one machine on the Settings page applied
   nowhere except on the page - and `summary()` of the unresolved document wrote a *false* rig description into the
   run record: the default provider with an empty address, while the box was meant to be running a different one.

The measured trigger was a hub save followed by an unrelated defaults save: `save_defaults` rebuilt the document as
`{defaults: defaults_of(document)}`, and the unprofiled-document fallback in `defaults_of` swept **every** top-level
key into `defaults`.  On the deployed hub that silently deleted the hub's `bind_address` (read back as `hub: null`
in the live store, after a POST the page had reported as saved); on an unprofiled file it would instead have
written `defaults.hub.bind_address` and shipped it to every box.

Now: `save_defaults` and the profile migration carry the hub section through untouched; `effective(document, host)`
resolves defaults plus that box's difference **and** carries the hub section, so a resolved view is truthful;
`for_box` drops the undelivered sections at every depth and does not deliver `hosts` at all; `merge_config(…,
host=)` resolves before delivery, and `push_dut_config` requires the host it is pushing to.  A per-host save can no
longer file the hub's socket as that box's override either - the diff that would create it is taken against a view
with the hub section removed.

Pinned by `tests/test_hub_config.py`: the hub-then-defaults sequence keeps `hub` at the top level and out of
`defaults`; `for_box`/`merge_config` carry neither `bind_address` nor `targets` at any depth; a box receives its own
provider (`strata`, not the `ollama` default) and another box still receives the default; the run record's `settings`
names the resolved provider, address and source address; and the job path passes `host=host`.

**The push had two more measured defects, on 2026-12-30.**  First, the mode: `push_argv` set `umask 077` and
`push_dut_config` recorded "0600 on the box", but `umask` only decides the mode of a file that gets **created** -
`cat >` leaves an existing file's mode alone - and 10.17.90.120's `gui-testing/config.json` was **0664** the whole
time, world-readable, holding this lab's Wi-Fi passphrase and the login password.  So the remote command now also
`chmod 600`s the path, and `ssh_stat_mode` reads the mode back on the box: the record carries `box_mode` as measured,
and says `NOT private (want 600)` when it is not.  A record that restates an intention is how a hub starts lying about
secrecy.  Second, **who pushes at all**: the push belongs to a hub-submitted job, so a hand-driven run
(`scripts/lab-run.sh`) delivers code and arms a box while leaving its `config.json` years-old - which made checklist
item 1 skip with "this hub has not named a network", about a hub that had named one two days earlier.  That is why the
driver now prints the box's own sections (names, never values) before an item-1 run and points at
`scripts/hub_push_settings.sh`, which performs the push **on the hub** - reading the store root off
`guitesting-hub.service` rather than guessing it, because `Store()` with no `GUI_TESTING_HUB_ROOT` silently builds an
empty second store at `~/hub/store` and then reports "no settings saved" about a hub that has plenty (measured).  It
answers in sections, key **lengths**, digests and modes.  Pinned by `tests/test_settings_delivery.py`, with each
mutation - drop the `chmod`, report the mode `umask` was asked for, stay quiet about a wide mode, drop the mode from
`harness/config/config.py:settings_provenance()` - failing its own pin.

### A failed item comes with pytest's reason, quoted

A bundle's manifest records a status and never a reason: `added.sound_output_volume.value` in run
`20261229T042757Z-686942` is `"status": "failed", "summary": ""`.  On a run page that is indistinguishable from a
slider that failed to move - except that the collected `run.log` for the same run said

    TypeError: int() argument must be a string, a bytes-like object or a real number, not 'dict'

which is a fault in this harness's volume restore, not in the control under test.  So `Store.read_report` reads the
report the box wrote (`Failures:` / `Errors:`, and the `Workflow item evidence:` lines that name which test
function produced which item id) and `/run/<host>/<run-id>` shows the text in a **why pytest said** column.

The hub quotes; it does not classify.  The note under that table says the text was copied out of the collected log
rather than written by the hub, because "that `TypeError` is ours, not the app's" is a judgement a reader makes
against the source, and a hub that made it silently would be one more place a claim could be invented.  A bundle
with no `run.log` is a collection gap and says so on every row, instead of showing no reason anywhere and looking
clean.

### The checkbox-to-item-id join is checked against the test tree

Which item id settles which numbered upstream checkbox joins only through a human who has read both documents, so
it is a hand-kept table (`COSMIC_IDS` in `scripts/checklist_map.py`) rather than something derived.  Writing a
staleness check for it found both failure directions in the same table on the same day (2026-12-29):

* **under-claiming**: checkboxes 20, 23, 24, 25 had real tests and real ids
  (`test_sound_balance.py`, `test_sound_applications.py`) and the coverage page called them `unknown` / "no test
  covers this item", because the table never gained their rows;
* **inventing**, the serious one: 27 and 28 were joined to `input.touchpad_*` in
  `tests/cosmic-settings/test_touchpad_settings.py` and 30 to `applications.default_terminal`, and **neither file
  has ever been in this repository, nor does either id appear anywhere in `tests/`** - so the page claimed three
  checkboxes were settled by tests that do not exist, and a decision entry resting on them said "the settings half
  stays automated" in the same invented voice.

`join_gaps()` therefore fails `scripts/checklist_map.py --check` when the item map says **wired** and the table has
no row, when the table names a test file that is not in the tree, or when it names an id that is not a string in
the file it names; and `/coverage` refuses to present a manifest carrying `join_gaps` as a settled tally, because
a manifest can arrive from an older checkout at a moment the gate did not run.

The lesson generalises past checklists: **a hand-kept mapping needs a check that reads the thing it maps to.**  A
table of claims about coverage is exactly as honest as the code behind it, and nothing in the dashboard could see
that the code was missing.

### What the lab can and cannot put on each side today (measured 2026-12-28)

`apt-cache madison cosmic-settings` and `apt-cache madison system76-power` on `10.17.90.120` each list exactly
**one** version - the one that box already has - because Pop's archive keeps only its current build.  The build
earlier suites ran against (`cosmic-settings 1.12.0~1795559883~24.04~33991c1`) is not downloadable from it any
more.  So for that box the honest state is: candidate declared, **baseline not installable**, and `/coverage` says
"candidate (B) only" for its items.  `scripts/switch_build.sh` exits 12 and prints what the archives *do* carry,
rather than installing something adjacent and calling it the baseline.

Closing that gap is a lab task with a code path under it.  The hub can now take a build from a file instead of an
archive: declare `targets.<suite>.<side>.deb` as a `.deb` **published on the hub's Resources page**, and a switched
job copies it to `~/gui-testing/held/` on the box and runs `scripts/switch_build.sh --deb <file> <pkg>=<version>`.
The script does not trust the file's name: it reads the file's own `Package` and `Version` with `dpkg-deb -f` and
exits 12 if they are not the declared build, because installing something adjacent and labelling it the baseline is
the exact overclaim this feature exists to prevent.  `dpkg -i` then runs, and the proof is unchanged - the box's own
`apt-cache policy` answer has to say the declared version, or the box is not rebooted and nothing is run.

What is still a lab task is the file itself: nobody has kept `cosmic-settings 1.12.0~1795559883~24.04~33991c1`, so
the honest state on that box today is candidate declared, baseline not installable, and the dashboard saying "one
build only" is the correct verdict rather than a bug to chase.

## Resources (wired 2026-12-28)


The hub serves the shared test resources (`/resources/`): audio files and any other fixture a
suite plays or opens.  Boxes resolve a resource **cache -> hub -> repo copy -> synthesized
fallback** (`harness/cosmic/audio.py:probe_audio_path`), with `resources.base_url` in the box's
config.json naming the hub.  The first resources are `probe-noise-a.mp3` and `probe-noise-b.mp3`
- the low-band and high-band probe noises the sound preconditions play (peak ~-32 dBFS, chosen so
they are meter-readable at 150% amplification and inaudible across the room); their repo copies
are the seed for the hub's copies.

## Manual test registry (*wired; never yet exercised end-to-end*)

Some checklist items stay manual **by decision**, not by gap - the touchpad's "works as expected"
half (dotool's virtual mouse is not touch input), a measured lock-screen capture, and anything
else a human must drive.  The hub will carry a section listing those items, and the workflow is:

Status measured 2026-12-29: the pages and routes exist on the deployed hub (`/manual`, `/manual/<id>`,
register/record/close), and registration takes the version block and a witness snapshot from the box - but
**no manual session has ever been registered against a live box**, so "the box runs an evidence collector"
is the part that is code-only.

...and a correction measured the same day, before any session was registered: the coverage join did **not**
read manual verdicts for the items that need them.  `rows()` attached manual entries to checklist rows through
the row's *bundle item ids*, and manual-mode checkboxes carry none - so a recorded human verdict rendered on
its entry page and joined to nothing on `/coverage`, silently.  The fix makes the join key explicit and
hand-kept like every other join: `manual_ids` in `checklists/decisions.json` (`touchpad.click_behaviour`,
`touchpad.two_finger_scroll`), carried into the manifest, joined by `rows()`, and shown on the row so the
operator knows what to type.  `manual_join_gaps()` fails generation when a manual checkbox has no key - the
same posture as `join_gaps`: a hand-kept mapping that nothing checks against the thing it maps to will drift,
and the drift is silent on exactly the pages that would have revealed it.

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
