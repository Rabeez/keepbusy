import argparse
import fcntl
import math
import os
import random
import shutil
import signal
import subprocess
import threading
import time
from argparse import Namespace
from collections.abc import Generator
from contextlib import contextmanager, nullcontext, suppress
from pathlib import Path
from types import FrameType

from Quartz import CoreGraphics
from rich.console import Console

console = Console()

PMSET = "/usr/bin/pmset"
CAFFEINATE = "/usr/bin/caffeinate"

# Safety cap: awake mode auto-restores normal sleep after this many seconds.
AWAKE_MAX_SECONDS = 90 * 60
DISPLAY_ACTIVITY_SECONDS = 5
HEALTH_CHECK_SECONDS = 10

# OmniBar reads PID files here. The recorded start time rules out reused PIDs.
STATUS_DIR = Path.home() / "Library/Caches/keepbusy/active"


@contextmanager
def active_session(active: bool = True) -> Generator[None]:
    marker = None
    if active:
        try:
            pid = os.getpid()
            started = subprocess.check_output(  # noqa: S603 — fixed executable and own PID
                ["/bin/ps", "-p", str(pid), "-o", "lstart="],
                env={"LC_ALL": "C"},
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2,
            ).strip()
            if started:
                STATUS_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
                marker = STATUS_DIR / str(pid)
                marker.write_text(started + "\n", encoding="utf-8")
        except (OSError, subprocess.SubprocessError):
            pass  # Status reporting must not interfere with sleep prevention.
    try:
        yield
    finally:
        if marker is not None:
            with suppress(OSError):
                marker.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# busy mode: fake HID activity to defeat *idle* sleep (lid open).
# ---------------------------------------------------------------------------
def _require_gui_input() -> None:
    if not (
        CoreGraphics.CGPreflightPostEventAccess()  # pyrefly: ignore[missing-attribute]
        or CoreGraphics.CGRequestPostEventAccess()  # pyrefly: ignore[missing-attribute]
    ):
        raise SystemExit(
            "Cannot post macOS activity events. Grant Accessibility access to your "
            "terminal/Python in System Settings → Privacy & Security, then retry "
            "from the logged-in desktop session.",
        )


def _post_mouse_moved(point: tuple[float, float]) -> None:
    event = CoreGraphics.CGEventCreateMouseEvent(  # pyrefly: ignore[missing-attribute]
        None,
        CoreGraphics.kCGEventMouseMoved,  # pyrefly: ignore[missing-attribute]
        point,
        0,
    )
    if event is None:
        raise SystemExit("Could not create an activity event in this desktop session.")
    CoreGraphics.CGEventPost(  # pyrefly: ignore[missing-attribute]
        CoreGraphics.kCGHIDEventTap,  # pyrefly: ignore[missing-attribute]
        event,
    )


def move_mouse() -> tuple[int, int]:
    x, y = random.randint(100, 300), random.randint(100, 300)  # noqa: S311
    _post_mouse_moved((x, y))
    return x, y


def _refresh_gui_activity() -> None:
    # A display assertion doesn't reset the session's input-idle timer.
    # Post at the current position (no click, keypress, or pointer jump).
    idle = CoreGraphics.CGEventSourceSecondsSinceLastEventType(  # pyrefly: ignore[missing-attribute]
        CoreGraphics.kCGEventSourceStateCombinedSessionState,  # pyrefly: ignore[missing-attribute]
        CoreGraphics.kCGAnyInputEventType,  # pyrefly: ignore[missing-attribute]
    )
    if idle >= DISPLAY_ACTIVITY_SECONDS:
        event = CoreGraphics.CGEventCreate(None)  # pyrefly: ignore[missing-attribute]
        if event is None:
            raise SystemExit("Could not read the pointer in this desktop session.")
        point = CoreGraphics.CGEventGetLocation(event)  # pyrefly: ignore[missing-attribute]
        _post_mouse_moved((point.x, point.y))


def run_busy(args: Namespace, stop_event: threading.Event) -> None:
    _require_gui_input()
    x, y = move_mouse()

    if args.once:
        if not args.quiet:
            console.log(f"Moved to ({x}, {y}) once.")
        return

    console.log(
        f"Starting loop: moving to <random> every {args.interval} seconds. "
        "[bold red]Ctrl-C to stop[/bold red].",
    )

    # Sleep-driven loop: no busy waiting
    with active_session():
        while not stop_event.is_set():
            if not args.quiet:
                console.log(f"Moved to ({x}, {y})")
            if stop_event.wait(args.interval):
                break
            x, y = move_mouse()

    console.log("Stopped.")


# ---------------------------------------------------------------------------
# Power assertions for lid-open idle sleep and the lid-closed pmset override.
# ---------------------------------------------------------------------------
def _sleep_disabled() -> bool:
    out = subprocess.run(  # noqa: S603
        [PMSET, "-g"],
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    ).stdout
    for line in out.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] == "SleepDisabled" and fields[1] in {"0", "1"}:
            return fields[1] == "1"
    raise SystemExit("Could not verify SleepDisabled in pmset output.")


def _set_disablesleep(value: int) -> None:
    # Passwordless via a scoped sudoers rule (see setup_sudoers.sh).
    subprocess.run(  # noqa: S603
        ["/usr/bin/sudo", "-n", PMSET, "-a", "disablesleep", str(value)],
        check=True,
    )


@contextmanager
def _caffeinate(keep_display: bool) -> Generator[subprocess.Popen]:
    # -i and -d work on battery and AC. -s is AC-only, and -u alone
    # expires after five seconds. -w also releases assertions if Python dies.
    flags = "-di" if keep_display else "-i"
    proc = subprocess.Popen(  # noqa: S603
        [CAFFEINATE, flags, "-w", str(os.getpid())], start_new_session=True,
    )
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def _check_caffeinate(proc: subprocess.Popen | None) -> None:
    if proc is not None and (status := proc.poll()) is not None:
        raise SystemExit(f"caffeinate exited unexpectedly (status {status}); stopping.")


@contextmanager
def _lid_sleep_override() -> Generator[None]:
    # Prevent two awake tasks from toggling the same global setting.
    lock_path = STATUS_DIR.parent / "awake.lock"
    lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise SystemExit("An awake task is already running.") from e
        if _sleep_disabled():
            raise SystemExit(
                "Sleep is already disabled. Check for another tool or a stale setting "
                "before running awake. To reset it: sudo pmset -a disablesleep 0",
            )
        try:
            _set_disablesleep(1)
        except subprocess.CalledProcessError as e:
            raise SystemExit(
                "Could not run 'sudo pmset -a disablesleep 1' without a password. "
                "Install the scoped sudoers rule: bash setup_sudoers.sh",
            ) from e
        try:
            if not _sleep_disabled():
                raise SystemExit("pmset did not enable SleepDisabled; stopping.")
            yield
        finally:
            try:
                _set_disablesleep(0)
                if _sleep_disabled():
                    raise SystemExit("SleepDisabled is still set. Run: sudo pmset -a disablesleep 0")
            except subprocess.SubprocessError as e:
                raise SystemExit("Could not restore sleep. Run: sudo pmset -a disablesleep 0") from e
            console.log("Restored normal sleep (disablesleep 0).")


def _display_note(keep_display: bool) -> str:
    if keep_display:
        return "Preventing idle display sleep and refreshing desktop activity."
    return "Display follows normal sleep settings."


def run_stay(args: Namespace, stop_event: threading.Event) -> None:
    if args.keep_display:
        _require_gui_input()
    with _caffeinate(args.keep_display) as proc, active_session():
        console.log(
            "[bold green]Preventing idle sleep[/bold green] (lid open). "
            f"{_display_note(args.keep_display)} [bold red]Ctrl-C to stop[/bold red].",
        )
        while not stop_event.is_set():
            _check_caffeinate(proc)
            if args.keep_display:
                _refresh_gui_activity()
            stop_event.wait(DISPLAY_ACTIVITY_SECONDS if args.keep_display else HEALTH_CHECK_SECONDS)
    console.log("Stopped.")


def run_awake(args: Namespace, stop_event: threading.Event) -> None:
    if args.keep_display:
        _require_gui_input()
    power = _caffeinate(keep_display=True) if args.keep_display else nullcontext()
    with _lid_sleep_override(), power as proc, active_session():
        console.log(
            "[bold green]Sleep override active[/bold green] (lid open or closed). "
            f"{_display_note(args.keep_display)} "
            f"[bold]Auto-off after {AWAKE_MAX_SECONDS // 60} min.[/bold] "
            "[bold red]Ctrl-C to stop[/bold red].",
        )
        console.log(
            "If killed with -9, restore manually: [cyan]sudo pmset -a disablesleep 0[/cyan]",
        )
        deadline = time.monotonic() + AWAKE_MAX_SECONDS
        next_check = time.monotonic() + HEALTH_CHECK_SECONDS
        while not stop_event.is_set():
            now = time.monotonic()
            if now >= deadline:
                console.log("[yellow]Time limit reached; restoring normal sleep.[/yellow]")
                break
            if now >= next_check:
                if not _sleep_disabled():
                    if not args.quiet:
                        console.log("[yellow]SleepDisabled flipped off; re-enabling.[/yellow]")
                    _set_disablesleep(1)
                    if not _sleep_disabled():
                        raise SystemExit("Could not re-enable SleepDisabled; stopping.")
                next_check = now + HEALTH_CHECK_SECONDS
            _check_caffeinate(proc)
            delay = min(deadline, next_check) - time.monotonic()
            if args.keep_display:
                _refresh_gui_activity()
                delay = min(delay, DISPLAY_ACTIVITY_SECONDS)
            stop_event.wait(max(0, delay))
    console.log("Stopped.")


def _positive_seconds(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("interval must be a finite positive number of seconds")
    return value


# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(
        description="Keep a Mac awake on battery or AC, with optional display protection.",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Reduce logging",
    )
    sub = parser.add_subparsers(dest="mode")

    default_step = 120.0
    p_busy = sub.add_parser(
        "busy",
        help="Move the mouse periodically to defeat idle sleep (lid open).",
    )
    p_busy.add_argument(
        "--interval",
        "-i",
        type=_positive_seconds,
        default=default_step,
        help=f"Seconds between moves (default: {default_step:.1f})",
    )
    p_busy.add_argument(
        "--once",
        action="store_true",
        help="Move once and exit (for testing)",
    )

    p_stay = sub.add_parser(
        "stay",
        help="Prevent idle sleep via caffeinate, no mouse movement (lid open).",
    )
    p_stay.add_argument(
        "--keep-display",
        action="store_true",
        help="Add a display assertion and refresh idle activity at the current pointer position.",
    )

    p_awake = sub.add_parser(
        "awake",
        help="Override lid sleep with pmset disablesleep for up to 90 minutes.",
    )
    p_awake.add_argument(
        "--keep-display",
        action="store_true",
        help="Add a display assertion and refresh idle activity. Use with the lid open when possible.",
    )

    args = parser.parse_args()

    # Backwards compatible: no subcommand → busy mode with defaults.
    if args.mode is None:
        args.mode = "busy"
        args.interval = default_step
        args.once = False

    stop_event = threading.Event()

    def _stop(_signum: int, _frame: FrameType | None) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    if args.mode == "awake":
        if not shutil.which("pmset"):
            raise SystemExit("pmset not found; awake mode is macOS-only.")
        run_awake(args, stop_event)
    elif args.mode == "stay":
        run_stay(args, stop_event)
    else:
        run_busy(args, stop_event)


if __name__ == "__main__":
    main()
