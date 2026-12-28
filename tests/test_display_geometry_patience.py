"""Geometry patience at boot - pinned because a 5-second race killed a whole 26.04 run.

Measured 2026-12-28 (26.04, `cosmic-2604-close` attempt 3): the driver's session gate
(`wait_for_session.sh`, `cosmic-randr list` at 20 s, plus a real screenshot) said READY; a minute
later the run's GUI preflight died with "cosmic-randr, xrandr and GDK all failed (wayland: was '',
found wayland-1 in /run/user/1000)".  The note is `ensure_wayland_display`'s own - so the socket was
found and the session environment was set; what failed was the geometry resolver's **5-second**
`cosmic-randr` timeout against a compositor moments past boot, inside a bare `except Exception`.
A boot-cold first answer is expected lab state; "no display server" must stay a claim about a real
absence, not about impatience.  (Needle discipline, learned twice on 2026-12-28: anchor text-checks
on code markers, never on bare words - comments *name* the very tools they describe, and two pins
went red today matching prose instead of code.)

    /home/system76/testing/.venv/bin/python3 -m pytest tests/test_display_geometry_patience.py -q
"""
from __future__ import annotations

from pathlib import Path

COORDS = Path(__file__).resolve().parents[1] / "harness" / "gui" / "coords.py"


class TestTheGeometryResolverIsPatientAtBoot:
    def test_cosmic_randr_gets_the_same_patience_as_the_session_gate_and_a_retry(self):
        text = COORDS.read_text()
        body = text.split("# Try cosmic-randr.")[1].split("# Try xrandr.")[0]
        assert "timeout=20" in body, (
            "wait_for_session.sh asks this same question at 20 s and passes; the resolver must not "
            "ask it at 5 s and lose (measured: it did, and the run died at preflight)")
        assert "for _attempt in (1, 2)" in body, "one retry: boot-cold first answers are expected"
        assert "TimeoutExpired" in body, (
            "the timeout is caught as itself - a silent `except Exception` is what made the race "
            "indistinguishable from an absent compositor")

    def test_the_environment_is_located_before_any_resolver_runs(self):
        text = COORDS.read_text()
        body = text.split("def get_display_resolution")[1]
        first = body.index("ensure_wayland_display()")
        # Anchored on the resolver section markers, not bare tool names: a comment inside the
        # function *names* cosmic-randr and xrandr before the ensure call, and a needle that
        # matched prose went red on code that was right (measured, same day, on this very pin).
        for marker in ("# Try cosmic-randr.", "# Try xrandr.", "# Try GTK/GDK monitors."):
            assert first < body.index(marker), (
                "GDK, cosmic-randr and xrandr all read the session from the environment; an ssh "
                "launch has none, so locating it has to come first")

    def test_no_resolution_is_invented_when_everything_truly_fails(self):
        text = COORDS.read_text()
        assert "DisplayGeometryError" in text, (
            "the refusal stands: the old `return (1920, 1080)` fallback scaled clicks for a panel "
            "it never measured - patience fixes the race, it does not soften the claim")
