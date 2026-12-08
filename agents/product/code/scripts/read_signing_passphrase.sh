#!/bin/sh
# Invoked only by ssh-add's private askpass pipe; never log its output.
exec /usr/bin/security find-generic-password \
  -a hushline-agent -s 'Hush Line runner SSH signing' -w \
  "$HOME/Library/Keychains/login.keychain-db"
