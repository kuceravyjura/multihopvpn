#!/usr/bin/env python3
"""Run a pinned release with durable checkpoints and explicit reconciliation."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import signal
import stat
import subprocess
import sys
import tempfile


DEFAULT_ROOT = Path.home() / ".local/state/homelab-release"
IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9-]{0,47}\Z")
REVISION = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
TERMINAL = {"complete", "rolled-back", "aborted"}
UNCERTAIN = {"running", "interrupted", "failed"}


class ReleaseError(Exception):
    pass


class Busy(ReleaseError):
    pass


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sync_directory(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def atomic_write(path, data, mode=0o600):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            if os.name == "posix":
                os.fchmod(output.fileno(), mode)
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, path)
        sync_directory(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode()


def unique_fields(pairs):
    fields = {}
    for name, value in pairs:
        if name in fields:
            raise ReleaseError("Duplicate JSON field")
        fields[name] = value
    return fields


def decode_json(raw):
    try:
        return json.loads(raw, object_pairs_hook=unique_fields)
    except (UnicodeError, ValueError) as error:
        raise ReleaseError("Invalid JSON") from error


def named(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value)


def fields(value, required, optional=()):
    return isinstance(value, dict) and set(required) <= value.keys() <= set(required) | set(optional)


def command_spec(value):
    if not fields(value, ("argv", "cwd", "timeout_seconds")):
        raise ReleaseError("Commands require argv, cwd and timeout_seconds")
    argv, cwd, timeout = value["argv"], value["cwd"], value["timeout_seconds"]
    if not isinstance(argv, list) or not argv or not argv[0] or any(
        not isinstance(arg, str) or "\0" in arg for arg in argv
    ):
        raise ReleaseError("Expected a nonempty array of argv strings")
    if not Path(argv[0]).is_absolute() and not argv[0].startswith("./"):
        raise ReleaseError("Executable must use an absolute path or start with ./")
    if not isinstance(cwd, str) or not cwd or "\\" in cwd or ":" in cwd or "\0" in cwd:
        raise ReleaseError("Command cwd must be relative to the checkout")
    relative = PurePosixPath(cwd)
    if relative.is_absolute() or ".." in relative.parts:
        raise ReleaseError("Command cwd must be relative to the checkout")
    if type(timeout) is not int or not 1 <= timeout <= 86400:
        raise ReleaseError("Command timeout_seconds must be an integer from 1 to 86400")


def load_plan(raw):
    plan = decode_json(raw)
    if not fields(plan, ("version", "id", "environment", "checkout", "revision", "phases")):
        raise ReleaseError("Invalid release plan fields")
    if type(plan["version"]) is not int or plan["version"] != 1 or not named(plan["id"]):
        raise ReleaseError("Expected a version 1 plan and a valid release ID")
    if plan["environment"] not in ("staging", "production"):
        raise ReleaseError("Expected staging or production environment")
    if not isinstance(plan["checkout"], str) or not Path(plan["checkout"]).is_absolute():
        raise ReleaseError("Checkout must be an absolute path")
    if not isinstance(plan["revision"], str) or not REVISION.fullmatch(plan["revision"]):
        raise ReleaseError("Revision must be a full lowercase Git commit ID")
    if not isinstance(plan["phases"], list) or not plan["phases"]:
        raise ReleaseError("A release needs a baseline check phase")
    seen = set()
    for index, phase in enumerate(plan["phases"]):
        if not fields(phase, ("id", "check"), ("apply", "rollback_check")):
            raise ReleaseError("Invalid phase fields")
        if not named(phase["id"]) or phase["id"] in seen:
            raise ReleaseError("Each phase needs a distinct valid ID")
        seen.add(phase["id"])
        if index == 0 and "apply" in phase:
            raise ReleaseError("The first phase must be a read-only baseline check")
        if "rollback_check" in phase and "apply" not in phase:
            raise ReleaseError("Only an apply phase can have a rollback check")
        commands = [phase[key] for key in ("apply", "check", "rollback_check") if key in phase]
        for command in commands:
            command_spec(command)
        if len({(tuple(command["argv"]), command["cwd"]) for command in commands}) != len(commands):
            raise ReleaseError("Apply, postcheck and rollback check must be distinct commands")
    return plan


def private_dir(path):
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode):
        raise ReleaseError("Release state must be a real directory")
    if os.name == "posix" and (metadata.st_uid != os.getuid() or metadata.st_mode & 0o077):
        raise ReleaseError("Release directories must be owned by the controller user and private (0700)")


def make_root(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_dir(path)
    sync_directory(path.parent)


@contextmanager
def controller_lock(root):
    make_root(root)
    flags = os.O_RDWR | os.O_CREAT
    if os.name == "posix":
        flags |= os.O_NOFOLLOW
    fd = os.open(root / "controller.lock", flags, 0o600)
    with os.fdopen(fd, "r+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise Busy("Another release controller holds the lock") from error
        else:
            import fcntl

            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise Busy("Another release controller holds the lock") from error
        yield


def production_root(plan, root):
    if plan["environment"] == "production" and (sys.platform != "linux" or root != DEFAULT_ROOT):
        raise ReleaseError("Production requires the fixed default state directory on Linux/WSL")


def git(checkout, *args, expected=0):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    result = subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", *args],
        cwd=checkout, env=env, capture_output=True, timeout=30,
    )
    if result.returncode != expected:
        raise ReleaseError("Git could not verify the checkout; use a dedicated detached checkout")
    return result.stdout


def working_directory(checkout, command):
    directory = (checkout / command["cwd"]).resolve(strict=True)
    if not directory.is_dir() or not directory.is_relative_to(checkout):
        raise ReleaseError("Command working directory must stay inside the checkout")
    return directory


def command_location(checkout, spec):
    cwd = working_directory(checkout, spec)
    argv = list(spec["argv"])
    if argv[0].startswith("./"):
        executable = (cwd / argv[0]).resolve(strict=True)
        if not executable.is_relative_to(checkout):
            raise ReleaseError("Checkout-relative executable must stay inside the checkout")
        argv[0] = str(executable)
    return cwd, argv


def verify_checkout(plan, root):
    checkout = Path(plan["checkout"]).resolve(strict=True)
    if checkout != Path(plan["checkout"]):
        raise ReleaseError("Use the canonical checkout path without symlinks")
    if root.resolve().is_relative_to(checkout):
        raise ReleaseError("Release state must be outside the checkout")
    if git(checkout, "rev-parse", "--show-prefix").strip():
        raise ReleaseError("Checkout path must be the repository root")
    git(checkout, "symbolic-ref", "--quiet", "HEAD", expected=1)
    if git(checkout, "rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii") != plan["revision"]:
        raise ReleaseError("Checkout revision differs from the approved plan")
    tracked = git(checkout, "ls-files", "-v", "--stage", "-z").split(b"\0")
    if any(entry and not entry.startswith((b"H 100644 ", b"H 100755 ", b"H 120000 ")) for entry in tracked):
        raise ReleaseError("Checkout contains hidden index entries, submodules or unresolved conflicts")
    if git(checkout, "status", "--porcelain=v1", "--untracked-files=all", "--ignored=matching"):
        raise ReleaseError("Checkout contains tracked changes, untracked files or ignored files")
    return checkout


def save_state(directory, state):
    atomic_write(directory / "state.json", json_bytes(state))


def prepare(root, source):
    raw = source.read_bytes()
    plan = load_plan(raw)
    production_root(plan, root)
    checkout = verify_checkout(plan, root)
    for phase in plan["phases"]:
        for action in ("apply", "check", "rollback_check"):
            if action in phase:
                command_location(checkout, phase[action])
    digest = hashlib.sha256(raw).hexdigest()
    with controller_lock(root):
        directory = root / plan["id"]
        if directory.exists():
            raise ReleaseError("Release ID already exists")
        staging = Path(tempfile.mkdtemp(dir=root, prefix=".prepare-"))
        try:
            (staging / "logs").mkdir(mode=0o700)
            atomic_write(staging / "plan.json", raw, 0o400)
            save_state(staging, {
                "plan_sha256": digest, "environment": plan["environment"], "revision": plan["revision"],
                "status": "ready", "next_phase": 0, "attempts": [], "resolutions": [],
            })
            staging.rename(directory)
            sync_directory(root)
        finally:
            if staging.exists():
                print("Preparation artifacts remain in a private .prepare-* directory", file=sys.stderr)
    return plan["id"], digest


def load_release(root, release_id):
    if not named(release_id):
        raise ReleaseError("Invalid release ID")
    directory = root / release_id
    private_dir(root)
    private_dir(directory)
    raw = (directory / "plan.json").read_bytes()
    state = decode_json((directory / "state.json").read_bytes())
    digest = hashlib.sha256(raw).hexdigest()
    if digest != state["plan_sha256"]:
        raise ReleaseError("Plan snapshot differs from the prepared plan")
    plan = load_plan(raw)
    if plan["id"] != release_id or any(plan[key] != state[key] for key in ("environment", "revision")):
        raise ReleaseError("Plan snapshot conflicts with its release record")
    production_root(plan, root)
    return directory, plan, state


def confirm(plan, digest, operation, reference):
    if not reference.strip() or not reference.isprintable() or len(reference) > 500:
        raise ReleaseError("Provide a short operator approval or reconciliation reference")
    if plan["environment"] != "production":
        return
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ReleaseError("Production confirmation requires the owner's interactive terminal")
    if operation != "approve":
        print("Confirm the previous controller and its remote commands have stopped before reconciling.")
    phrase = f"{operation} {plan['id']} {digest}"
    print(f"Commit {plan['revision']}\nReference {reference}\nType {phrase}")
    if input("> ") != phrase:
        raise ReleaseError("Production confirmation did not match")


def approve(root, release_id, reference):
    with controller_lock(root):
        directory, plan, state = load_release(root, release_id)
        record = directory / "approval.json"
        if plan["environment"] != "production" or record.exists() or state["status"] != "ready" or state["attempts"]:
            raise ReleaseError("Approval is only available for a newly prepared production plan")
        verify_checkout(plan, root)
        confirm(plan, state["plan_sha256"], "approve", reference)
        atomic_write(record, json_bytes({
            "plan_sha256": state["plan_sha256"], "revision": plan["revision"], "release_id": release_id,
            "reference": reference, "approved_at": timestamp(),
        }), 0o400)


def check_approval(directory, plan, state):
    if plan["environment"] == "production":
        record_path = directory / "approval.json"
        if not record_path.is_file():
            raise ReleaseError("This production plan needs explicit owner approval")
        record = decode_json(record_path.read_bytes())
        if (record["plan_sha256"], record["revision"], record["release_id"]) != (
            state["plan_sha256"], plan["revision"], plan["id"],
        ) or not record["reference"] or not record["approved_at"]:
            raise ReleaseError("Approval does not match the prepared plan")


def check_other_releases(root, plan):
    for other in root.iterdir():
        if other.name == plan["id"] or not named(other.name) or not other.is_dir():
            continue
        state = decode_json((other / "state.json").read_bytes())
        if state["environment"] != plan["environment"] or state["status"] in TERMINAL:
            continue
        if state["status"] in UNCERTAIN or state["attempts"]:
            raise ReleaseError(f"Release {other.name} holds this environment until it is reconciled or completed")


def mark_interrupted(directory, state):
    if state["status"] != "running":
        return
    state["status"] = "interrupted"
    attempt = state["attempts"][-1]
    if attempt["outcome"] == "started":
        attempt.update(outcome="interrupted", observed_at=timestamp())
    save_state(directory, state)


def stop_command(process):
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        process.kill()
    return process.wait(timeout=15)


def execute(root, directory, plan, state, phase, action, spec_key):
    spec = phase[spec_key]
    checkout = verify_checkout(plan, root)
    cwd, argv = command_location(checkout, spec)
    logs = directory / "logs"
    private_dir(logs)
    filename = f"{len(state['attempts']) + 1:03d}-{phase['id']}-{action}.log"
    attempt = {"phase": phase["id"], "action": action, "log": filename, "started_at": timestamp(), "outcome": "started"}
    state["attempts"].append(attempt)
    state["status"] = "running"
    # A controller can die between starting the command and seeing its result.
    save_state(directory, state)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    outcome = "launch-error"
    returncode = None
    fd = os.open(logs / filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as log:
        sync_directory(logs)
        try:
            process = subprocess.Popen(
                argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=os.name == "posix",
            )
        except OSError as error:
            log.write(f"Could not launch command ({type(error).__name__})\n".encode())
        else:
            try:
                returncode = process.wait(timeout=spec["timeout_seconds"])
                outcome = "succeeded" if returncode == 0 else "failed"
            except subprocess.TimeoutExpired:
                returncode = stop_command(process)
                outcome = "timed-out"
            except BaseException:
                stop_command(process)
                raise
        log.flush()
        os.fsync(log.fileno())
    attempt.update(outcome=outcome, returncode=returncode, finished_at=timestamp())
    if outcome != "succeeded":
        state["status"] = "failed"
    save_state(directory, state)
    if outcome != "succeeded":
        raise ReleaseError(f"{phase['id']} {action} {outcome}; inspect private log {filename} and reconcile")


def advance(directory, plan, state):
    state["next_phase"] += 1
    state["status"] = "complete" if state["next_phase"] == len(plan["phases"]) else "ready"
    save_state(directory, state)


def check_ready(root, directory, plan, state):
    if state["status"] != "ready":
        raise ReleaseError(f"Release is {state['status']}; inspect status before continuing")
    check_approval(directory, plan, state)
    check_other_releases(root, plan)
    return verify_checkout(plan, root)


def run_worker(root, release_id, *, local):
    with controller_lock(root):
        directory, plan, state = load_release(root, release_id)
        if local and plan["environment"] != "staging":
            raise ReleaseError("Foreground runs are available for staging only")
        if not local and (sys.platform != "linux" or not os.environ.get("INVOCATION_ID")):
            raise ReleaseError("Use start to launch the systemd worker")
        mark_interrupted(directory, state)
        checkout = check_ready(root, directory, plan, state)
        if not local and Path(__file__).resolve() != checkout / "scripts/release-runner.py":
            raise ReleaseError("The detached worker must come from the pinned checkout")
        for phase in plan["phases"][state["next_phase"]:]:
            if "apply" in phase:
                execute(root, directory, plan, state, phase, "apply", "apply")
            execute(root, directory, plan, state, phase, "check", "check")
            advance(directory, plan, state)


def start(root, release_id):
    if sys.platform != "linux":
        raise ReleaseError("Detached start requires systemd on Linux/WSL; use run-local for staging fixtures")
    with controller_lock(root):
        directory, plan, state = load_release(root, release_id)
        mark_interrupted(directory, state)
        checkout = check_ready(root, directory, plan, state)
        runner = checkout / "scripts/release-runner.py"
        if not runner.is_file() or runner.is_symlink():
            raise ReleaseError("The pinned checkout needs scripts/release-runner.py")
    unit = unit_name(release_id)
    result = subprocess.run([
        "systemd-run", "--user", "--collect", f"--unit={unit}", "--service-type=exec",
        "--property=Restart=no", "--property=KillMode=control-group", "--property=UMask=0077",
        "--property=TimeoutStopSec=15s", "--", sys.executable, str(runner),
        "--state-root", str(root), "_worker", release_id,
    ], capture_output=True, timeout=30)
    if result.returncode:
        raise ReleaseError("systemd could not start the release; inspect the user service manager")
    return unit


def unit_name(release_id):
    return f"homelab-release-{release_id}.service"


def check_unit_stopped(plan):
    if plan["environment"] == "production":
        unit = unit_name(plan["id"])
        result = subprocess.run([
            "systemctl", "--user", "list-units", "--all", "--plain", "--no-legend", "--no-pager", unit,
        ], capture_output=True, timeout=30)
        units = [line.split(maxsplit=3) for line in result.stdout.strip().splitlines()]
        if result.returncode or any(
            len(row) < 3 or row[0] != unit.encode() or row[2] not in (b"inactive", b"failed") for row in units
        ):
            raise ReleaseError("Confirm the previous systemd release service has stopped before reconciling")


def reconcile(root, release_id, outcome, reference):
    with controller_lock(root):
        directory, plan, state = load_release(root, release_id)
        mark_interrupted(directory, state)
        paused = state["status"] == "ready" and state["attempts"]
        if state["status"] not in UNCERTAIN and not (paused and outcome == "abort"):
            raise ReleaseError("Release has no unresolved phase for this reconciliation")
        check_approval(directory, plan, state)
        check_unit_stopped(plan)
        phase = plan["phases"][state["next_phase"]]
        if outcome == "rolled-back" and (
            "rollback_check" not in phase or not any(
                attempt["phase"] == phase["id"] and attempt["action"] == "apply" for attempt in state["attempts"]
            )
        ):
            raise ReleaseError("Rollback requires an attempted apply and a pinned rollback check for this phase")
        confirm(plan, state["plan_sha256"], outcome, reference)
        resolution = {"phase": phase["id"], "outcome": outcome, "reference": reference, "requested_at": timestamp()}
        state["resolutions"].append(resolution)
        save_state(directory, state)
        if outcome == "verified":
            execute(root, directory, plan, state, phase, "reconcile-check", "check")
            resolution["confirmed_at"] = timestamp()
            advance(directory, plan, state)
            return
        if outcome == "rolled-back":
            execute(root, directory, plan, state, phase, "rollback-check", "rollback_check")
        resolution["confirmed_at"] = timestamp()
        state["status"] = "rolled-back" if outcome == "rolled-back" else "aborted"
        save_state(directory, state)


def get_status(root, release_id):
    directory, plan, state = load_release(root, release_id)
    if state["status"] == "running":
        try:
            with controller_lock(root):
                directory, plan, state = load_release(root, release_id)
                mark_interrupted(directory, state)
        except Busy:
            pass
    phase_index = state["next_phase"]
    return dict(state, id=release_id, next_phase_id=(
        plan["phases"][phase_index]["id"] if phase_index < len(plan["phases"]) else None
    ), private_logs=str(directory / "logs"), approval_recorded=(directory / "approval.json").is_file())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-root", type=Path, default=DEFAULT_ROOT)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare", help="Snapshot and validate a plan without running its commands").add_argument(
        "plan", type=Path,
    )
    for command, description in (
        ("approve", "Record explicit owner approval for a production plan"),
        ("start", "Launch a detached systemd user service"),
        ("run-local", "Run a staging plan in the foreground"),
        ("status", "Show checkpoints and private log paths"),
        ("reconcile", "Verify a manually reconciled phase or abandon the release"),
        ("_worker", "Systemd service entry point"),
    ):
        sub = commands.add_parser(command, help=description)
        sub.add_argument("release_id")
        if command in ("approve", "reconcile"):
            sub.add_argument("--reference", required=True)
        if command == "reconcile":
            sub.add_argument("--outcome", required=True, choices=("verified", "rolled-back", "abort"))
    args = parser.parse_args()
    if os.name == "posix":
        os.umask(0o077)
    root = Path(os.path.abspath(args.state_root.expanduser()))
    try:
        if args.command == "prepare":
            release_id, digest = prepare(root, args.plan)
            print(f"Prepared {release_id}, plan SHA-256 {digest}")
        elif args.command == "approve":
            approve(root, args.release_id, args.reference)
            print(f"Approved {args.release_id}")
        elif args.command == "start":
            print(start(root, args.release_id))
        elif args.command == "status":
            print(json_bytes(get_status(root, args.release_id)).decode(), end="")
        elif args.command == "reconcile":
            reconcile(root, args.release_id, args.outcome, args.reference)
            print(f"Recorded reconciliation for {args.release_id}")
        else:
            run_worker(root, args.release_id, local=args.command == "run-local")
            print(f"Completed {args.release_id}")
    except ReleaseError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, subprocess.TimeoutExpired, KeyError, TypeError, IndexError, EOFError) as error:
        print(f"Release controller could not continue ({type(error).__name__}); inspect its private state", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Release controller interrupted; inspect status before continuing", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
