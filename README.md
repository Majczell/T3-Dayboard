# T3 Dayboard

A day plan and a live dashboard for T3 Code, kept current by the agent sessions you already run there (Claude Code, Codex). An unofficial add-on, not made by the T3 Code team.

![T3 Code with the day thread on the left and the dashboard in the preview pane](docs/t3-code-light.png)

*The day thread reports the morning, work threads report to it, and the dashboard beside it shows where the day stands.*

- **One plan per project.** Each T3 project you turn it on for gets its own plan, day thread and dashboard page. Sessions only ever see and change the plan of the project they run in.
- **A day thread.** Ask a thread to "start the day": it builds or carries over the plan, opens the dashboard, and the other threads report to it when something changes.
- **The dashboard.** A local page (`http://127.0.0.1:4777/p/<project>`) that shows what needs you now, the plan with each item's thread and its state, and optionally a stand-up and an end-of-day update. It updates itself every few seconds and changes nothing on its own.
- **Your T3 Code theme.** The dashboard takes the colours of the theme you use in T3 Code, light and dark, or one you pick.
- **Your language.** English by default; at install you pick another and the agents write everything in it.
- **Beside your task board, not instead of it.** Tickets stay in Jira, Linear, GitHub Issues, Trello or whatever board you use. The plan is the short list for today taken from them: an item carries its ticket or PR id, and each project records its tracker so the agents know where to look. T3 Dayboard connects to no tracker itself; your agents read it with the access they already have.

## Install

In T3 Code, ask your agent:

> Install T3 Dayboard from https://github.com/Majczell/T3-Dayboard

The agent follows [INSTALL.md](INSTALL.md): it asks for your language, installs, shows you the line it adds to your agents' instruction files (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`) before adding it, and turns on the plan for the project you are in. "Update T3 Dayboard" and "Remove T3 Dayboard" work the same way.

Needs macOS, T3 Code with Claude Code or Codex, `python3` 3.9+ and `git`. No other dependencies; nothing leaves your machine.

The dashboard takes the theme and the light or dark appearance of T3 Code (here the `iris` theme):

![The dashboard, half in the light and half in the dark appearance](docs/dayboard-split.png)

The stand-up the day thread wrote from the plan:

![The stand-up tab](docs/dayboard-standup.png)

## Status

A personal tool, shared as is. It works for me every day, but:

- **It reads T3 Code's own files.** The list of projects comes from T3 Code's database and the theme from its settings storage. Neither is a public interface, so an update of T3 Code, still in beta, can break the dashboard until T3 Dayboard is updated. It only reads them and never writes there.
- **macOS only.** The dashboard runs as a launchd agent and opens threads through T3 Code's macOS link handler.

## How it fits together

| Part | What it is |
|---|---|
| `app/plan.py` | The plan, for agents: items, notes, carry-over, reports. One SQLite file per project. |
| `app/row.py` | A thread's row on the dashboard: working, waiting on you, on hold (on someone or something else), done. |
| `app/server.py`, `app/index.html` | The dashboard, served on `127.0.0.1` by a launchd agent. |
| `app/themes.py` | The colour themes: T3 Code's built-in palettes, custom T3 themes, and the dashboard's own. |
| `app/i18n/` | The dashboard's texts per language (`en`, `pl`); the agent translates others at install. |
| `rules.md` | The rules every agent session follows to keep the plan and the dashboard current; the agents' instruction files only point to it. |
| `install.sh`, `link-rules.sh`, `uninstall.sh` | What the agent runs to install, link the rules, update and remove it. |
| `tests/` | Checks of the paths where a mistake costs the most: which plan a session gets, plan changes, what the server refuses. Run `python3 -m unittest discover -s tests`. |

## License

[MIT](LICENSE). The built-in colour palettes in `app/themes.py` come from T3 Code, which T3 Tools publishes under the MIT license.
