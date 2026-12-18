# Daily security engineering

The Mac runs four separate Codex sessions against fresh copies of scidsg/hushline.
Run `bash agents/product/security/install.sh` from the external agents checkout on
the provisioned runner. It uses the existing storage guard, GitHub CLI, SSH agent,
Codex desktop runtime, jq and GNU timeout. The installer registers four per-user jobs and installs the runner in
the external security-runs/runtime directory. It initializes missing Markdown
files under ~/Desktop/AGENTS. Each run reads Shared.md, Security/Policy.md and
the matching Security role file directly. Existing local edits survive
reinstallation. Repository Markdown supplies initial defaults only.
Reinstall after script changes. Unload idle jobs before changing schedules.
The account must be logged in with the configured storage mounted.

* 01:00 local time. Red Team runs existing regression tests from current main in
  disposable Docker containers on the local Colima daemon. The test environment
  uses a private internal network, temporary storage and no host ports or mounts.
  Source fetch, dependency staging and model analysis happen separately from
  offline test execution. The runner caches the OpenPGP tarball from npm and
  verifies its SHA-512 against the tested commit’s package-lock.json on each run.
  Only the committed tree and verified package enter the app container.
  The suite uses the project’s Flask test client and excludes external-network
  tests. It does not establish browser or production security.
  Requires cached hushline-app:latest with matching poetry.lock and
  postgres:16.4-alpine3.20. A mismatch blocks tests until a trusted image refresh.
  Inspect the per-run pytest.log and outcome for actual results.
* 03:00 local time. Blue Team reads the dated test report, rechecks failures and
  implements justified regression fixes or preventive controls. Sensitive patches
  stay private. Public security-auto/blue-* PRs go to the independent reviewer.
  The fixer leaves these branches to Blue Team.
* 06:00 local time. The fixer checks main, CI, GitHub alerts and current advisories.
  It cross-references Dependabot with CISA KEV. It may push signed, validated,
  narrowly scoped fixes under security-auto/. No duplicate Dependabot work.
* 08:00 local time. The read-only reviewer checks those open PRs and Dependabot
  changes at their recorded heads. Reviews remain private. They do not satisfy
  branch approval rules. Late PRs roll over to the next review.

Check ~/hushline-dev/security-runs/{red,blue,fix,review}.status and the corresponding
Markdown reports. A stale date, incomplete snapshot or missing report is a coverage
gap. Inspect the per-run directory privately. Preserve dirty clones and keep
diagnostics out of Git. Review retained evidence for cleanup periodically.
All sessions have a 90-minute model timeout. Each reads previous feedback.
Escalate sensitive findings privately under SECURITY.md. Humans own merge decisions
for these PRs. Existing Dependabot automation is unchanged.

To run a role once, use `launchctl kickstart gui/$(id -u)/org.scidsg.hushline-security-review`
or replace review with red, blue or fix. Check the status, report, gaps and SHA against GitHub.
To stop a role, use launchctl bootout with that same job identifier when idle.
