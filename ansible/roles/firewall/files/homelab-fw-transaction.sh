#!/bin/sh
# Restore only the previous Homelab table and boot file; never flush unrelated tables.
set -eu
umask 077
state=/var/lib/homelab-firewall
boot=/etc/nftables.conf
service=nftables.service
short=homelab-fw-rollback.timer
long=homelab-fw-deadman.timer
mkdir -p "$state"
chmod 0700 "$state"
exec 9>"$state/lock"
flock -x 9

record() {
    printf '%s\n' "$2" > "$1.tmp"
    mv -f "$1.tmp" "$1"
    sync -f "$1"
}
current() {
    test -s "$state/current" || return 1
    name=$(cat "$state/current")
    case "$name" in snapshot.*) ;; *) return 1 ;; esac
    case "$name" in */*) return 1 ;; esac
    snap="$state/$name"
    test -d "$snap" && test -f "$snap/status"
}
stop_timers() {
    systemctl stop "$short" 2>/dev/null || true
    systemctl disable --now "$long" 2>/dev/null || true
}
case "${1:-}" in
    apply)
        # The candidate has already been rendered away from the boot path.
        candidate="$state/candidate.nft"
        seconds=${2:?rollback seconds}
        deadman=${3:?deadman minutes}
        case "$seconds:$deadman" in *[!0-9:]*) exit 64 ;; esac
        test "$seconds" -gt 0
        test -f "$candidate" && test ! -L "$candidate"
        if current; then
            test "$(cat "$snap/status")" != pending || { echo 'Unresolved firewall transaction' >&2; exit 1; }
        elif test -e "$state/current"; then
            echo 'Missing firewall transaction snapshot' >&2; exit 1
        fi
        # Do not overwrite an in-flight legacy dead-man timer.
        if systemctl is-active --quiet "$short" || systemctl is-active --quiet "$long"; then
            echo 'Active rollback timer; resolve previous transaction first' >&2; exit 1
        fi
        nft -c -f "$candidate"
        snap=$(mktemp -d "$state/snapshot.XXXXXX")
        nft list tables > "$snap/tables"
        printf 'table inet homelab\ndelete table inet homelab\n' > "$snap/live.nft"
        if grep -qx 'table inet homelab' "$snap/tables"; then
            nft list table inet homelab >> "$snap/live.nft"
        fi
        nft -c -f "$snap/live.nft"
        test ! -L "$boot"
        if test -f "$boot"; then cp -a "$boot" "$snap/boot"; fi
        enabled=$(systemctl is-enabled "$service" 2>/dev/null || true)
        case "$enabled" in enabled|disabled) ;; *) echo 'Unexpected nftables enablement' >&2; exit 1 ;; esac
        record "$snap/enabled" "$enabled"
        record "$snap/deadman" "$deadman"
        record "$snap/status" pending
        sync -f "$snap"
        record "$state/current" "${snap##*/}"
        # Both timers must be armed before potentially disconnecting the controller.
        if test "$deadman" -gt 0; then
            systemctl enable --now "$long"
            systemctl is-active --quiet "$long"
        fi
        systemctl reset-failed homelab-fw-rollback.service 2>/dev/null || true
        systemd-run --unit=homelab-fw-rollback --on-active="${seconds}s" --timer-property=AccuracySec=1s /usr/local/sbin/homelab-fw-transaction restore
        systemctl is-active --quiet "$short"
        install -m 0755 "$candidate" "$boot.homelab-next"
        mv -f "$boot.homelab-next" "$boot"
        sync -f "$boot"
        nft -f "$boot"
        systemctl enable "$service"
        ;;
    restore)
        current || { echo 'No saved firewall snapshot' >&2; exit 1; }
        test "$(cat "$snap/status")" = pending || exit 0
        # A single nft batch replaces only the saved table, so no open gap and no Docker table changes.
        nft -c -f "$snap/live.nft"
        nft -f "$snap/live.nft"
        if test -f "$snap/boot"; then
            cp -a "$snap/boot" "$boot.homelab-next"
            mv -f "$boot.homelab-next" "$boot"
            sync -f "$boot"
        else
            rm -f "$boot"
        fi
        if test "$(cat "$snap/enabled")" = enabled; then systemctl enable "$service"; else systemctl disable "$service"; fi
        record "$snap/status" restored
        stop_timers
        logger -t homelab-deadman 'Previous Homelab firewall table and boot file restored'
        ;;
    confirm-ssh)
        if ! current || test "$(cat "$snap/status")" != pending; then
            echo 'No pending firewall transaction' >&2; exit 1
        fi
        systemctl stop "$short"
        if test "$(cat "$snap/deadman")" -eq 0; then record "$snap/status" committed; fi
        ;;
    disarm)
        if ! current || test "$(cat "$snap/status")" != pending; then
            echo 'No pending firewall transaction' >&2; exit 1
        fi
        record "$snap/status" committed
        stop_timers
        logger -t homelab-deadman 'Firewall transaction confirmed'
        ;;
    *) echo 'Usage: homelab-fw-transaction apply SECONDS MINUTES|restore|confirm-ssh|disarm' >&2; exit 64 ;;
esac
