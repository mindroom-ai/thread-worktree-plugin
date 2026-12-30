# Thread Worktree

[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![CI](https://github.com/mindroom-ai/thread-worktree-plugin/actions/workflows/plugin-ci.yml/badge.svg)](https://github.com/mindroom-ai/thread-worktree-plugin/actions/workflows/plugin-ci.yml)
[![Docs](https://img.shields.io/badge/docs-plugins-blue)](https://docs.mindroom.chat/plugins/)
[![Tools](https://img.shields.io/badge/docs-tools-blue)](https://docs.mindroom.chat/tools/)
[![Hooks](https://img.shields.io/badge/docs-hooks-blue)](https://docs.mindroom.chat/hooks/)

<picture>
  <source media="(prefers-reduced-motion: no-preference)" srcset="https://raw.githubusercontent.com/mindroom-ai/mindroom/main/assets/logo/logo-mark-animated.svg" />
  <img src="https://raw.githubusercontent.com/mindroom-ai/mindroom/main/assets/logo/logo-mark.svg" alt="MindRoom Logo" align="right" width="120" />
</picture>

A [MindRoom](https://github.com/mindroom-ai/mindroom) tool and hook plugin that binds each Matrix thread to its own git worktree so parallel threads can work on separate branches without colliding.

Once an agent ties a thread with `thread_worktree(action="use", ...)`, every subsequent turn adds a reminder for that agent:

> This thread works in the git worktree `worktrees/<name>` (branch `<branch>`), a directory inside your workspace. Start every shell command for this thread's work with `cd "$MINDROOM_AGENT_WORKSPACE/worktrees/<name>" &&`. For file tools, name files with the prefix `worktrees/<name>/`. If the directory is missing, tell the user and call `thread_worktree(action="leave")`.

- **Per-thread isolation:** records the thread's worktree directory, optional branch, and optional repository name in Matrix room state.
- **Always in context:** adds the reminder with `cache_policy="volatile"` and `minimal_required=True`, so tying or leaving a worktree does not change the start of the conversation that providers cache, and the reminder stays active even in [minimal mode](https://docs.mindroom.chat/tools/agent-cli/).
- **Branch chips in MindRoom Chat:** MindRoom Chat's bundled [`pull-request-client-plugin`](https://github.com/mindroom-ai/pull-request-client-plugin) shows the active branch chip on thread cards (prefixed with the repository name in rooms spanning multiple repos).
- **Agent-guided workflow:** the plugin never runs `git` or changes tool working directories—toolkit instructions prompt the agent to create and remove worktrees in its own shell and call `thread_worktree(action="use", ...)` / `thread_worktree(action="leave")`, keeping every `cd` explicit in approvals.

## Quick start

```bash
mindroom plugins install thread-worktree-plugin
```

Merge this fragment into an existing `config.yaml` with a configured `default` model.
For an existing coding agent, keep its settings and make sure its `tools` list includes both `thread_worktree` and `shell` instead of adding `coder`.

```yaml
plugins:
  - path: plugins/thread-worktree-plugin

agents:
  coder:
    display_name: Coder
    tools:
      - thread_worktree
      - shell
```

No plugin settings are required; the hook runs automatically once loaded.

Update later with `mindroom plugins update thread-worktree-plugin`.
Needs a MindRoom version supporting plugin API 1.40 or later.

## Tools

Toolkit name: `thread_worktree` (thread-scoped only).

Tool: `thread_worktree(action, path=None, branch=None, repo=None)`

| Action | Parameters | Purpose |
|--------|------------|---------|
| `use` | `path` (required), `branch`, `repo` | Tie the current thread to an existing workspace-relative directory (or an absolute path when `file_access: unrestricted`), with optional `branch` and `repo` labels. Replaces any existing tie (`replaced` names the previous owner). |
| `get` | — | Show the thread's `path`, `branch`, `repo`, `set_by`, and `set_at`, plus `exists` (directory exists and caller may tie it) and `applies` (`exists` and caller made the tie). |
| `leave` | — | Clear the thread's worktree tie. Reports `cleared_set_by` if another agent owned it. |

## Hooks

| Hook | Event | Purpose |
|------|-------|---------|
| `thread-worktree-instruction` | `system:enrich` | Add the worktree reminder (`minimal_required`, `volatile` cache policy) for the tying agent on each thread turn. |

<details>
<summary><b>How it works</b></summary>

1. The agent creates a worktree via `shell` using absolute paths from `$MINDROOM_AGENT_WORKSPACE` (git resolves relative paths against the clone, not the workspace):
   `git -C "$MINDROOM_AGENT_WORKSPACE/<clone>" worktree add "$MINDROOM_AGENT_WORKSPACE/worktrees/<name>" -b <branch>`
2. The agent calls `thread_worktree(action="use", path="worktrees/<name>", branch="<branch>", repo="<repo>")`. The plugin verifies the directory exists and writes room state; `branch` and `repo` are optional labels (spell one repo consistently across threads so UI clients group them cleanly).
3. From the next turn onward, `thread-worktree-instruction` adds the system-prompt reminder above (omitting the branch clause if empty, or naming the absolute path for unrestricted outside-workspace ties).
4. Before deleting the worktree, the agent calls `thread_worktree(action="leave")` to clear the tie.

**What it does not do:**

- **Does not change tool working directories:** `shell` still starts in the agent's workspace so every command's `cd` stays explicit in tool approvals, and `file`/`coding` tools keep using workspace-relative paths such as `worktrees/<name>/src/app.py`.
- **Does not run `git` or manage worktree files:** the agent creates and removes worktrees in its own shell (inside its worker if sandboxed), keeping git hooks and repo setup in the agent's execution environment.
- **Does not apply outside threads or on team turns:** all actions refuse room-level calls, and the hook ignores room-level messages and team turns.

</details>

<details>
<summary><b>Security, path validation, and outside-workspace access</b></summary>

- **Allowed characters and segments:** `path` allows only `A-Z a-z 0-9 . _ - /` (no spaces or shell metacharacters), at most 200 characters, with no empty, `.`, or `..` segments (one leading `/` marks an absolute path). `branch` and `repo` allow only `A-Z a-z 0-9 . _ - /` (at most 100 characters). For relative paths, `action="use"` strips a leading `./` and trailing `/` before validation; `branch` and `repo` are trimmed.
- **Workspace-confined agents (default):** `action="use"` verifies paths from `$MINDROOM_AGENT_WORKSPACE` part-by-part via `open_directory_within_root` without following symlinks. The workspace root itself, non-existent directories, directories outside the workspace, symlinks (even inside the workspace), and directories MindRoom cannot read are refused. For hand-written state events, the hook validates path syntax (no `..` segments or invalid characters) and rejects absolute outside paths for confined agents, while symlink traversal is checked by `action="use"` rather than re-walked on every turn.
- **Unrestricted agents (`file_access: unrestricted`):** may tie an existing directory outside the workspace by absolute path (resolved on MindRoom's primary host, so intended for agents whose shell also runs there rather than in an isolated worker). See [file access posture](https://docs.mindroom.chat/architecture/security-posture/#file-access).
- **Primary-process visibility:** `action="use"` checks directories as MindRoom's primary process sees them; a static runner without shared agent storage cannot have its local worktrees verified.
- **Ownership and private agents:** only the tying agent (`set_by`) gets the system-prompt reminder; another agent calling `thread_worktree(action="use", ...)` overwrites the tie (last writer wins). For private agents, `action="use"` validates against the requester's workspace while storing the tie under the agent's name—tie worktrees in single-user threads.
- **Hand-written state and permissions:** the hook validates path syntax and absolute-path confinement only (without touching the filesystem), ignoring malformed events; if a syntactically valid directory is missing, the instruction tells the agent to inform the user and call `thread_worktree(action="leave")`. Writing ties requires room state-event permissions (MindRoom retries through the router account if the agent lacks them).

</details>

<details>
<summary><b>Latency and failure handling</b></summary>

- **Per-turn state reads:** `thread-worktree-instruction` bounds its room-state query to `2.5s` inside its `3s` timeout (`timeout_ms=3000`). A thread that has never been tied incurs two reads (agent account, then router fallback); a tied or cleared (`{}`) thread incurs one. Room-level turns and team turns perform zero reads.
- **Fail-open behavior:** if a state read fails or exceeds `2.5s`, the hook logs one warning with `room_id` and `thread_id` and skips the instruction without breaking the turn. Homeserver error responses read as no tie without logging.

</details>

<details>
<summary><b>Matrix room-state storage</b></summary>

- **Event type:** `com.mindroom.thread.worktree`
- **State key:** the thread's root event ID
- **Payload fields:** `path` (POSIX separators; relative to workspace or absolute), `branch` (may be empty), `repo` (repository display name; may be empty), `set_by` (tying agent name), `set_at` (UTC ISO-8601 timestamp)
- **Clearing:** `thread_worktree(action="leave")` writes an empty object (`{}`) under that state key; absent, empty, or invalid payloads read as no tie.

</details>
