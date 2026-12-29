"""Evidence payloads must serialize, or the error has to name the field.

Runs offline, on any machine: a temporary artifacts run directory only, no desktop.

Why this exists, measured 2026-12-22: the first COSMIC Settings batch died eight tests deep with
`TypeError: Object of type Word is not JSON serializable` and no indication of *which* field held the
OCR word.  The payload was `{"ocr_line": [Word, Word, Word]}` - the phrase locator returns word
records, and the workflow saved the records instead of their text.  Four call sites had the same
mistake, and the exception pointed at none of them.
"""
from __future__ import annotations

import pytest

from harness.artifacts import RunArtifacts
from harness.artifacts.store import ArtifactError, _unserializable_path
from harness.gui.ocr import Word


def test_a_clean_payload_is_saved_as_json(tmp_path):
    run = RunArtifacts.create(tmp_path)
    saved = run.save_detection("payload.clean", "verify", {"text": "Scroll with two fingers",
                                                          "box": [1, 2, 3, 4], "pixels": 416},
                               step="check")
    assert saved.path.is_file()
    assert "two fingers" in saved.path.read_text(encoding="utf-8")


def test_the_path_of_the_unserializable_field_is_named(tmp_path):
    """The exact shape of the bug: a Word sitting in a list of strings."""
    run = RunArtifacts.create(tmp_path)
    payload = {"control": "24-hour time",
               "ocr_line": ["24-hour", "time", Word("time", (1, 2, 3, 4))]}
    with pytest.raises(ArtifactError) as raised:
        run.save_detection("payload.words", "verify", payload, step="after")
    message = str(raised.value)
    assert "$.ocr_line[2]" in message, message
    assert "as_dict" in message, message
    assert "payload.words/verify" in message, message


def test_a_nested_dict_path_is_named_too(tmp_path):
    run = RunArtifacts.create(tmp_path)
    payload = {"data": {"marks": {"discs": [{"box": [0, 0, 16, 16],
                                             "mark": Word("x", (0, 0, 1, 1))}]}}}
    assert _unserializable_path(payload) == "$.data.marks.discs[0].mark"
    with pytest.raises(ArtifactError) as raised:
        run.save_detection("payload.nested", "verify", payload, step="marks")
    assert "$.data.marks.discs[0].mark" in str(raised.value)


def test_numpy_numbers_are_reported_by_path_as_well(tmp_path):
    """cv2 hands back numpy scalars, and `json` refuses them even though they look like ints."""
    import numpy as np

    run = RunArtifacts.create(tmp_path)
    with pytest.raises(ArtifactError) as raised:
        run.save_state("payload.numpy", "state", {"area": np.int64(184)}, step="state")
    assert "$.area" in str(raised.value)
    assert _unserializable_path({"area": np.int64(184)}) == "$.area"


def test_a_serializable_record_is_not_rejected(tmp_path):
    word = Word(word="Scroll", box=(94, 357, 34, 10), conf=94.0)
    assert _unserializable_path({"word": word.word, "box": list(word.box),
                                 "conf": float(word.conf)}) is None
    run = RunArtifacts.create(tmp_path)
    saved = run.save_detection("payload.record", "verify", word.as_dict(), step="word")
    assert saved.path.is_file()
    assert saved.relative_path.endswith("word.json") or "word" in saved.relative_path


class TestAManifestFieldThatCannotBeCopied:
    """A live object in the manifest, named at the field instead of inside `copy.deepcopy`.

    Measured on a lab box, 2026-12-29: `probes/sound_apps_rows.py --mute` died with
    `TypeError: cannot pickle '_thread.lock' object`, seven frames of standard library below
    `dataclasses.asdict(self)` in `Manifest.to_dict`.  Nothing in that message said which field, and because the
    manifest is rewritten after every record, the poison was in the bundle **before** the crash - so the run's
    whole record was unreadable, not just the last step.  The store's evidence path already names its offending
    field (`_json_text`); this is the same rule at the manifest boundary.
    """

    def test_a_lock_in_item_metadata_is_reported_as_a_field(self, tmp_path):
        import threading

        run = RunArtifacts.create(tmp_path)
        with pytest.raises(ArtifactError) as raised:
            run.record_item("payload.live", metadata={"aim": [1, 2], "handle": threading.Lock()})
        message = str(raised.value)
        assert "$.tests[0].metadata.handle" in message, message
        assert "lock" in message, "the type is what tells a person which call site to fix"
        assert "cannot be written" in message, "and the message must say the whole record is at risk"
        assert "cannot pickle" not in message, "the stdlib pickle message is what this replaces"

    def test_the_walk_finds_the_object_and_skips_the_data(self):
        import threading

        from harness.artifacts.store import _opaque_field

        assert _opaque_field({"a": 1, "b": [None, "x", {"c": True}]}) is None, "plain data is not reported"
        found = _opaque_field({"outer": {"inner": [{"lock": threading.Lock()}]}})
        assert found == ("$.outer.inner[0].lock", "lock") or (found and found[0].endswith(".lock")), found

    def test_a_converted_record_still_saves(self, tmp_path):
        word = Word(word="Mute", box=(3302, 364, 36, 22), conf=68.9)
        run = RunArtifacts.create(tmp_path)
        run.record_item("payload.converted", metadata={"word": word.as_dict()})
        assert run.manifest.to_dict()["tests"][0]["metadata"]["word"]["word"] == "Mute"
