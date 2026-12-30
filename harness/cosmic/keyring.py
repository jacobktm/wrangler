"""The login keyring, as COSMIC's own GUI meets it.

Why this module exists: opening the Wi-Fi card in COSMIC Settings asks the secrets service for a secret, and on a
box whose login keyring is locked that answer is a modal prompt - `Unlock Login Keyring / Authentication required` -
which sits on top of the page every networking item reads.  Measured on 10.17.91.235 (26.04) on 2026-12-29 with
the keyring locked, that prompt was raised twice and cancelled twice by the harness's generic dialog dismissal, so
the page underneath was read with a dialog in front of it.

What the measurements say, all of them from that box and date:

* the state answer is the service's own property, not a picture:
  `busctl --user get-property org.freedesktop.secrets /org/freedesktop/secrets/collection/login
  org.freedesktop.Secret.Collection Locked` -> `b true` while locked, `b false` after;
* there is no CLI way to unlock a **running** daemon's locked collection.  A second
  `gnome-keyring-daemon --unlock` instance says `another secret service is running`; killing the session's daemon
  leaves `org.freedesktop.secrets` with no owner and nothing respawns it, which cost a reboot to undo;
* `SearchItems` on a locked collection does **not** prompt - it answers from attributes
  (`ao 1 "/org/freedesktop/secrets/collection/login/1"`) - so it cannot be used to raise the dialog;
* the prompt's password field has focus the moment the prompt is raised: the password goes in as keystrokes and
  Enter submits it.  Clicking the field is unnecessary, and tesseract does not read the `Password:` label at all,
  so a guard that waits for that word never types anything.

On the lab boxes the keyring password is the account password (`/etc/pam.d/common-password` carries
`password optional pam_gnome_keyring.so`, which keeps the two in step), so the value comes from the hub's
`login.password` - the same credential the lab already supplies to reach the machine.
"""
from __future__ import annotations

import subprocess
import time

__all__ = ["SERVICE", "LOGIN_COLLECTION", "locked", "collection_items", "unlock"]

#: the secrets service name, and the login collection's object path on it
SERVICE = "org.freedesktop.secrets"
LOGIN_COLLECTION = "/org/freedesktop/secrets/collection/login"
#: how long to wait after submitting before asking the service whether it took the password
SETTLE_S = 2.0


def _bus(arguments: str, *, timeout: float = 15.0) -> tuple[int, str]:
    """One `busctl --user` call.  Returns the exit status and the joined output."""
    try:
        done = subprocess.run(f"busctl --user --no-pager {arguments}", shell=True, capture_output=True,
                              text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return 2, f"{type(error).__name__}: {error}"
    return done.returncode, " ".join(((done.stdout or "") + " " + (done.stderr or "")).split())


def locked(*, timeout: float = 15.0) -> dict:
    """Is the login collection locked?  The service answers, and an unreadable answer is `locked: None`.

    `None` is not `False`.  A session bus that cannot be reached (an ssh session with no
    `DBUS_SESSION_BUS_ADDRESS`, a session with no secrets service) says nothing about the keyring, and a caller
    that treats "cannot ask" as "unlocked" would then drive a page it has not earned the right to read.
    """
    code, answer = _bus(f"get-property {SERVICE} {LOGIN_COLLECTION} org.freedesktop.Secret.Collection Locked",
                        timeout=timeout)
    if "b true" in answer:
        return {"locked": True, "answer": answer, "asked": True}
    if "b false" in answer:
        return {"locked": False, "answer": answer, "asked": True}
    owner = _bus(f"status {SERVICE}", timeout=timeout)[1]
    return {"locked": None, "answer": answer, "asked": False,
            "note": f"the secrets service did not answer ({owner[:120] or 'no owner named'})"}


def collection_items(*, timeout: float = 15.0) -> list[str]:
    """What the login collection holds - attribute metadata only, never a secret."""
    _code, answer = _bus(f"get-property {SERVICE} {LOGIN_COLLECTION} org.freedesktop.Secret.Collection Items",
                         timeout=timeout)
    return [part for part in answer.split('"') if part.startswith("/org/freedesktop/secrets/")]


def unlock(password: str, *, settle: float = SETTLE_S) -> dict:
    """Answer the prompt that is already on screen: keystrokes, then Enter, then ask the service.

    Nothing is clicked.  The field has focus when COSMIC raises the prompt (measured 2026-12-29), and the two
    attempts before that clicked at a remembered position - below the `Password:` label, which is empty desktop -
    and reported a dialog that was never typed into.

    The password is never logged and never archived: the record carries only the character count and what the
    service said afterwards.
    """
    if not password:
        return {"unlocked": None, "note": "no password to type: nothing was sent to the desktop"}
    from harness.dotool import key, type_text

    type_text(password, delay=0.05)
    time.sleep(0.4)
    key("enter")
    time.sleep(settle)
    state = locked()
    return {"unlocked": state["locked"] is False, "still_locked": state["locked"],
            "typed_characters": len(password), "submit": "enter",
            "service_answer": state["answer"], "asked": state["asked"],
            "note": "" if state["locked"] is False else
            ("the service still reports the collection locked" if state["locked"] else state.get("note", ""))}
