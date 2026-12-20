title: Git basics for scripts and automation
topics: git, version control, branches, commits, automation, scripts
level: beginner

## Why version your scripts
Keeping scripts in Git gives you history, review and a way back when a change breaks something. It also lets teammates reuse your automation.

## Everyday commands
`git status` shows what changed, `git add` stages changes, `git commit -m "message"` records them, and `git log --oneline` shows history. `git diff` shows unstaged changes.

## Branches
Make a branch for each change (`git switch -c fix-retry`), commit there, and merge it after review. Keep the main branch working.

## What not to commit
Add a `.gitignore` for generated files, local settings and anything with secrets, such as `.env` files. If a secret is committed by mistake, change the secret: removing it from history is not enough.
