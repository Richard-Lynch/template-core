`.gitignore` lists `/.claude/worktrees/`, where Claude Code's agents work, so the main checkout stays clean beside them and `make release-pr` and `make update` no longer refuse to run.
