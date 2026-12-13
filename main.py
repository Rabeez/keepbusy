import argparse
import os
import random
import shutil
import signal
import subprocess
import threading
import time
from argparse import Namespace
from collections.abc import Generator
from contextlib import contextmanager, suppress
from pathlib import Path
from types import FrameType

from Quartz import CoreGraphics
from rich.console import Console

console = Console()

PMSET = "/usr/bin/pmset"
CAFFEINATE = "/usr/bin/caffeinate"

# Safety cap: awake mode auto-restores normal sleep after this many seconds.
AWAKE_MAX_SECONDS = 90 * 60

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
def move_mouse() -> tuple[int, int]:
    x, y = random.randint(100, 300), random.randint(100, 300)  # noqa: S311
    # Post a real "mouse moved" HID event
    evt = CoreGraphics.CGEventCreateMouseEvent(  # pyrefly: ignore[missing-attribute]
        None,
        CoreGraphics.kCGEventMouseMoved,  # pyrefly: ignore[missing-attribute]
        (x, y),
        0,
    )
    CoreGraphics.CGEventPost(  # pyrefly: ignore[missing-attribute]
        CoreGraphics.kCGHIDEventTap,  # pyrefly: ignore[missing-attribute]
        evt,
    )
    return x, y


def run_busy(args: Namespace, stop_event: threading.Event) -> None:
    # Try a single move to trigger any permission prompts early
    try:
        x, y = move_mouse()
    except Exception as e:
        raise SystemExit(
            "Could not move mouse. On macOS, grant Accessibility access to your "
            "terminal/Python under System Settings → Privacy & Security → Accessibility.\n",
        ) from e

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
            x, y = move_mouse()
            if not args.quiet:
                console.log(f"Moved to ({x}, {y})")
            stop_event.wait(args.interval)

    console.log("Stopped.")


# ---------------------------------------------------------------------------
# awake mode: keep Mac running with the lid CLOSED via pmset disablesleep.
# caffeinate holds idle/disk/system assertions but NOT the display, so the
# internal panel still sleeps when the lid shuts (heat mitigation).
# ---------------------------------------------------------------------------
def _sleep_disabled() -> bool:
    out = subprocess.run(  # noqa: S603
        [PMSET, "-g"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    for line in out.splitlines():
        if "SleepDisabled" in line:
            return line.strip().split()[-1] == "1"
    return False


def _set_disablesleep(value: int) -> None:
    # Passwordless via a scoped sudoers rule (see setup_sudoers.sh).
    subprocess.run(  # noqa: S603
        ["/usr/bin/sudo", "-n", PMSET, "-a", "disablesleep", str(value)],
        check=True,
    )


def _start_caffeinate(keep_display: bool) -> subprocess.Popen:
    # -i idle, -m disk, -u user-active. NO -s (AC-only, ignored on battery).
    # Add -d only when the display should stay on (prevents screensaver/lock);
    # otherwise the panel is allowed to sleep (heat mitigation on lid close).
    # Works the same on battery or AC.
    flags = "-dimu" if keep_display else "-imu"
    return subprocess.Popen([CAFFEINATE, flags])  # noqa: S603


def run_stay(args: Namespace, stop_event: threading.Event) -> None:
    caffeinate_proc = _start_caffeinate(args.keep_display)
    try:
        display = "on (no screensaver/lock)" if args.keep_display else "allowed to sleep"
        console.log(
            "[bold green]Idle-sleep prevention ACTIVE[/bold green] (lid open). "
            f"Display {display}. [bold red]Ctrl-C to stop[/bold red].",
        )
        with active_session(caffeinate_proc.poll() is None):
            while not stop_event.is_set() and caffeinate_proc.poll() is None:
                stop_event.wait(30)
    finally:
        caffeinate_proc.terminate()
        try:
            caffeinate_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            caffeinate_proc.kill()
        console.log("Stopped.")


def run_awake(args: Namespace, stop_event: threading.Event) -> None:
    caffeinate_proc: subprocess.Popen | None = None
    enabled = False
    try:
        try:
            _set_disablesleep(1)
            enabled = True
        except subprocess.CalledProcessError as e:
            raise SystemExit(
                "Could not run 'sudo pmset disablesleep 1' without a password.\n"
                "Install the scoped sudoers rule first:\n"
                "    bash setup_sudoers.sh\n",
            ) from e

        sleep_disabled = _sleep_disabled()
        if not sleep_disabled:
            console.log(
                "[yellow]Warning: SleepDisabled did not read back as 1.[/yellow]",
            )

        # caffeinate is only needed to keep the display on/unlocked. The base
        # awake mode relies solely on pmset disablesleep, which already blocks
        # all sleep (lid open or closed) on battery and AC.
        if args.keep_display:
            caffeinate_proc = _start_caffeinate(keep_display=True)

        display_note = (
            "Display kept on (no screensaver/lock). "
            if args.keep_display
            else "Display allowed to sleep (heat mitigation on lid close). "
        )
        console.log(
            "[bold green]Lid-closed keep-awake ACTIVE.[/bold green] "
            "Mac will not sleep (lid open or closed) until stopped. "
            f"{display_note}"
            f"[bold]Auto-off after {AWAKE_MAX_SECONDS // 60} min.[/bold] "
            "[bold red]Ctrl-C to stop[/bold red].",
        )
        console.log(
            "If this process is killed with -9, restore manually: "
            "[cyan]sudo pmset -a disablesleep 0[/cyan]",
        )

        deadline = time.monotonic() + AWAKE_MAX_SECONDS
        with active_session(sleep_disabled):
            while not stop_event.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    console.log(
                        f"[yellow]Reached {AWAKE_MAX_SECONDS // 60} min limit; "
                        "restoring normal sleep.[/yellow]",
                    )
                    break
                stop_event.wait(min(30, remaining))
                if not args.quiet and not _sleep_disabled():
                    console.log(
                        "[yellow]SleepDisabled flipped off unexpectedly; re-enabling.[/yellow]",
                    )
                    _set_disablesleep(1)
    finally:
        if caffeinate_proc is not None:
            caffeinate_proc.terminate()
            try:
                caffeinate_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                caffeinate_proc.kill()
        if enabled:
            try:
                _set_disablesleep(0)
                console.log("Restored normal sleep (disablesleep 0).")
            except subprocess.CalledProcessError:
                console.log(
                    "[red]Failed to restore sleep. Run: sudo pmset -a disablesleep 0[/red]",
                )
        console.log("Stopped.")


# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(
        description="Keep a macOS machine awake — lid open (busy) or lid closed (awake).",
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
        type=float,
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
        help="Keep the display on and unlocked (no screensaver/lock)",
    )

    p_awake = sub.add_parser(
        "awake",
        help="Keep the Mac running with the lid CLOSED (pmset disablesleep).",
    )
    p_awake.add_argument(
        "--keep-display",
        action="store_true",
        help="Keep the display on and unlocked via caffeinate (no screensaver/lock); "
        "traps heat if the lid is closed",
    )

    args = parser.parse_args()

    # Backwards compatible: no subcommand → busy mode with defaults.
    if args.mode is None:
        args.mode = "busy"
        args.interval = default_step
        args.once = False

    stop_event = threading.Event()

    def _stop(signum: int, frame: FrameType | None) -> None:  # noqa: ARG001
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
