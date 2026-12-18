#!/bin/bash
# Run with sudo on the NEW Mac. Repairs public software installed with umask 077.
set -euo pipefail
if [[ "$(id -u)" != 0 ]]; then
  echo 'Run this script with sudo from glennsorrentino.' >&2
  exit 1
fi
if [[ ! -d /Users/hushline-agent || ! -d /opt/homebrew/Cellar ]]; then
  echo 'Expected new-Mac accounts and Homebrew installation are missing.' >&2
  exit 1
fi
# Public package files only. No home directories, credentials, or ownership changes.
for directory in Cellar Caskroom bin sbin opt lib include share; do
  location="/opt/homebrew/$directory"
  if [[ -d "$location" && ! -L "$location" ]]; then
    /bin/chmod -R go+rX "$location"
    /usr/bin/find "$location" -type l -exec /bin/chmod -h go+rx {} +
  fi
done
# Public OpenSSL configuration and CA bundle; never recurse through private key directories.
/bin/chmod go+rx /opt/homebrew/etc/openssl@3 /opt/homebrew/etc/ca-certificates
/bin/chmod go+r /opt/homebrew/etc/openssl@3/openssl.cnf
/bin/chmod -h go+rx /opt/homebrew/etc/openssl@3/cert.pem
# Only expose the recognized public Homebrew Git default, never arbitrary custom config.
git_config=/opt/homebrew/etc/gitconfig
if [[ "$(/opt/homebrew/bin/git config --file "$git_config" --name-only --list)" == credential.helper ]] \
  && [[ "$(/opt/homebrew/bin/git config --file "$git_config" --get credential.helper)" == osxkeychain ]]; then
  /bin/chmod go+r "$git_config"
else
  echo 'Unexpected system Git configuration; review its permissions separately.' >&2
  exit 1
fi
# Docker's cask also creates root-owned CLI links outside Homebrew.
for name in docker docker-compose docker-credential-desktop docker-credential-osxkeychain \
  docker-credential-ecr-login kubectl.docker; do
  link="/usr/local/bin/$name"
  if [[ -L "$link" ]]; then
    case "$(/usr/bin/readlink "$link")" in
      /Applications/Docker.app/*) /bin/chmod -h go+rx "$link" ;;
    esac
  fi
done
# Restore the admin's explicitly requested SSH access, alongside the runner account.
/usr/sbin/dseditgroup -o edit -a glennsorrentino -t user com.apple.access_ssh
/usr/bin/sudo -H -u hushline-agent /opt/homebrew/bin/python3.13 --version
/usr/bin/sudo -H -u hushline-agent /opt/homebrew/bin/node --version
/usr/bin/sudo -H -u hushline-agent /opt/homebrew/bin/gh --version
printf '%s\n' 'Public tool permissions repaired; administrator SSH access restored.'
