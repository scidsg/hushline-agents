#!/bin/bash
set -euo pipefail
umask 077
guard="$HOME/.local/lib/hushline-storage/with-storage.sh"
/bin/bash "$guard" /usr/bin/true
root='/Volumes/Storage B/hushline-dev/projects'
cd "$(dirname "$0")"
[[ $(pwd -P) == "$root/"* ]] || exit 72
roles="$HOME/Desktop/AGENTS/Documentation"
state="$root/documentation-runs"
mkdir -p "$roles" "$state" "$HOME/Library/LaunchAgents"
install -m 600 runner.py "$state/runner.new"
mv "$state/runner.new" "$state/runner.py"
for role in writer reviewer; do
  title='Technical Writer'
  hour=9
  if [[ $role == reviewer ]]; then title='Documentation Reviewer'; hour=11; fi
  if [[ ! -e "$roles/$title.md" ]]; then install -m 600 "$role.md" "$roles/$title.md"; fi
  label="org.scidsg.hushline-docs-$role"
  plist="$HOME/Library/LaunchAgents/$label.plist"
  python3 - "$label" "$guard" "$state" "$role" "$hour" > "$plist" <<'PY'
import os, plistlib, sys
label, guard, state, role, hour = sys.argv[1:]
home = os.path.expanduser("~")
plistlib.dump(dict(
    Label=label, WorkingDirectory=state,
    ProgramArguments=["/bin/bash", guard, "/bin/bash","-c",
        'umask 077 && cd /var/empty && /usr/bin/python3 -B "$1/runner.py" "$2" 2>> "$1/$2.errors"', "docs",state,role],
    StartCalendarInterval=dict(Hour=int(hour),Minute=0),
    EnvironmentVariables=dict(
        HOME=home, CODEX_HOME=home+"/.codex",
        SSH_AUTH_SOCK=home+"/.local/state/hushline-headless/ssh-agent.sock",
        PATH="/usr/bin:/opt/homebrew/bin:/usr/local/bin:/bin:/usr/sbin:/sbin",
    )),sys.stdout.buffer)
PY
  plutil -lint "$plist"
  domain="gui/$(id -u)"
  if ! launchctl print "$domain/$label" >/dev/null 2>&1; then
    launchctl bootstrap "$domain" "$plist"
  fi
done
