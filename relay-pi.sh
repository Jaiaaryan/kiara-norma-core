#!/usr/bin/env bash
set -euo pipefail

case "${1:-}" in
    on|start) action=start ;;
    off|stop) action=stop ;;
    status) action=status ;;
    -h|--help)
        echo "Usage: $0 {on|off|status}"
        exit 0 ;;
    *)
        echo "Usage: $0 {on|off|status}" >&2
        exit 2 ;;
esac

target=relayadmin@192.168.1.41
password_file="${XDG_CONFIG_HOME:-$HOME/.config}/relay-pi/ssh-password"
ssh_command=(ssh -o ConnectTimeout=5 -o StrictHostKeyChecking=yes)
if [[ -r "$password_file" ]]; then
    ssh_command=(sshpass -f "$password_file" "${ssh_command[@]}")
fi

service=relay-cycle.service
status="systemctl show --property=ActiveState --value $service"
if [[ "$action" != status ]]; then
    status="sudo -n systemctl $action $service && $status"
fi
exec "${ssh_command[@]}" "$target" "$status"
