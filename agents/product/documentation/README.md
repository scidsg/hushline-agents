# Daily guide maintenance

The Technical Writer runs at 09:00 and the Documentation Reviewer at 11:00 in the Mac’s local time. Both are per-user launchd jobs. Run `bash agents/product/documentation/install.sh` from the provisioned external checkout. Existing Markdown in `~/Desktop/AGENTS/Documentation` is preserved. The repository files are initial defaults. The shared local role is `~/Desktop/AGENTS/Shared.md`.

The installer expects the Hush Line storage guard, mounted development disk, existing application, website, agents and documentation checkouts, authenticated GitHub CLI and signing agent, Codex desktop runtime, local Colima and the cached Node image named in runner.py. Source fetching, npm installation and model calls need network access. The Mac user must be logged in. Unload idle jobs before changing their scheduled hours.

## Merge authority

Only the controller writes to GitHub. Separate read-only model sessions propose Markdown and evaluate the exact diff. They share one GitHub identity. The reviewer’s verdict is a local decision, with no GitHub self-approval or branch protection bypass.

The writer can create a single signed commit for one guide in scidsg/hushline-docs. The controller stores the resulting PR number, branch, base, head, source template and release locally. It excludes local edits and overlapping PRs. Scope is limited to intro.md, getting-started and using-your-tip-line under docs/docs. Scripts, workflows, dependencies, blogs and application code are excluded. Screenshot changes reference curated fold images. The website publishing process runs separately.

The reviewer rebuilds from the recorded Git commit, checks changed screenshot references, compares released product evidence and requires an explicit pass for that SHA. CodeQL, JavaScript analysis and GitGuardian must pass. The controller rechecks GitHub immediately before a squash merge with the expected head SHA. New comments, reviews, edits, stale evidence or failed checks stop the merge. A held verdict leaves the PR open for maintainers and excludes its page from later work. Missing evidence or transient check failures leave the receipt pending until a subsequent run. If the PR becomes stale, inspect it manually and close it if superseded. The next run retires receipts for closed PRs.

## Verification

Check writer.status, reviewer.status and per-run evidence under ~/hushline-dev/documentation-runs. Keep logs and receipts private. Never fabricate a pending receipt. The install command updates the local runner for subsequent jobs. Use `launchctl print gui/$(id -u)/org.scidsg.hushline-docs-writer` or the corresponding reviewer label to check the schedule. A manual kickstart is a real run with publication authority. Use the tests for offline verification of scope, overlap and merge checks.
