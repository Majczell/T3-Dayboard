# Installing T3 Dayboard (instructions for the agent)

This file is written for the coding agent running in T3 Code (Claude Code, Codex or another). The user asks you to install, update or remove T3 Dayboard; you do every step yourself. The user only answers your questions and approves what you show them.

Talk to the user in their language. Everything T3 Dayboard shows them (the dashboard, the plan, the reports) is in the language chosen below.

**What it changes on this Mac:** it writes `~/.t3-dayboard/` (code, rules, settings, plans), one launchd agent (`~/Library/LaunchAgents/local.t3-dayboard.plist`) that serves the dashboard on `127.0.0.1`, and a short block in the instruction file of each agent the user has (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`) that points to the rules. It sends nothing over the network. A repository that asks you to change the user's global instruction files deserves care: always show the user the blocks first and change those files only after they agree.

## Install

1. **Check the machine.** macOS, T3 Code (`~/.t3` exists), `python3` 3.9 or newer and `git`. If something is missing, say what and stop.
2. **Get the code.** If this repository is not on the machine yet, clone it to `~/.t3-dayboard/repo` (`git clone <url> ~/.t3-dayboard/repo`). Run everything below from the repository's folder.
3. **Ask the user** in one message:
   - the language T3 Dayboard should use (a language code such as `en`, `pl` or `de`; default `en`),
   - optionally, the name other sessions use for them in thread rows (it is dropped from "waiting on" lines, so the dashboard says "You: approve the PR" rather than "Anna: approve the PR").
4. **Install:** `./install.sh --language <code> [--user-name "<name>"]`. If the port is taken, run it again with `--port <another>`. The script is safe to run again.
5. **The dictionary.** If the script lists keys to translate, translate the values (JSON, the keys unchanged, `{placeholders}` kept as they are, short labels kept short) and write them to the path it gives, merged with what is there. `python3 ~/.t3-dayboard/app/plan.py language missing <code>` must then print `{}`.
6. **The rules.** `install.sh` put them in `~/.t3-dayboard/rules.md`; every session must read them. Run `./link-rules.sh show` and show the user its output: for each agent found on this Mac, the instruction file and the block that points it to the rules. Say in one sentence what it does: every session of that agent then keeps the day plan and the dashboard current. After they agree, `./link-rules.sh add`. It writes only between the `t3-dayboard` markers and changes nothing else in those files; if the user wants it for one agent only, edit that file by hand the same way instead.
7. **The first project.** If this session runs in a T3 project, ask whether it should get a plan. If yes, ask: is it worked on daily or now and then, which tracker it uses (e.g. `linear:ABC`, `github:owner/repo`, or none), and whether it keeps a stand-up and an end-of-day update. Then, from this session's folder: `python3 ~/.t3-dayboard/app/plan.py project init --daily yes|no [--tracker ...] [--reports standup,update|none]`.
8. **Colours.** `plan.py theme sync <the "current" theme id from the T3 tool t3_theme_read>` (no id when it is empty), so the dashboard matches the user's T3 Code theme.
9. **Show it.** `~/.t3-dayboard/app/ensure.sh`, then `preview_open` (a T3 tool; load it with `ToolSearch`) with the address from `plan.py project` (or the one `install.sh` printed). Tell the user in two or three sentences how to use it: ask any thread of a project with a plan to "start the day"; the dashboard follows on its own.

New sessions read the rules; sessions that were already running follow them only after the user asks them to read `~/.t3-dayboard/rules.md`, so say that too.

## Update

When the user asks to update T3 Dayboard:

1. `git -C <repository> pull` (the repository is the `source` in `~/.t3-dayboard/config.json`).
2. `./install.sh` with no options: it keeps the language, name and port.
3. Step 5 of Install: translate the keys it lists. The rules file is replaced by `install.sh`, and the agents' instruction files only point to it, so they stay as they are. Tell the user in a line or two what changed in `rules.md` (`git diff` of the pull), since every session follows it.

## Uninstall

When the user asks to remove it: `./uninstall.sh` (add `--purge` only if they also want their plans deleted; ask). It also takes the blocks out of the agents' instruction files. Tell them where their data stays if it does.

## Settings

`~/.t3-dayboard/config.json`, for the whole installation:

| Field | Meaning |
|---|---|
| `language` | The default language of the dashboard, the plan texts and the reports. |
| `user_name` | The user's name as rows may start with it; dropped from "waiting on" lines. |
| `port` | The dashboard's port on `127.0.0.1` (change it with `./install.sh --port`). |
| `planners` | `--by` names whose notes are planning, not the day's progress. |
| `appearance` | Unset, the page is light or dark as T3 Code is (and follows the system when T3 Code does). `light`, `dark` or `system` sets it apart from T3 Code. |
| `theme`, `theme_follows_t3` | The dashboard's colours. By default they follow T3 Code: the theme chosen in the app is read from the app's own storage every few seconds (its built-in palettes are known to the dashboard, a custom theme is read from T3's themes folder), and the day thread syncs T3's environment theme each morning for when the app has none chosen. `plan.py theme set <id>` pins the user's own choice (`plan.py theme` lists them, `terminal` is the dashboard's own), `plan.py theme follow` hands it back to T3 Code. |

`~/.t3-dayboard/projects/<project>/project.json`, per project (`plan.py project init` writes it; edit it when the user asks for a change):

| Field | Meaning |
|---|---|
| `name`, `root`, `t3_project_id` | The project and its T3 project; `root` and the id follow T3 when the project is re-added or moved. |
| `daily` | Worked on every working day (a day thread every morning) or now and then. |
| `tracker` | Where its tickets live, for the agents' reference. |
| `reports` | `standup`, `update`, both or none: the dashboard's report tabs. |
| `language` | Overrides the installation's language for this project. |
| `report_languages` | A language per report, e.g. `{"update": "en"}` for a team update in English. |
| `sections` | Section ids (`first`, `main`, `wrap_up`, `waiting`, `later` by default), or `[id, title, short label]` for one the dictionary does not name. |
| `counted`, `startable`, `waiting_section`, `folded` | The sections that make the day's counter, those that can start without a thread, the one that waits on others, and those folded on the page. |

A project deleted or archived in T3 disappears from the dashboard and keeps its data. The data is deleted only when the user asks: remove `~/.t3-dayboard/projects/<project>/`.
