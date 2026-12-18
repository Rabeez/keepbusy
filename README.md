# keepbusy

Keep an Apple Silicon Mac awake on battery or AC. Use a lid-open task to prevent idle sleep, or an `awake` task to keep work running with the lid closed.

## Set up

```sh
pixi install
```

For `awake` and `awake-display`, install the one-time passwordless sudoers rule for `pmset disablesleep`:

```sh
bash setup_sudoers.sh
```

Run `busy` and the `-display` tasks from your logged-in desktop session. If prompted, grant your terminal or Python **Accessibility** access in System Settings → Privacy & Security, then rerun the task.

## Choose a task

| Command | How it works |
| --- | --- |
| `pixi run busy` | Moves the pointer every two minutes to interrupt idle sleep. Keep the lid open; shorten the interval if your idle timeout is shorter. |
| `pixi run stay` | Uses `caffeinate -i` to block idle system sleep with the lid open. The display follows normal settings. |
| `pixi run stay-display` | Uses `caffeinate -di` to block idle system and display sleep with the lid open. Refreshes desktop activity to prevent idle locking without moving the pointer. |
| `pixi run awake` | Uses `pmset disablesleep` to override lid sleep for up to 90 minutes. The display follows normal settings. |
| `pixi run awake-display` | Adds the same display assertion and activity refresh as `stay-display` to the 90-minute lid-sleep override. |
| `pixi run nvim` | Opens Neovim. |

Stop a keep-awake task with `Ctrl-C`. The `-display` tasks prevent **idle** display sleep and refresh GUI activity; they do not unlock an already locked session or override a manual lock or enforced lock policy. Use `stay-display` for an open lid if you need more than 90 minutes. Use `awake` rather than `awake-display` when the lid is closed and you don't need the display; a closed Mac can build up heat.

## Check and recover

```sh
pmset -g assertions             # look for caffeinate under PreventUserIdleDisplaySleep
pmset -g | grep SleepDisabled   # 1 = lid-sleep override enabled
```

The `awake` tasks restore normal sleep on clean exit, `Ctrl-C`, `SIGTERM`, or after 90 minutes. Only one can run at a time. If sleep was already disabled, they refuse to take over. If an `awake` task was force-killed or crashed without cleanup, first confirm no `awake` task is still running, then reset the setting:

```sh
sudo pmset -a disablesleep 0
```
