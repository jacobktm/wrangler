"""Bringing an older store's boxes into the registry (issue #5).

A store written before the redesign kept its box list in `config.json` under `hosts`, and recorded the machines it had
put together under `provisioning/`.  The redesign reads neither, so such a store comes up with **no boxes**: the boxes
page lists nobody, the campaign form offers only "no box", no version can be resolved for any campaign (criterion 11
reads a campaign's two versions from a box's recorded release), and the passwordless retry refuses the very machines
this hub already keyed, because it needs a registry row to exist.

These pins hold the migration, and the rule that shapes it: a box row is a claim about a machine, so the migration may
carry an address forward but may not invent an answer about it.  The state is `not checked`; the user is assumed and
says so; the provenance is in the record and on the page.
"""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import tempfile

from hub import boxes, render, vocabulary as words
from hub.store import Store

FIRST = "10.17.90.120"
SECOND = "10.17.91.235"


def old_store(*, root: pathlib.Path | None = None, hosts: dict | list | None = None,
              provisioning: list[str] | None = None) -> Store:
    """A store in the shape the live hub's was: addresses in `config.json`, provisioning records, no registry.

    The `hosts` value is written exactly as it was measured on the hub - a map from address to a settings blob with no
    user and no state in it - because that is the shape the migration has to read.
    """
    root = pathlib.Path(root) if root else pathlib.Path(tempfile.mkdtemp())
    store = Store(root)
    document = {"defaults": {}, "hub": {},
                "hosts": hosts if hosts is not None else {
                    FIRST: {"network": {"interface": "wlp131s0f0"}},
                    SECOND: {"network": {"interface": "wlp192s0"}}}}
    store.save_config(document)
    for host in provisioning if provisioning is not None else [FIRST]:
        (store.root / "provisioning").mkdir(parents=True, exist_ok=True)
        (store.root / "provisioning" / f"{host}.json").write_text(
            json.dumps({"host": host, "collected": "2026-12-28T10:00:00+0000", "overlay": "pop-os",
                        "scheme": "systemd", "status": "ok"}), encoding="utf-8")
    return store


def test_addresses_the_store_already_know_get_a_row_each():
    """The migration's whole point: an address this store was already using appears as a box."""
    store = old_store()
    assert store.all_boxes() == {}, "the store starts with no registry, which is what the live hub looked like"
    outcome = boxes.migrate_boxes(store)
    assert sorted(outcome["written"]) == sorted([FIRST, SECOND]), outcome
    row = store.box(FIRST)
    assert row["host"] == FIRST and row["user"] == boxes.DEFAULT_USER, row
    assert row["state"] == words.BOX_UNCHECKED, "not ready, not unreachable: the hub has asked it nothing"
    assert row["failure"] is None and row["steps"] == [], row
    assert FIRST in row["migrated"]["from"][0] or "config.json" in row["migrated"]["from"][0], row["migrated"]
    assert any("migrated" in event["text"] for event in row["events"]), row["events"]
    assert "asked this machine nothing" in row["events"][0]["text"], row["events"]


def test_the_migration_names_every_record_an_address_came_from():
    """A row's provenance is a claim, and it has to be checkable afterwards.

    `FIRST` is in both the older box list and a provisioning record; the row says so, and `SECOND` - which only ever
    appeared in the box list - does not get a source it did not have.
    """
    store = old_store()
    boxes.migrate_boxes(store)
    both = store.box(FIRST)["migrated"]["from"]
    assert len(both) == 2 and any("provisioning" in where for where in both), both
    only_list = store.box(SECOND)["migrated"]["from"]
    assert len(only_list) == 1 and "provisioning" not in only_list[0], only_list


def test_the_assumed_user_is_marked_as_assumed():
    """The older records stored no user.  Filling one in silently would make a guess look like a fact."""
    store = old_store()
    boxes.migrate_boxes(store)
    row = store.box(FIRST)
    assert row["user"] == boxes.DEFAULT_USER
    assert "assumed" in row["migrated"]["user"], row["migrated"]


def test_a_row_a_person_made_is_never_touched():
    """"the hub last saw this box as unreachable" is somebody's answer to a question, not a field to overwrite."""
    store = old_store()
    store.save_box({"host": FIRST, "user": "someone-else", "state": words.BOX_UNREACHABLE, "added": "2026-01-01",
                    "failure": {"step": "key probe", "kind": "unreachable", "detail": "no route"}})
    outcome = boxes.migrate_boxes(store)
    assert outcome["written"] == [SECOND] and outcome["kept"] == [FIRST], outcome
    row = store.box(FIRST)
    assert row["state"] == words.BOX_UNREACHABLE and row["user"] == "someone-else", row
    assert "migrated" not in row, "a row that came from a person is not annotated as if it came from a migration"


def test_running_it_twice_writes_nothing_twice():
    store = old_store()
    first = boxes.migrate_boxes(store)
    second = boxes.migrate_boxes(store)
    assert first["written"] and not second["written"], second
    assert sorted(second["kept"]) == sorted([FIRST, SECOND]), second
    assert len(list((store.root / "registry").glob("*.json"))) == 2


def test_a_box_that_only_ever_reported_a_run_gets_no_row():
    """A run coming back from an address is not the same claim as the hub having configured that machine.

    `Store.boxes()` already lists a host that has reported, and leaving it un-migrated keeps those two claims apart.
    """
    store = old_store(hosts={}, provisioning=[])
    run_dir = store.root / "runs" / "10.17.99.9" / "20261228T100000Z-reporter"
    run_dir.mkdir(parents=True)
    (run_dir / "meta.json").write_text(json.dumps({"run_id": "20261228T100000Z-reporter", "host": "10.17.99.9",
                                                   "started": "2026-12-28T10:00:00+0000"}), encoding="utf-8")
    outcome = boxes.migrate_boxes(store)
    assert outcome["written"] == [], outcome
    assert store.all_boxes() == {}
    assert [row["host"] for row in store.boxes()] == ["10.17.99.9"], "still listed, as a reporter rather than a box"


def test_the_older_box_list_is_read_in_either_shape():
    """The key thing is the addresses.  A map and a list both appear in stores this hub has written."""
    store = old_store(hosts=[FIRST, SECOND], provisioning=[])
    outcome = boxes.migrate_boxes(store)
    assert sorted(outcome["written"]) == sorted([FIRST, SECOND]), outcome


def test_the_boxes_page_says_which_rows_a_migration_wrote():
    """A person reading "configured, never reported" about a machine they added a year ago needs to see why."""
    store = old_store()
    boxes.migrate_boxes(store)
    page = render.boxes(store, checklists=None)
    assert "this row was migrated from" in page, page[:1600]
    assert "the hub has asked this machine nothing since" in page
    assert f'action="/boxes/{FIRST}/retry"' in page or "Retry setup" in page, \
        "a migrated row is a row the retry can act on, which is what the old store could not do"


def test_the_passwordless_retry_reaches_a_migrated_box():
    """The closed door this issue is about: the retry needs a row, and the old store had none.

    Before the migration the refusal is the hub's last word; after it, the retry gets as far as dialling the box - which
    is the difference between "I have no box by that address" and a real attempt.
    """
    store = old_store()
    refused = None
    try:
        boxes.retry_box(store, FIRST, run=lambda argv, **kwargs: {"argv": list(map(str, argv)), "rc": 0, "output": ""})
    except boxes.BoxRefused as error:
        refused = str(error)
    assert refused and "no box by that address" in refused, refused

    boxes.migrate_boxes(store)
    asked: list[list[str]] = []

    def dial(argv, **kwargs):
        asked.append([str(part) for part in argv])
        return {"argv": [str(part) for part in argv], "rc": 1, "output": "refused: the key is not installed"}

    record = boxes.retry_box(store, FIRST, repo=pathlib.Path(__file__).resolve().parents[1], run=dial)
    assert asked, "the retry reached the box: that is the path issue #5 found closed"
    assert record["host"] == FIRST and record["state"] in words.BOX_STATES, record["state"]


def test_the_startup_migration_runs_only_for_a_store_with_no_rows():
    """A hub must never come up box-less, and must never re-write a row a person made.

    `hub.serve.migrate_store` is what a service start calls.  These are the two cases that decide whether a restart is
    safe: an older store gains rows, a store with rows keeps exactly what it had.
    """
    from hub import serve

    store = old_store(root=pathlib.Path(tempfile.mkdtemp()))
    assert store.all_boxes() == {}
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        outcome = serve.migrate_store(store)
    assert sorted(outcome["written"]) == sorted([FIRST, SECOND]), outcome
    tell = out.getvalue()
    assert "migrated 2 box row(s)" in tell and "not checked" in tell, tell

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        again = serve.migrate_store(store)
    assert again["written"] == [], "a second start must not write anything, or annotate a row a person may have edited"
    assert out.getvalue() == "", f"a second start told the operator about boxes it did not write: {out.getvalue()}"
    assert store.box(FIRST)["state"] == words.BOX_UNCHECKED


def test_the_vocabulary_has_a_word_for_a_box_the_hub_has_never_asked():
    """Criterion 9: a status word that reaches a page has to be the glossary's word.

    `not checked` is added rather than reusing `unreachable` or `provisioning` because both of those describe a contact
    this hub did not make, and it is grey because it is an absence and not a judgement.
    """
    assert words.BOX_UNCHECKED == "not checked"
    assert words.BOX_UNCHECKED in words.BOX_STATES
    assert words.colour(words.BOX_UNCHECKED) == "notrun", words.colour(words.BOX_UNCHECKED)
    defined = {term: meaning for _family, term, meaning in words.glossary()}
    assert words.BOX_UNCHECKED in defined, "a word the pages print and the glossary has never heard of is criterion 9's defect"
    assert "nothing" in defined[words.BOX_UNCHECKED], defined[words.BOX_UNCHECKED]
