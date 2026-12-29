"""A lab box's provisioning state, asked of the box.

The framework's contract with a box is "ssh-able, deployable, armable" - it does not assume any particular image
design.  What it can do is *ask*: if the box reports an immutable overlay install and a CLI that can freshen one,
the hub can offer a reprovision as an explicit, recorded action, and every run can name the overlay its verdicts
were collected in.

Readers only: detection, grammar and plans.  Execution belongs to the hub's worker, which records each command as
its own step and verifies the result by asking the box again.
"""

from .immutable import (PLAN_KINDS, QUERIES, build_command, classify, collect, name_is_safe, parse_cli_verbs,
                        parse_cmdline, parse_root_mount, parse_status, parse_usage, plan, source_is_safe)

__all__ = ["PLAN_KINDS", "QUERIES", "build_command", "classify", "collect", "name_is_safe", "parse_cli_verbs",
           "parse_cmdline", "parse_root_mount", "parse_status", "parse_usage", "plan", "source_is_safe"]
