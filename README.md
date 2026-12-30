# orberad-triage

<img src="docs/orberad.svg" align="right" width="72" alt="The logo of Orberad">

See which agents need a look although none of them asked. A plugin of
[Orberad](https://github.com/Vasissualiyp/orberad).

![The list of agents: a flag and crossed swords mark agents that need a look](docs/screenshots/badges.png)

## What it does

- Flags agents by rules you write: idle with uncommitted changes, working for hours with an unchanged screen, a usage
  limit that has reset.
- Finds agents that share a git checkout, or one branch in two checkouts, on one machine.
- Lists the linked git worktrees of the repositories your agents use.
- Sums up the fleet by project (`status`) and what agents did lately (`digest`), with no model.
- Puts `⚑` and `⚔` on the cards of agents in the web page.

It only reads. A rule flags, notifies or escalates; it never sends text to an agent, ends one or changes a record.
It never removes a worktree. With no rules written nothing is flagged.

![orberad triage flags, conflicts and status over two agents that share a checkout](docs/screenshots/terminal.png)

Both pictures show made-up agents. In the terminal picture the rule has no `for`, so it flags at once.

## What you need

- Orberad, interface 1.13 or newer (below 2).
- `git` 2.31 or newer. Without it the plugin loads, and rules that do not ask about git still work.
- Optional plugin: [orberad-limits](https://github.com/Vasissualiyp/orberad-limits): `status` then shows a line per
  tool.
- For other machines: this plugin on every machine whose agents should get git facts
  (`orberad plugin push triage HOST`, or add it there). A machine without it is named in the output, and its
  agents have no `git_dirty`, no conflicts and no worktrees.

## Install

1. Install [Orberad](https://github.com/Vasissualiyp/orberad) and check it with `orberad doctor`.
2. Add the plugin. It shows what it declares and asks before it installs:

   ```
   orberad plugin add https://github.com/Vasissualiyp/orberad-triage
   ```

3. Write one rule into `~/.config/orberad/triage.toml`:

   ```toml
   [[rule]]
   name = "idle-dirty"
   when = { state = ["done", "idle"], for = "30m", git_dirty = true }
   flag = "idle with uncommitted changes"
   ```

4. If the web server runs, `orberad web restart`.
5. See that it works: `orberad triage rules` lists your rule. Once an agent matches it, `orberad triage flags`
   names it and its card gets a flag.

**From a checkout** instead of step 2:

```toml
[plugins]
paths = ["~/src/orberad-triage"]
```

**Update, switch off, remove** (restart the web server after each):

```
orberad plugin update triage
orberad plugin disable triage     # back on: orberad plugin enable triage
orberad plugin remove triage      # --purge also deletes its state and settings
```

[orberad-supervisor](https://github.com/Vasissualiyp/orberad-supervisor) needs this plugin, so switching off or
removing it is refused while that one is on.

## Rules

`orberad triage rules --example` prints a file to start from.

The same tables may stand in `config.toml` as `[[plugins.triage.rule]]`; those come first. A name used twice is an
error. Keys: `name` (default `rule<i>`, counted from 0), `when`, `flag` (required, 1-200 characters), `notify`,
`escalate`. All predicates of `when` must hold:

| Predicate          | Value             | True when                                                                                               |
| ------------------ | ----------------- | ------------------------------------------------------------------------------------------------------- |
| `state`            | a state or a list | the agent's stored state is one of them                                                                 |
| `for`              | duration          | it has been in that state at least this long                                                            |
| `git_dirty`        | true/false        | tracked files have changes; unknown never matches                                                       |
| `output_unchanged` | duration          | its last output has not changed for this long, counted while `state` and `for` hold                     |
| `reset_passed`     | true/false        | its usage limit has a reset time in the past                                                            |
| `origin`           | text              | why the agent exists (`user`, `web`, `mcp`, a plugin), as whoever started it said: a claim, not a proof |
| `project`          | glob              | its project matches                                                                                     |
| `host`             | text              | it runs on this machine                                                                                 |
| `background`       | true/false        | it has background work running                                                                          |

A duration is seconds, or a number with `s`, `m`, `h` or `d`. With an invalid rule no rule applies, the error is
shown, and conflicts still work. Dead agents and subagents are never flagged. An edited rules file counts from the next
pass; rules in `config.toml` count for the web server after `orberad web restart`.

Agents clash while they are in use: not one that is idle, that finished and was looked at, or that was dismissed.

`notify` and `escalate` raise a notification once per agent, rule and stretch in one state, from the web server only.
Should the server crash while it raises one, it comes a second time after the restart rather than not at all.
`escalate` also marks the flag for plugins that read `triage.flags`. Each device can turn the kind "Triage flag"
(`triage.flag`) off.

## Commands

All take `--json`, and all are allowed inside agents.

```
$ orberad triage flags
3fa2c1 otter  box1 app  done 42m     ⚑ idle-dirty: idle with uncommitted changes
9d0e44 heron  box2 api  working 3h   ⚑ stuck-working: working 3h, screen unchanged 45m (escalate)

$ orberad triage rules
idle-dirty     state=done,idle for=30m git_dirty=true          flag "idle with uncommitted changes"
limit-reset    state=limited reset_passed=true                 flag "limit reset: continue?"  notify
from ~/.config/orberad/triage.toml (2 rules)

$ orberad triage conflicts
⚔ box1 ~/src/app  one checkout, 2 agents
    3fa2c1 otter  working
    9d0e44 heron  done

$ orberad triage worktrees            # --host NAME or --all
HOST  REPO  WORKTREE            BRANCH       AHEAD  BEHIND  DIRTY  AGENT
box1  app   ~/src/app-wt-login  agent/login  2      0       3      otter

$ orberad triage status               # or: status app, status 3fa2
app · box1  [needs you, conflict, flagged]
  ! 3fa2c1 otter needs permission 12m  ⚔ 9d0e44
     "Allow Bash: npm test?"
  ✓ 9d0e44 heron done 40m  ⚔ 3fa2c1  ⚑ idle with uncommitted changes
     "Tests pass. Shall I open a pull request?"

$ orberad triage digest --since 12h
4 agents active in the last 12h: 1 need you, 2 working, 0 waiting on background work
app:
  ! 3fa2c1 box1@feature-x claude sonnet needs permission for 12m
      asked: add login tests
      attention: Allow Bash: npm test?
...
```

`flags` and `rules` exit 2 when the rules are invalid; `digest` exits 2 for a bad `--since`.

Agents have the same as fleet tools: `triage_flags`, `triage_conflicts`, `triage_worktrees`, `triage_status`,
`triage_digest`.

## Settings

`[plugins.triage]` in `config.toml`. Every value is read when a process starts: run `orberad web restart` after a change.

| Key             | Default | Meaning                                                                                                            | Changed in         |
| --------------- | ------- | ------------------------------------------------------------------------------------------------------------------ | ------------------ |
| `rules_file`    | `""`    | rules file (absolute, or `~/...`); empty: `triage.toml` in the config directory                                    | config.toml only   |
| `rule`          | `[]`    | rules written inline                                                                                               | config.toml only   |
| `repos`         | `[]`    | extra repositories of this machine for `worktrees`                                                                 | config.toml only   |
| `pass_s`        | `15`    | seconds between passes of the web server (5-3600); `0`: none, so no notes, and badges as a command last found them | web or config.toml |
| `git_timeout_s` | `2`     | time limit of one git call (0.5-30)                                                                                | web or config.toml |
| `fact_ttl_s`    | `60`    | how long a git fact is reused (5-3600)                                                                             | web or config.toml |

## Privacy and security

- The plugin sends nothing outside your machines. Other machines are asked over core's own node operations. A note
  from `notify` or `escalate` goes where core's notifications go, a push message to your phone included.
- Kept under `<state>/plugins/triage/`: the last flags (rule names, your flag texts, agent refs, the directory and
  branch of clashes), per agent the git facts and a hash (not the text) of its last output, which notes were sent and
  which badges were announced.
- The journal gets `triage.flagged`, `triage.cards` and, for `notify`/`escalate`, `notify.request` with the agent's
  name, your flag text and the last part of the directory.
- A card holds flag texts and short ids only, no path, agent name or rule name: a viewer sees cards.
- git only reads, with a time limit, bounded output and `GIT_OPTIONAL_LOCKS=0` (it never takes the index lock an agent
  may need). It starts nothing that a repository's own configuration names: the file-system monitor, hooks, content
  filters (`filter.*.clean`, `filter.*.process`) and fetches of a partial clone are off, submodules are not entered,
  and no `GIT_*` variable of the caller counts. Content filters in your own configuration (`~/.gitconfig`, for example
  for large files) still run on files that look changed. Where only the repository configures such a filter, a file that
  was touched but not changed may count as changed. This needs git 2.31 or later.
- Other machines are asked by agent key, never by path.
- Titles, output, branch names and paths are data: terminal output strips escape, control and bidi characters, and
  fleet tool answers are marked as data.

## Limits and what is not verified

- Tested with core's stand-in agent, throwaway git repositories and a stand-in for a second machine. It was
  not tried on a large real repository.

## For other plugins

The service `triage.flags`, extra lines for `status` and the journal events:
[docs/for-plugins.md](docs/for-plugins.md).

## Development

With a virtual environment that has `orberad[dev]` (and `git`, `tmux`, `node`):

```
python -m pytest                  # everything, from a fresh clone; no PYTHONPATH, no install
scripts/check full                # ruff, unit, JavaScript and browser tests
orberad plugin check .
```

`PYTHON` and `JS_TOOLS` point `scripts/check` at another interpreter and at a directory with `node_modules`. Tests
live in a temporary home, so for the browser tests `PLAYWRIGHT_BROWSERS_PATH` must name where the browsers are
(without Playwright installed those tests are skipped).

## Licence

AGPL-3.0-or-later. See [LICENSE](LICENSE).
