"""The hub's own deploy path, pinned by running it (issue #6).

The gap this script exists for was measured, not imagined: the hub's app directory is a plain copy rather than a git
checkout, so on 2027-01-01 the service was serving a tree dated 2026-12-29 while the repository had a week of merged
work in it, and nothing about the running hub could say which revision it was.  A hand-typed rsync fixes that for one
afternoon and leaves no receipt.

These pins run the script against a temporary git repository and a temporary app directory - no hub, no ssh, no store -
and check the four things that make a deploy reviewable afterwards: it names the revision it put in place, it copies
tracked files only, it does not delete or hide what was already there, and it refuses the shapes where the receipt would
be a lie.
"""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "deploy_hub.sh"


def git(repo: pathlib.Path, *args: str) -> str:
    env = dict(os.environ, GIT_AUTHOR_NAME="hub pins", GIT_AUTHOR_EMAIL="pins@example.invalid",
               GIT_COMMITTER_NAME="hub pins", GIT_COMMITTER_EMAIL="pins@example.invalid")
    done = subprocess.run(["git", *args], cwd=str(repo), env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, f"git {' '.join(args)}: {done.stderr}"
    return done.stdout.strip()


def fake_repo(root: pathlib.Path) -> pathlib.Path:
    """A repository in the shape the script expects: `scripts/`, `hub/serve.py`, one commit.

    The script resolves its own repository from its location, so the copy of it here is what decides what gets
    deployed - which is also how a checkout of something else is refused.
    """
    repo = root / "checkout"
    (repo / "scripts").mkdir(parents=True)
    (repo / "hub").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / "scripts" / "deploy_hub.sh")
    (repo / "hub" / "serve.py").write_text("def main():\n    return 0\n", encoding="utf-8")
    (repo / "hub" / "archives.py").write_text("GETTER = None\n", encoding="utf-8")
    (repo / "README.md").write_text("the hub\n", encoding="utf-8")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the revision the pins deploy")
    return repo


def run(repo: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(repo / "scripts" / "deploy_hub.sh"), *args],
                          cwd=str(repo), capture_output=True, text=True, timeout=300)


def test_a_clean_deploy_names_the_revision_it_put_in_place(tmp_path):
    repo = fake_repo(pathlib.Path(tmp_path))
    app = pathlib.Path(tmp_path) / "app"
    revision = git(repo, "rev-parse", "HEAD")

    done = run(repo, f"--app-dir={app}", f"--store={pathlib.Path(tmp_path) / 'store'}")
    assert done.returncode == 0, done.stderr
    record = (app / "REVISION").read_text(encoding="utf-8")
    assert f"revision={revision}" in record, record
    assert "committed=yes" in record, record
    assert "deployed_by=" in record and "store=" in record, record
    assert (app / "hub" / "archives.py").is_file(), "the copy has to actually land, not just be reported"
    assert "verified:" in done.stdout, done.stdout
    assert "systemctl restart guitesting-hub" in done.stdout, \
        "restarting needs root, and the script has to say so rather than claim a restart"


def test_a_second_deploy_of_the_same_revision_is_still_honest(tmp_path):
    """Idempotence, and the receipt still describing what is on disk after it."""
    repo = fake_repo(pathlib.Path(tmp_path))
    app = pathlib.Path(tmp_path) / "app"
    args = (f"--app-dir={app}", f"--store={pathlib.Path(tmp_path) / 'store'}")
    first = run(repo, *args)
    second = run(repo, *args)
    assert first.returncode == 0 and second.returncode == 0, second.stderr
    assert (app / "REVISION").read_text(encoding="utf-8").count("revision=") == 1, "two receipts in one file"
    backups = sorted((pathlib.Path(tmp_path) / "store" / "backups").glob("wrangler-before-*.tar.gz"))
    assert len(backups) == 2, "each deploy keeps the state it found, including the one it just made"


def test_the_rollback_is_not_kept_on_the_drive_it_might_have_to_replace(tmp_path):
    """A backup in the app directory dies with the app disk; the store is the redundant, snapshotted pool."""
    repo = fake_repo(pathlib.Path(tmp_path))
    app, store = pathlib.Path(tmp_path) / "app", pathlib.Path(tmp_path) / "store"
    done = run(repo, f"--app-dir={app}", f"--store={store}")
    assert done.returncode == 0, done.stderr
    inside = [p for p in app.rglob("*.tar.gz")]
    assert not inside, f"a rollback was written inside the app directory: {inside}"
    backups = list((store / "backups").glob("wrangler-before-*.tar.gz"))
    assert backups, done.stdout
    assert not (app / "backups").exists(), "the store's backups directory is not next to the app"
    assert "backup " in done.stdout and str(store / "backups") in done.stdout, done.stdout


def test_untracked_files_on_the_server_are_left_alone_and_said_so(tmp_path):
    """`--delete` would take a person's debugging leftover silently; this reports it and moves on."""
    repo = fake_repo(pathlib.Path(tmp_path))
    app = pathlib.Path(tmp_path) / "app"
    (app / "notes").mkdir(parents=True)
    (app / "notes" / "what-i-was-trying.txt").write_text("kept\n", encoding="utf-8")

    done = run(repo, f"--app-dir={app}", f"--store={pathlib.Path(tmp_path) / 'store'}")
    assert done.returncode == 0, done.stderr
    assert (app / "notes" / "what-i-was-trying.txt").is_file(), "the deploy deleted something it did not own"
    assert "left alone in the app directory" in done.stdout, done.stdout
    assert "notes/what-i-was-trying.txt" in done.stdout, done.stdout


def test_a_dirty_checkout_is_refused_because_the_receipt_would_lie(tmp_path):
    repo = fake_repo(pathlib.Path(tmp_path))
    (repo / "hub" / "archives.py").write_text("GETTER = lambda url: {}\n", encoding="utf-8")
    app = pathlib.Path(tmp_path) / "app"

    done = run(repo, f"--app-dir={app}", f"--store={pathlib.Path(tmp_path) / 'store'}")
    assert done.returncode != 0, "an uncommitted tree deployed under a clean revision is exactly the confusion"
    assert "REFUSING: this checkout has uncommitted changes" in done.stderr, done.stderr
    assert not (app / "REVISION").exists(), "a refusal must not leave a receipt"

    allowed = run(repo, f"--app-dir={app}", f"--store={pathlib.Path(tmp_path) / 'store'}", "--allow-dirty")
    assert allowed.returncode == 0, allowed.stderr
    record = (app / "REVISION").read_text(encoding="utf-8")
    assert "committed=no" in record, record
    assert "not exactly" in record, f"the record has to say the files are not the named revision: {record}"


def test_the_store_is_never_a_destination(tmp_path):
    """Code goes on the application disk; the store holds the evidence (docs/hub-storage.md)."""
    repo = fake_repo(pathlib.Path(tmp_path))
    store = pathlib.Path(tmp_path) / "store"
    done = run(repo, f"--app-dir={store / 'wrangler'}", f"--store={store}")
    assert done.returncode != 0, done.stdout
    assert "is inside the store" in done.stderr, done.stderr


def test_a_dry_run_writes_nothing(tmp_path):
    repo = fake_repo(pathlib.Path(tmp_path))
    app = pathlib.Path(tmp_path) / "app"
    done = run(repo, f"--app-dir={app}", f"--store={pathlib.Path(tmp_path) / 'store'}", "--dry-run")
    assert done.returncode == 0, done.stderr
    assert "dry run" in done.stdout and "tracked file(s) would be copied" in done.stdout, done.stdout
    assert not app.exists(), "a dry run that creates the app directory is not dry"


def test_a_directory_that_is_not_the_hub_is_refused(tmp_path):
    repo = pathlib.Path(tmp_path) / "elsewhere"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / "scripts" / "deploy_hub.sh")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "not the hub")
    done = run(repo, f"--app-dir={pathlib.Path(tmp_path) / 'app'}")
    assert done.returncode != 0 and "no hub/serve.py" in done.stderr, done.stderr


def test_the_script_carries_the_measured_reason_it_exists():
    """The header is documentation a person reads under pressure; it has to keep the measurement in it."""
    text = SCRIPT.read_text(encoding="utf-8")
    for phrase in ("Issue #6", "/srv/hub-app/wrangler", "tracked files only", "REVISION", "--files-from"):
        assert phrase in text, f"the header no longer says {phrase!r}"
