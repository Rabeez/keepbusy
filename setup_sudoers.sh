#!/usr/bin/env bash
# Install a scoped, passwordless sudoers rule so `awake` mode can toggle
# `pmset disablesleep` without prompting. Only that exact command is allowed.
#
# NOTE: Remove later with: sudo rm /etc/sudoers.d/keepbusy-pmset
set -euo pipefail

USER_NAME="$(whoami)"
RULE_FILE="/etc/sudoers.d/keepbusy-pmset"
RULE="${USER_NAME} ALL=(root) NOPASSWD: /usr/bin/pmset -a disablesleep *"

echo "This will create ${RULE_FILE} with:"
echo "    ${RULE}"
echo

TMP="$(mktemp)"
echo "${RULE}" > "${TMP}"

# Validate before installing so we never break sudo.
if ! sudo visudo -cf "${TMP}"; then
  echo "Validation failed; not installing." >&2
  rm -f "${TMP}"
  exit 1
fi

sudo install -m 0440 -o root -g wheel "${TMP}" "${RULE_FILE}"
rm -f "${TMP}"

echo "Installed. Verify with: sudo -n /usr/bin/pmset -a disablesleep 0"
echo "Remove later with: sudo rm ${RULE_FILE}"
