# keepbusy

Keep your Mac awake for short bursts — either with the lid open (defeat idle sleep) or with the lid **closed** on battery, no external display needed. Handy for letting LLM agents, builds, or downloads keep running while you step away.

## Dependencies

- macOS on Apple Silicon
- [pixi](https://pixi.sh)

## Install

```sh
pixi install
```

For `awake` (lid-closed) mode, install the one-time passwordless sudoers rule for `pmset disablesleep`:

```sh
bash setup_sudoers.sh
```

## Usage

Keep the Mac running with the lid **closed** (auto-off after 90 min, or `Ctrl-C` to stop early):

```sh
pixi run awake
```

Keep the Mac awake with the lid **open** (moves the mouse periodically):

```sh
pixi run busy
```

Keep the Mac awake with the lid **open**, without moving the mouse (plain `caffeinate -i`):

```sh
pixi run stay
```

Check status / manually restore normal sleep if needed:

```sh
pmset -g | grep SleepDisabled   # "1" = awake mode active
sudo pmset -a disablesleep 0    # force restore normal sleep
```

## Safety

`awake` mode has guardrails so a forgotten task can't run your Mac flat:

- **Auto-off after 90 min** — normal sleep is restored automatically.
- **Always restores on exit** — `Ctrl-C`/`SIGTERM` cleanly re-enables sleep and stops `caffeinate`.
- **Display still sleeps** on lid close (heat mitigation) — only the machine stays awake.
- **Scoped sudo** — the sudoers rule permits *only* `pmset disablesleep`, nothing else.

If the task is killed with `kill -9` (bypasses cleanup), restore manually with `sudo pmset -a disablesleep 0`.

