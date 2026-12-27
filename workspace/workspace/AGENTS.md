# Workspace

This is a multi-repo workspace directory, not a single project.

- `repos/`: repos cloned from GitHub, primarily from the `Gusto` org. Clone new ones here.
- `worktrees/`: git worktrees, where code changes are made.
- `sessions/`: notes for each nug session, linked by session name.
- `dotfiles/`: personal configuration. Its files are linked into the home directory, so edits take effect immediately.

## Key Repositories

- **zenpayroll** - Main Rails monolith
- **web** - Front-end monorepo (TypeScript/React)
- **hawaiian-ice** - Second-largest Rails monolith
- **terraform** - infrastructure-as-code monorepo

## Integrations

- Jira for tickets
- Google Drive tools are available for cross-referencing tickets, docs, and internal resources.
- Notion for documentation
- DataDog for logs and metrics

## Generated Markdown

If `NUGGET_SESSION_ID` is set, store plans in `plans/` and research or other generated documents in `research/` inside the directory printed by `nug session directory`.

Otherwise, store them in hidden directories relative to the project root:

- Documentation goes in `.docs/`.
- Research goes in `.research/`.

## Worktrees

Never edit a repo's main checkout directly — create a worktree with `wt` (on PATH) and work there:

```sh
cd ~/workspace/repos/<repo>
wt <name>              # → ~/workspace/worktrees/<repo>--<name> on new branch an--<name>
wt -b <branch> <name>  # existing branch
```

Worktrees exist under `~/workspace/worktrees`.

`wt` prints the new path when run non-interactively; `cd` into it for all further work. Don't use `isolation: "worktree"` or `EnterWorktree` — `~/workspace` isn't a git repo, so those fail. When dispatching subagents, tell each one which `wt <name>` to create (unique names) or pre-create it and pass the path.

Clean up with `git -C ~/workspace/repos/<repo> worktree remove ~/workspace/worktrees/<repo>--<name>`.
