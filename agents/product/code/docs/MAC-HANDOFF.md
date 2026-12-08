# Hush Line Mac mini handoff

Target: `192.168.1.193`. Administrator: `glennsorrentino`. Runtime owner:
`hushline-agent`. Use the administrator only to install system dependencies. Run
restore, authentication, Docker, Mail, and all runners in the standard account's
**graphical login session**, without sudo.

This runbook migrates the inventoried workstation, not production hosting. The
script has separate export, transfer, restore, verification, and activation phases.
Creating this script does not stop or migrate anything. `inventory` is read-only.

## What moves

- All `~/hushline*` directories except handoff bundles: Git history, local branches,
  linked worktrees, untracked/ignored working files, runtime archives, env files,
  and logs. Installed Node/Python environments and transient locks are rebuilt.
- The separate `.codex/hushline-agents-runner` checkout, dedicated Hush Line Codex
  profiles, shared Codex config/auth/skills/rules/plugins, and named historical
  Hush Line helpers. Mixed personal Codex session history is excluded.
- Hush Line application support, including the installed Mail command agent,
  its deduplication cursor, and the dedicated LinkedIn browser profile.
- Git configuration, allowed signers, the two signing keys used by these checkouts,
  SSH configuration, GitHub CLI configuration, and Hush Line finance configuration.
- All installed Hush Line LaunchAgents, with schedules and loaded/disabled state.
  The inventory on September 22, 2026 found nine. Other projects' runners stay put.
- Images and **attached** volumes for the `hushline` Compose project, including
  anonymous PostgreSQL and LocalStack volumes. Unattached Docker volumes and the
  Docker VM itself are excluded.

The payload includes private keys, auth files, env files, and potentially private
records. It is a **plaintext directory**, protected by mode 0700, transferred over
normal host-verified SSH. Keep it on FileVault-protected storage; never place it in
Git, a public/shared folder, an issue, or a PR. Checksums detect incomplete/damaged
copies; SSH authenticates the transfer. Neither script output nor tests print
credential values or records.

Review `inventory` before export. Additional Hush Line assets outside the listed
locations, custom Git includes, cloud CLI credentials, external mounts, or cron
jobs need explicit additions. Unknown bind mounts or Hush Line cron entries stop
export rather than silently losing them. Cloud deployment credentials are not
blanket-copied from this mixed-use workstation. Existing development containers
and tracked dependency manifests define the core app environment.

## SSH-only migration (the chosen path for this Mac)

The initial core runner setup used Background jobs; unattended credential
recovery now uses automatic login as described below. This target uses Colima's
Docker VM and the open-source `tailscaled` system daemon. Both were
installed with Homebrew under the administrator; repository work still runs as
`hushline-agent`. The confirmed new Tailscale address is `100.100.63.77`.

Install the standalone `docker` Homebrew formula for this headless path, and
ensure `/opt/homebrew/bin` precedes `/usr/local/bin`. Docker Desktop's bundled CLI
hung even for `--version` after automatic login during reboot testing; the
standalone CLI worked with the same VM and data. Verify `docker context show`
selects `colima` and `docker info` succeeds. The runner also sets the explicit
Colima socket in `DOCKER_HOST`.

The initial bootstrap used an overly restrictive installation umask. It has been
corrected to `022`; `repair_hushline_tool_permissions.sh` repaired read/execute
access to public packages without granting the standard user package ownership.
Private migration payloads and credentials still use `077`/0700/0600.

After exporting and transferring, restore with:

```sh
python3.13 ~/hushline-handoff/hushline_mac_handoff.py restore --headless --preserve-existing-config
```

The headless option stages the old LaunchAgents under
`~/.config/hushline/staged-launchagents`, so a later desktop login cannot
accidentally start duplicate Mail jobs. Existing target Codex auth/config/skills/
plugins, GitHub configuration, and SSH config can be preserved. Their source
copies remain in the private bundle; dedicated Hush Line profiles still migrate.
APFS restores clone file data into independent files rather than duplicating the
roughly 90 GB screenshot archive. Editing the restored files does not alter the
snapshot, unlike using hard links.

Run `runtime` and `restore-docker` as the standard user. Run `doctor` in the
user background session; an ordinary SSH session has a different Keychain
security context. The administrator installer performs this check with
`launchctl asuser` followed by `sudo -H -u hushline-agent`. The headless
Docker override binds the app to loopback. Tailscale Serve forwards tailnet TCP
port 8080 to that loopback service; Funnel is not enabled. Imported images get
local handoff tags and are started without pulling replacements or running the
seed task. Doctor explicitly defers Mail checks in this mode; passing it does
**not** certify that every former GUI workflow has migrated.

GitHub credentials should remain in Keychain. A new account without a Keychain
can create one using `security create-keychain` without a password argument,
which prompts privately in Terminal, then select it with `security default-keychain`.
Do not use an insecure credential-storage option. The Keychain may need manual
unlock after reboot or sleep; never store its password in the service plist or a script.
A successful unlock in an ordinary SSH session does not unlock the background
service session. This was reproduced on the target Mac. Unlock the background
session from SSH with:

```sh
su - glennsorrentino -c 'sudo launchctl asuser 502 sudo -H -u hushline-agent security unlock-keychain /Users/hushline-agent/Library/Keychains/hushline-agent.keychain-db'
```

The dedicated Keychain retains lock-on-sleep and its password. Its five-minute
idle timeout was removed for scheduled jobs. GitHub authentication was verified
as `hushline-dev` from a Background LaunchAgent; no plaintext token fallback was
used. Always repeat the check in the actual runner context.

The encrypted Git key also needs a background SSH agent. The installed
`com.hushline.ssh-agent` Background LaunchAgent uses Apple's `/usr/bin/ssh-agent -l`
and a launchd socket at `~/.local/state/hushline-headless/ssh-agent.sock` (0600).
Code/dashboard services receive this path through `SSH_AUTH_SOCK`. Add the key
from SSH using that socket and `ssh-add --apple-use-keychain ~/.ssh/id_ed25519`
after unlocking the Keychain in that SSH session. Enter the existing key's
passphrase privately; never write it in a plist, environment file, or script.
The code wrapper reloads stored keys after the background Keychain is unlocked
and refuses to begin work while signing/API credentials are unavailable. UID 502 is specific
to this target; inspect it before reusing these instructions elsewhere.

Once doctor passes and the old code/dashboard jobs are stopped, install the
reviewable launchd jobs as administrator:

```sh
sudo /opt/homebrew/bin/python3.13 /Users/hushline-agent/hushline-agents/agents/product/code/scripts/install_hushline_headless.py --source-stopped
```

This installer switches the existing Colima VM to launchd ownership and loads
only the previously enabled code/dashboard jobs. Colima is a system daemon
with `UserName=hushline-agent`. Code and dashboard are Background LaunchAgents
in `user/502`, so they share the tested Keychain security context and run as
the standard account. They do not require a desktop login. Repository code
does not execute as root. The code
wrapper waits for Docker readiness at boot. A failed/partial installer requires
inspection of its named launchd plists before retrying; it never silently
replaces existing system jobs.

### Unattended startup on the dedicated Mac mini

On 2026-09-22 the maintainer explicitly approved disabling FileVault on
`192.168.1.193` for unattended startup. This is a machine-specific exception;
do not disable encryption on other machines under this approval. Physical
access protection is reduced. FileVault is verified off, automatic login is
configured for the standard `hushline-agent` account, and AC power settings
prevent system sleep and enable restart after power failure.

The initial Background-only design above requires manual Keychain unlocking
after reboot and does not meet the unattended requirement. For automatic login,
create an encrypted `login.keychain-db` with the account's existing login
password and verify the bot credential there. Preserve the original custom
Keychain. Never put passwords in command arguments, plists, logs, or helper files.
Stage the installed jobs for the login session as `hushline-agent`:

```sh
python3.13 ~/hushline-agents/agents/product/code/scripts/install_hushline_headless.py --configure-auto-login-session
```

This changes only the three existing code/dashboard/SSH-agent jobs to the Aqua
session; Colima remains a system daemon running as the standard account.
Configuration and verification can be performed entirely over SSH. The wrapper
waits for Docker and restores the imported development containers without
building, pulling images, or reseeding data before starting the code runner.

The dashboard binds both loopback and the Tailnet address directly. Do not also
configure Tailscale Serve on port 8765: the listeners conflict after reboot.
The development app still uses Tailscale Serve on port 8080.

The native SSH Keychain path did not persist a usable identity in this login
configuration. The existing key passphrase is instead stored in encrypted login
Keychain under service `Hush Line runner SSH signing`, account `hushline-agent`.
When the agent is empty, `read_signing_passphrase.sh` supplies it through
`ssh-add`'s private askpass pipe. No password is stored in the script, plist,
environment, or process arguments. The original private key remains encrypted.
Reboot testing verified this reloads the expected identity automatically.

The wrapper retries startup readiness because login Keychain, networking, and
Docker can become available in different orders. A nonempty GitHub identity
other than `hushline-dev` is rejected immediately. Always verify an actual signing
operation after reboot. Do not equate `ssh-add --apple-load-keychain` exiting zero
with an identity being present; verify `ssh-add -l` too. Colima may restart Docker
during provisioning, so failed container startup is retried before code work begins.

The core reboot test on 2026-09-22 passed without manual login, Keychain unlock,
or signing-key entry: automatic login, code runner, dashboard, and all four
development containers recovered. All 49 doctor checks passed, including actual
SSH signing with both configured keys, all three Codex authentication profiles,
GitHub bot identity, repository remotes, and the development app.

### Mail and remaining schedules: September 23 cutover

The remaining seven schedules now run on the mini under `hushline-agent` in
`gui/502`: Mail commands, sales contact, sales lead screening, the three social
workflows, and the weekly report. All nine original-machine Hush Line jobs are
disabled and unloaded. Preserve that state to prevent duplicate work.

Before activation, the source jobs were idle and stopped. Final checksum-based
copies reconciled the social archive, installed Mail agent/cursor/responses, and
sales/social/reporting runtime state. Replaced target files were backed up under
`~/.local/state/hushline-mail-cutover/source-final-backup/`; no destination files
were deleted. Source-home paths were corrected only in copied configuration and
Git metadata. Sales configuration and the contact inventory matched the source.

Proton Bridge uses split mode; Mail contains `agent@hushline.app` and
`sales@hushline.app`. Split mode separates the addresses exposed to Mail; Bridge
can still synchronize the owning Proton account. The maintainer approved Mail
automation for both installed Python interpreters through macOS's native prompts.
SSH cannot grant this consent. No TCC database or security protections were bypassed.

A second normal reboot at 18:41 PDT on September 23 verified startup recovery.
At 22:18 PDT, the core doctor, body-free Mail diagnostic, sales-account check,
Tailscale dashboard, and development app all passed. Bridge and Mail had restarted,
Bridge's local IMAP/SMTP ports were listening, and the Mail command, sales lead,
and sales contact jobs had completed successful scheduled cycles. Bridge's new
startup logs showed no vault-key, locked-Keychain, or unencrypted-vault warning.
The initial historical mailbox sync was not certified complete; a canceled sync
attempt was recorded. No test email or social post was sent to prove migration.
Calendar jobs were verified loaded with their original schedules, not forced to run.

The dashboard is `http://100.100.63.77:8765/`; the app is
`http://100.100.63.77:8080/`. These checks establish recovery after a normal reboot,
not physical power loss or an OS upgrade. The private check receipts are in
`~/.local/state/hushline-mail-cutover/`. The core helper still describes Mail as
"deferred" in its original headless phase; the separate Mail checks and cutover
receipt record the later verification. Do not rerun the generic activation
command over the already active services.

Keep the `hushline-agent` desktop session logged in. Locking the screen is
compatible with unattended operation; logging that account out stops its GUI
runners even if an administrator is logged in. During the September 23 cutover,
a later switch to the administrator account was accompanied by the runner account
being logged out. An explicitly approved reboot at 22:49 PDT restored automatic
login. At 22:51 PDT, all core and Mail checks passed again, all nine schedules were
loaded, and the dashboard/app were reachable. Early health checks during Docker
startup may fail; verify again after the containers are ready.

**Remaining external authentication issue:** LinkedIn's existing access token was
already expired on the source. The mini's saved refresh credential was rejected
with `invalid_grant`. Its social schedules are migrated, but LinkedIn-first
publication remains blocked until the maintainer renews that connection and
updates the mini's private `~/hushline-social/.env.launchd`. This issue does not
require the old machine to remain online. Never paste tokens into tickets or logs.

## 1. Prepare the new Mac

On the source, copy the small, non-secret bootstrap and this runbook:

```sh
scp ~/hushline-agents/agents/product/code/scripts/bootstrap_hushline_mac.sh glennsorrentino@192.168.1.193:~/
scp ~/hushline-agents/agents/product/code/docs/MAC-HANDOFF.md glennsorrentino@192.168.1.193:~/
```

Verify SSH's host-key fingerprint against the new Mac when first connecting.
On the new Mac, in a Terminal logged in as `glennsorrentino`:

```sh
bash ~/bootstrap_hushline_mac.sh
```

If requested, finish Xcode Command Line Tools and install Homebrew from its
[official installer](https://brew.sh/), then rerun. The bootstrap installs Bash, coreutils, jq, ripgrep, Git,
Git LFS, GitHub/GitLab CLIs, Node, Python (including a dedicated 3.13 runtime), ShellCheck, tmux, rsync, Tor, Docker
Desktop, Proton Mail Bridge, Tailscale, Chrome, and Codex. It does not grant the
standard account administrator privileges or ownership of Homebrew.

Enable Remote Login for `hushline-agent`. Log in graphically as that account.
Start Docker Desktop, enable startup at login, and approve its helper installation
with administrator credentials if requested. Start/sign in to Tailscale and make
its CLI available as described in the [Tailscale CLI documentation](https://tailscale.com/docs/reference/tailscale-cli).
Confirm `docker info` and `tailscale ip -4` succeed in that account.

Keep the standard account logged in; locking its screen is fine. Configure the
Mac to stay awake for scheduled jobs. After a reboot, FileVault unlock and a user
login are still required. This migration does not disable FileVault or enable
automatic login.

## 2. Export and transfer from the old Mac

Finish current runner work and close editors/terminals that could mutate these
working copies. Allow enough free space for another copy of the selected files,
all attached Docker data, and the relevant images on both Macs.

```sh
cd ~/hushline-agents
python3 agents/product/code/scripts/hushline_mac_handoff.py inventory
python3 agents/product/code/scripts/hushline_mac_handoff.py export
python3 agents/product/code/scripts/hushline_mac_handoff.py transfer
```

Defaults are `--bundle ~/hushline-handoff`, `--host 192.168.1.193`, and
`--user hushline-agent`. The destination is `/Users/hushline-agent/hushline-handoff`.
Transfer never logs in as the administrator.

Export records original service state **before** disabling schedules. If a runner
is busy, it exits without killing that job: let the job finish, then rerun export.
Schedules may already be disabled at that point. Once idle, export unloads the
Hush Line jobs, stops the development containers, and snapshots their data. It
never deletes source repositories, Docker volumes, or credentials. Keep the old
Mac stopped after export; a completed manifest is a receipt, not a live distributed
lock. Do not manually start old jobs during the handoff.

An interrupted export leaves the source stopped/disabled and the incomplete
private bundle in place. Preserve it for diagnosis, choose a fresh `--bundle`
path, and retry. An interrupted transfer can be resumed using `rsync -a` from the
same bundle to the same private destination; do not combine different exports.
The normal transfer command refuses an existing destination. Restore verifies
file checksums before copying anything.

## 3. Restore in hushline-agent's Terminal

Do not pre-clone repositories or create GitHub/Codex config before restore: it
refuses existing destination files instead of overwriting them. Resolve any
collision explicitly. Never replace the destination's `authorized_keys`.

```sh
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd ~/hushline-handoff
python3.13 hushline_mac_handoff.py restore
python3.13 hushline_mac_handoff.py runtime
python3.13 hushline_mac_handoff.py restore-docker
```

Restore rewrites the old home directory in LaunchAgents, Git administrative files,
Codex config, and `.env*` files. It preserves linked worktree relationships and
original record contents. The dedicated profiles' obsolete `gpt-5.5` default is
updated to approved `gpt-5.6-sol`; current runner model overrides are preserved.
LaunchAgents get the shared runtime PATH and remain disabled until activation.

Runtime setup installs the agent development dependencies into
`~/.local/hushline-runtime`, locked Node dependencies in each checkout, and
Playwright Chromium/WebKit. Product Python dependencies come from the transferred
Docker image. Additional tools needed by a particular infra/deployment task can
be installed under administrator control when that task is performed.

Docker restore imports existing images/data and writes overrides under
`~/.config/hushline/`. It starts dependencies and the app using `--no-deps`, so
**`dev_data` never runs against the restored database**. It uses the new Tailscale
IP for port 8080; PostgreSQL and LocalStack remain loopback-bound. It refuses
existing Hush Line containers or colliding target volumes. A partial Docker
restore requires inspecting/removing only the newly created handoff resources
before retrying; it does not automatically delete any data.

To manage this restored stack while retaining its volume bindings:

```sh
docker compose -p hushline \
  -f ~/hushline/docker-compose.yaml \
  -f ~/.config/hushline/handoff-compose.json \
  -f ~/.config/hushline/handoff-ports.yaml ps
```

The existing code runner deliberately resets its local test stack during issue
work; this script does not change that policy. Export any development data you
intend to retain beyond that normal reset.

## 4. Complete account-bound setup and verify

In the **standard user's** session:

1. Open Proton Mail Bridge, sign in to the Hush Line account, and configure Mail
   for the same addresses used by the existing agents. Allow the required macOS
   Mail automation prompts. Do not import the old user's entire Mail database.
   The Mail command cursor was copied; do not run `--initialize` to replace it.
2. Run `gh auth status`. If credentials were in the old Keychain, use `gh auth login`
   and select the expected runner identity (`hushline-dev` for the code runner).
   Verify GitHub CLI authentication for every required account; do not place tokens
   in command arguments. Git remotes and signed commits must retain their policies.
3. Load the copied SSH signing keys as needed using `ssh-add --apple-use-keychain`
   in this user's Terminal. Enter passphrases interactively. Both `.ssh/id_ed25519`
   and `.ssh/hushline_docs_launchd_signing` are exercised by doctor. First GitHub
   SSH connections may require host-key verification.
4. Run `codex login status` for each restored profile. If sign-in is needed, run
   `CODEX_HOME="$HOME/.codex-hushline-agents" codex login` (and likewise for the
   other profiles). File-based authentication can be moved; OS credential-store
   authentication requires fresh sign-in. See [Codex authentication](https://developers.openai.com/codex/auth/).
5. Reauthenticate the dedicated LinkedIn browser profile if its cookies depended
   on the old Keychain. Inspect the sales/social env configuration for account or
   machine-specific settings. Copied profiles do not imply sessions still work.

```sh
cd ~/hushline-handoff
python3.13 hushline_mac_handoff.py doctor
```

Doctor checks GUI access, GitHub, each Git checkout/remote, Codex profile logins,
both signing keys, Docker, Tailscale, the app, and the Mail agent's body-free
`--diagnose` mode. It withholds subprocess output that might contain records or
credentials. When a check fails, run that check locally to resolve it without
posting private output. It does not send email, publish posts, create commits,
or spend a Codex request merely to prove authentication.

## 5. Activate and observe

After doctor passes, verify the old Mac's Hush Line jobs are still stopped, and
that Mail/social account setup is complete:

```sh
python3.13 ~/hushline-handoff/hushline_mac_handoff.py activate --source-stopped
```

This repeats doctor, then enables/loads only jobs that were enabled and loaded on
the old Mac. Existing disabled/unloaded jobs remain disabled. Original schedules
and RunAtLoad behavior remain intact; activation can immediately start jobs whose
RunAtLoad is true. Do not use this phase merely to test script syntax.

Verify the app at the printed Tailscale URL and the runner dashboard at the same
IP on port 8765. Check the dashboard and private local logs through the next
scheduled cycles. A loaded periodic job can correctly have no PID; loading alone
does not demonstrate successful email delivery or social publication. On the old
Mac, the feature-post runner's most recent recorded exit was 1; inspect its logs
and account setup rather than assuming migration fixes that existing failure.

After verification, retain the old machine as an offline rollback copy until
satisfied, then remove redundant private bundles using your normal retention
policy. Deleting a copy is not a guarantee of forensic erasure.

## Rollback

On the **new** Mac, run:

```sh
python3.13 ~/hushline-handoff/hushline_mac_handoff.py deactivate
```

This disables/unloads Hush Line jobs and stops its development containers. If a
job is busy, let it finish and rerun. Verify detached/manual work has finished too.
Do not resume the old machine while new jobs can still run. Then on the old Mac:

```sh
python3 ~/hushline-agents/agents/product/code/scripts/hushline_mac_handoff.py resume-source --target-stopped
```

This restores the recorded source container and job states. It does not merge
new work back from the target; preserve and reconcile such work first. The
`--target-stopped` flag is an operator assertion, not a remote shutdown command.
Discard the old target activation receipt/bundle after rollback; a new cutover
needs a fresh export and source state. Archive the previous
`~/.hushline-handoff-source.json` before that new export.

## Validation without a migration

```sh
python3 -m pytest -q agents/product/code/tests/test_mac_handoff.py
python3 -m ruff check agents/product/code/scripts/hushline_mac_handoff.py agents/product/code/tests/test_mac_handoff.py
python3 -m mypy agents/product/code/scripts/hushline_mac_handoff.py
bash -n agents/product/code/scripts/bootstrap_hushline_mac.sh
```

Tests use temporary files and mocked service commands. A real transfer, GUI
permissions, authentication, Docker restore, and successful scheduled cycles on
the target must still be verified during the handoff.

## Dependency worker authentication

The code worker checks every ten minutes and processes trusted Dependabot PRs and
security alerts before ordinary issue work. Its installed `CODEX_HOME` must use
`/Users/hushline-agent/.codex`, the shared login maintained by the runtime account.
Do not restore a copied `auth.json` into an isolated worker profile: refreshing
the main login does not refresh that copy. The headless installer enforces the
shared profile for the code worker while preserving other jobs’ configurations.

If dependency work stalls, inspect the latest code-agent log for authentication
errors and verify its actual rate-limit preflight, not only `codex login status`.
An installed ten-minute schedule and an exit code of zero alone do not prove that
PR assessment ran. Preserve audit, signing, review, and merge gates during repair.
