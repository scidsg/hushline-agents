#!/bin/bash
set -euo pipefail
umask 077
root='/Volumes/Storage B/hushline-dev/projects'
[[ $(stat -f %d '/Volumes/Storage B') != "$(stat -f %d /Volumes)" && -d "$root" ]] || exit 72
guard="$HOME/.local/lib/hushline-storage/with-storage.sh"
/bin/bash "$guard" /usr/bin/true
cd "$(dirname "$0")"
[[ $(pwd -P) == "$root/"* ]] || exit 72
runtime="$root/security-runs/runtime"
mkdir -p "$runtime/security" "$HOME/Library/LaunchAgents"
roles="$HOME/Desktop/AGENTS"
mkdir -p "$roles/Security"
for pair in '../AGENTS.SEC.md Policy' 'fix.md Fixer' 'review.md Reviewer' 'red.md Red Team' 'blue.md Blue Team'; do
  dest="$roles/Security/${pair#* }.md"
  if [[ ! -e $dest ]]; then install -m 600 "${pair%% *}" "$dest"; fi
done
if [[ ! -e "$roles/Shared.md" ]]; then
  echo '# Hush Line shared guidance' > "$roles/Shared.md"
fi
for script in exercise.sh run.sh; do
  install -m 600 "$script" "$runtime/security/$script.new"
  mv "$runtime/security/$script.new" "$runtime/security/$script"
done
domain="gui/$(id -u)"
for role in red blue fix review; do
  hour=6
  if [[ $role == red ]]; then hour=1; fi
  if [[ $role == blue ]]; then hour=3; fi
  if [[ $role == review ]]; then hour=8; fi
  label="org.scidsg.hushline-security-$role"
  plist="$HOME/Library/LaunchAgents/$label.plist"
  python3 - "$label" "$runtime/security/run.sh" "$role" "$hour" > "$plist" <<'PY'
import os, plistlib, sys
label, script, role, hour = sys.argv[1:]
home = os.path.expanduser("~")
plistlib.dump(dict(
    Label=label, ProgramArguments=["/bin/bash",home+"/.local/lib/hushline-storage/with-storage.sh",
                                   "/bin/bash",script,role],
    StartCalendarInterval=dict(Hour=int(hour),Minute=0),
    WorkingDirectory=os.path.dirname(script),
    EnvironmentVariables=dict(
        HOME=home, CODEX_HOME=home+"/.codex",
        SSH_AUTH_SOCK=home+"/.local/state/hushline-headless/ssh-agent.sock",
        PATH=home+"/.local/hushline-runtime/bin:/usr/bin:/opt/homebrew/bin:/usr/local/bin:/bin:/usr/sbin:/sbin",
    )),sys.stdout.buffer)
PY
  plutil -lint "$plist"
  if ! launchctl print "$domain/$label" >/dev/null 2>&1; then
    launchctl bootstrap "$domain" "$plist"
  fi
done
