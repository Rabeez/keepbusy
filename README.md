# keepbusy

Keep your Mac awake for short bursts — either with the lid open (defeat idle sleep) or with the lid **closed** on battery, no external display needed. Handy for letting LLM agents, builds, or downloads keep running while you step away.

## Dependencies

- macOS on Apple Silicon
- [pixi](https://pixi.sh)

## Install

```sh
pixi install
```

For `awake`/`awake-display` (lid-closed) modes, install the one-time passwordless sudoers rule for `pmset disablesleep`:

```sh
bash setup_sudoers.sh
```

## Usage

```sh
pixi run awake          # lid CLOSED; won't sleep at all (auto-off after 90 min)
pixi run awake-display  # ...and keep the display on + unlocked
pixi run busy           # lid open; jiggle the mouse to defeat idle sleep
pixi run stay           # lid open; caffeinate, no mouse movement (display sleeps)
pixi run stay-display   # ...and keep the display on + unlocked
```

All tasks stop on `Ctrl-C` and work the same on battery or AC.

### What each task uses

| Task            | Lid    | `pmset disablesleep` | `caffeinate` | Mouse events | Display        |
| --------------- | ------ | -------------------- | ------------ | ------------ | -------------- |
| `awake`         | closed | ✅                   | —            | —            | sleeps         |
| `awake-display` | closed | ✅                   | ✅ (`-dimu`) | —            | on + unlocked  |
| `busy`          | open   | —                    | —            | ✅           | stays on       |
| `stay`          | open   | —                    | ✅ (`-imu`)  | —            | sleeps         |
| `stay-display`  | open   | —                    | ✅ (`-dimu`) | —            | on + unlocked  |

`caffeinate` is only used to keep the **display** on; the base `awake`/`stay`
modes don't need it. `pmset disablesleep` (the only lid-close override) needs
the sudoers rule below.

Check status / manually restore normal sleep if needed:

```sh
pmset -g | grep SleepDisabled   # "1" = awake mode active
sudo pmset -a disablesleep 0    # force restore normal sleep
```

## Safety

`awake` mode has guardrails so a forgotten task can't run your Mac flat:

- **Auto-off after 90 min** — normal sleep is restored automatically.
- **Always restores on exit** — `Ctrl-C`/`SIGTERM` cleanly re-enables sleep (and stops `caffeinate` if running).
- **Display sleeps by default** on lid close (heat mitigation) — only the machine stays awake. Use `awake-display` to override.
- **Scoped sudo** — the sudoers rule permits *only* `pmset disablesleep`, nothing else.

If the task is killed with `kill -9` (bypasses cleanup), restore manually with `sudo pmset -a disablesleep 0`.

