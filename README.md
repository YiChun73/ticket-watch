# ticket-watch

`watch.py` watches the oen.tw sales page for the 眺高 NYE PARTY and alerts you on macOS when tickets become available. It posts a notification, speaks an alert, and opens the event page. It only alerts and never places an order. Sales close on 2026-12-20 at 23:59:59 Taipei time, and the watcher then stops itself.

## What each run does

launchd runs `watch.py` every 60 seconds. Each run does the following:

1. Start `caffeinate -i -t 90` so the Mac does not idle-sleep while it watches. The 90-second assertion outlasts the 60-second interval, so the assertions from consecutive runs overlap.
2. Download the event page and decode the Remix turbo-stream payload inside `streamController.enqueue(...)`. The whole download has a 45-second limit.
3. Use `purchasable()` to decide whether each ticket can be bought. The rules copy the site's buy button. A ticket must be shown, published, and `buyable`, and the current time must fall between its `startedAt` and `endedAt`.
4. Count a zone as open when its ticket is purchasable and its `amount` is greater than 0. The site's zone picker uses the same rule.
5. Alert based on `open_runs` in `state.json`, which counts consecutive runs with open zones:
   - On run 1, post a notification, speak the alert, and open the event page.
   - On runs 6, 11, and 16, post the notification and speak the alert again.
   - When the open zones disappear, post `又售完了`.
6. If the sale deadline has passed or the status is `ticketSalesEnded`, run `launchctl disable` and then `launchctl bootout` on its own job.

After 15 consecutive failed runs, the watcher posts `購票監看異常`. When the page loads again, it posts `購票監看恢復`. While the page keeps failing, the watcher uses the last `closes_at` saved in `state.json` to decide whether to stop.

## Files

- `watch.py` is the watcher.
- `launchd/local.ticket-watch.plist` is a template for the launchd job. `__REPO_DIR__` stands for the directory that holds `watch.py`.
- `tests/verify.py` replaces `subprocess` with a recorder and checks the `osascript`, `say`, `open`, `launchctl`, and `caffeinate` calls across 28 scenarios.
- `tests/extra.py` checks parser edge cases and measures how long the spoken alert is.
- `tests/fixtures/event-page.html` is the sold-out event page as the site served it on 2026-12-04. Its first line records the source URL and the capture time.
- `state.json` and `watch.log` are created at run time and are not tracked.

## Run the tests

`tests/verify.py` feeds `tests/fixtures/event-page.html` through the real parser instead of downloading the page. It also gives `watch.py` a clock that is frozen at the capture time in that file. The results therefore depend on neither network access nor today's date. To test against the current page, save the page over the fixture and update the capture time in its first line.

```
/usr/bin/python3 -I tests/verify.py watch.py
/usr/bin/python3 -I tests/extra.py watch.py
```

Both scripts take the path of any version of `watch.py`. To see which scenarios an earlier fix addressed, run them against that version:

```
git log --oneline -- watch.py
git show <commit>:watch.py > /tmp/watch.old.py
/usr/bin/python3 -I tests/verify.py /tmp/watch.old.py
```

## Install and re-enable

Run these commands from the repository root. The `sed` command replaces `__REPO_DIR__` with the current directory and writes the job to `~/Library/LaunchAgents/`.

```
sed "s|__REPO_DIR__|$PWD|g" launchd/local.ticket-watch.plist > ~/Library/LaunchAgents/local.ticket-watch.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.ticket-watch.plist
```

The watcher disables its job when it stops. To use it again, run `launchctl enable gui/$(id -u)/local.ticket-watch` and delete `state.json` before you run `launchctl bootstrap`.

## History

The four commits that change `watch.py` are the four versions that were installed. Each one is dated at its install time, and its message lists what that version fixed.
