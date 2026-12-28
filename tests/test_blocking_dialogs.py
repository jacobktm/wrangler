"""Pins for the blocking-dialog dismissal in the COSMIC Settings workflow.

Run `20261228T082828Z-552ff8` (24.04): an "Unlock Login Keyring" dialog - an autologin artifact, the greeter
logs `gkr-pam: couldn't unlock the login keyring` - sat over the settings sidebar for the whole run.  The
sidebar OCRs to punctuation, navigation clicks land on the dialog (38 px, page unmoved), and the leftover-
window pass cannot close it (`close_window` is gated on `settings_running()` and this is not settings).
One item failed, fourteen skipped, every message blaming the wrong thing.  The harness drives a desktop that
can show this, so it must see the dialog (words, not guesses) and use the dialog's own cancel key.
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SETTINGS = REPO / "workflows" / "cosmic_settings" / "settings.py"


def _code_lines(text: str) -> list[str]:
    """Lines that are code: a pin sentence naming a forbidden token in a comment must not trip the pin -
    the same trap measured twice the day the guard pins were written."""
    return [line for line in text.splitlines() if not line.strip().startswith("#")]


class TestABlockingDialogIsSeenAndCancelled:
    def test_the_workflow_looks_for_the_dialog_in_words(self):
        text = SETTINGS.read_text()
        body = text.split("def dismiss_blocking_dialogs")[1].split("def scroll")[0]
        code = "\n".join(_code_lines(body))

        assert "read_words" in code, "the dialog is found by reading the frame, not by assuming it"
        assert "OcrUnavailable" in code and "no frame" in code, (
            "no OCR or no frame must stop the pass without pressing anything - no blind keys")
        assert "key esc" in code, ("Escape is the dialog's own Cancel; the keyring is never unlocked and no "
                                   "password is ever submitted (clicking Unlock without one just re-prompts)")
        assert "leftalt" in code and "f4" in code, "Escape failing twice escalates to the window-close chord"

    def test_two_distinct_marker_words_are_required_before_a_key(self):
        """A clean baseline carries panel and wallpaper text; no legitimate baseline text pairs these
        words, while the observed dialog reads `Unlock Login Keyring ... Authentication required`.  One
        stray marker word may not fire a key at an innocent desktop."""
        text = SETTINGS.read_text()
        body = text.split("def dismiss_blocking_dialogs")[1].split("def scroll")[0]
        code = "\n".join(_code_lines(body))
        assert "len(hits) < 2" in code, (
            "the pass presses nothing until two distinct marker words were read")

    def test_open_settings_runs_the_pass_before_anything_is_measured(self):
        text = SETTINGS.read_text()
        body = text.split("def open_settings")[1].split("def close_window")[0]
        code = "\n".join(_code_lines(body))
        assert "dismiss_blocking_dialogs" in code, (
            "the baseline pass must look for a blocking dialog - the 552ff8 run measured what happens "
            "when it does not")
        assert code.index("dismiss_blocking_dialogs") < code.index("settings_running()"), (
            "the dialog check comes before the leftover-window pass: close_window cannot close a window "
            "that is not settings")
