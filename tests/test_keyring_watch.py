"""Pins for `_keyring_watch`: when the harness may type a password, and when it must not.

The rule under test is one sentence: **a password is typed only when the secrets service says the login
collection is locked and the desktop is actually asking for it**.  Everything else is a refusal with a reason.
Measured on 10.17.91.235 (26.04) on 2026-12-29, where the failure modes were real:

* the prompt opens **over** the Settings window, so a read limited to `self.window` reported "no prompt" about a
  dialog in plain sight;
* tesseract never reads the dialog's `Password:` label, so waiting for that word means never typing anything -
  while the single word `Keyring` is read every time, in the title and in the body text;
* the entry has focus the moment the prompt is raised, so no click is needed, and a click at a remembered
  position lands on empty desktop.
"""
from __future__ import annotations

from workflows.cosmic_settings import settings as module
from workflows.cosmic_settings.settings import CosmicSettingsWorkflow


class SpyWorkflow(CosmicSettingsWorkflow):
    """The workflow with its eyes and hands replaced, so the pins judge decisions, not pixels."""

    def __init__(self):
        super().__init__(artifacts=None)
        self.shots: list[str] = []
        self.keys_sent: list[str] = []
        self.prompt_read = 0
        self.prompt_found = False

    def _shoot(self, item_id, phase, step, *, item_id_alt=None, evidence=False):
        self.shots.append(f"{phase}/{step}")
        return object(), None

    def _keyring_prompt_words(self, item_id):
        self.prompt_read += 1
        return {"found": self.prompt_found, "words": ["keyring"] if self.prompt_found else [], "note": ""}


class Service:
    """Stands in for `harness.cosmic.keyring`, recording what was asked and what was typed."""

    def __init__(self, *, locked_state: bool | None):
        self.locked_state = locked_state
        self.lock_calls = 0
        self.unlock_calls = 0

    def locked(self, **kwargs):
        self.lock_calls += 1
        if self.locked_state is None:
            return {"locked": None, "answer": "Failed to get credentials", "asked": False,
                    "note": "the secrets service did not answer"}
        return {"locked": self.locked_state, "answer": f"b {'true' if self.locked_state else 'false'}",
                "asked": True}

    def unlock(self, password, **kwargs):
        self.unlock_calls += 1
        return {"unlocked": True, "still_locked": False, "typed_characters": len(password), "submit": "enter",
                "service_answer": "b false", "asked": True, "note": ""}


def armed(monkeypatch, workflow: SpyWorkflow, service: Service, *, password: str = "not-a-real-key") -> SpyWorkflow:
    monkeypatch.setattr(module.keyring, "locked", service.locked)
    monkeypatch.setattr(module.keyring, "unlock", service.unlock)
    monkeypatch.setattr(module, "login_config", lambda: {"password": password} if password else {})
    monkeypatch.setattr(module, "send_keys", lambda keys, **kwargs: workflow.keys_sent.append(" ".join(keys)))
    return workflow


class TestNoKeystrokesUnlessItWasAsked:
    def test_a_service_that_cannot_be_asked_sends_no_keys(self, monkeypatch):
        wf = armed(monkeypatch, SpyWorkflow(), Service(locked_state=None))
        report = wf._keyring_watch("network.one")
        assert report["unlocked"] is None and not wf.keys_sent and wf.prompt_read == 0, report
        assert "did not answer" in report["note"], report

    def test_an_unlocked_keyring_reads_no_frame_and_types_nothing(self, monkeypatch):
        wf = armed(monkeypatch, SpyWorkflow(), Service(locked_state=False))
        report = wf._keyring_watch("network.one")
        assert report["unlocked"] is True, report
        assert wf.prompt_read == 0, "unlocked means no screen read at all: the check costs one property lookup"
        assert not wf.keys_sent and not wf.shots

    def test_locked_but_nothing_asking_types_nothing_and_archives_the_page(self, monkeypatch):
        """The case the frame exists for: `cosmic-settings` restored a page that never touched the keyring."""
        wf = armed(monkeypatch, SpyWorkflow(), Service(locked_state=True))
        wf.prompt_found = False
        report = wf._keyring_watch("network.one")
        assert report["unlocked"] is None and not wf.keys_sent, report
        assert report["frame_archived"] and any("keyring-no-prompt" in shot for shot in wf.shots), wf.shots
        assert "did not raise a prompt" in report["note"], report

    def test_locked_and_asking_types_once_and_clicks_nothing(self, monkeypatch):
        service = Service(locked_state=True)
        wf = armed(monkeypatch, SpyWorkflow(), service)
        wf.prompt_found = True
        report = wf._keyring_watch("network.one")
        assert service.unlock_calls == 1 and report["unlocked"] is True, report
        assert report["answered"] and report["frame_archived"], report
        assert not wf.keys_sent, "the prompt's entry already has focus: Escape or a click would undo the typing"

    def test_locked_and_asking_with_no_password_cancels_rather_than_leaves_it_up(self, monkeypatch):
        service = Service(locked_state=True)
        wf = armed(monkeypatch, SpyWorkflow(), service, password="")
        wf.prompt_found = True
        report = wf._keyring_watch("network.one")
        assert service.unlock_calls == 0, "no password is stored, so none is invented"
        assert wf.keys_sent == ["key esc"] and report["cancelled"], wf.keys_sent
        assert "login.password" in report["note"], report


class TestItStopsLookingOnceItIsUnlocked:
    def test_a_second_click_does_not_ask_the_service_again(self, monkeypatch):
        service = Service(locked_state=True)
        wf = armed(monkeypatch, SpyWorkflow(), service)
        wf.prompt_found = True
        wf._keyring_watch("network.one")
        assert wf.keyring_unlocked, "the first answer unlocked it"
        before = service.lock_calls
        report = wf._keyring_watch("network.two")
        assert service.lock_calls == before, "once unlocked, the watch is off: no property read, no frame, no key"
        assert report["checked"] is False and report["note"].startswith("already unlocked"), report

    def test_a_workflow_that_has_not_asked_yet_starts_by_asking(self, monkeypatch):
        wf = armed(monkeypatch, SpyWorkflow(), Service(locked_state=True))
        wf.prompt_found = True
        assert wf.keyring_unlocked is None
        wf._keyring_watch("network.one")
        assert wf.keyring_unlocked is True
