import argparse
import random
import signal
import threading
from argparse import Namespace
from signal import Signals
from types import FrameType

from Quartz import CoreGraphics
from rich.console import Console

console = Console()


def move_mouse() -> tuple[int, int]:
    x, y = random.randint(100, 300), random.randint(100, 300)  # noqa: S311
    # Post a real "mouse moved" HID event
    evt = CoreGraphics.CGEventCreateMouseEvent(
        None,
        CoreGraphics.kCGEventMouseMoved,
        (x, y),
        0,
    )
    CoreGraphics.CGEventPost(CoreGraphics.kCGHIDEventTap, evt)
    return x, y


def main(args: Namespace) -> None:
    stop_event = threading.Event()

    def _stop(signum: Signals, frame: FrameType | None) -> None:  # noqa: ARG001 # pyrefly: ignore
        stop_event.set()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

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
        f"Starting loop: moving to <random> every {args.interval} seconds. [bold red]Ctrl-C to stop[/bold red].",
    )

    # Sleep-driven loop: no busy waiting
    while not stop_event.is_set():
        x, y = move_mouse()
        if not args.quiet:
            console.log(f"Moved to ({x}, {y})")
        # Wait with wake-up on signal
        stop_event.wait(args.interval)

    console.log("Stopped.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Periodically move the mouse to a random position (macOS).",
    )
    parser.add_argument(
        "--interval",
        "-i",
        type=float,
        default=60.0,
        help="Seconds between moves (default: 60)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Move once and exit (for testing)",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Don't print logs when moving",
    )
    args = parser.parse_args()

    main(args)
