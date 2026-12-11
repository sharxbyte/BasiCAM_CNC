#!/usr/bin/env bash
# Removes BasiCAM CNC: only the files it installed. Settings and projects stay.   uninstall.sh [--yes]
set -u
dir="$(cd "$(dirname "$(readlink -f "$0")")" && pwd -P)"
[ -n "$dir" ] && [ "$dir" != / ] && [ -f "$dir/.basicam-install" ] || { echo "No BasiCAM CNC installation in $dir" >&2; exit 1; }
if [ "${1:-}" != --yes ]; then
    printf 'Remove BasiCAM CNC from %s? [y/N] ' "$dir"
    read -r answer || exit 1
    case "$answer" in y|Y|yes) ;; *) exit 1 ;; esac
fi
# the shortcuts, by their exact names
while IFS= read -r path; do
    case "$path" in
        */bin/basicam-cnc) [ "$(readlink "$path")" = "$dir/basicam-cnc" ] && rm -f -- "${path:?}" ;;
        */basicam-cnc.desktop|*/basicam-cnc.png) rm -f -- "${path:?}" ;;
    esac
done < "$dir/.basicam-shortcuts"
# the installed files, one by one from the list; then the folders that are empty now
tail -n +2 "$dir/.basicam-install" | while IFS= read -r path; do
    case "$path" in ""|/*|*../*|*/) ;; *) rm -f -- "${dir:?}/${path:?}" ;; esac
done
tail -n +2 "$dir/.basicam-install" | grep '/$' | sort -r | while IFS= read -r path; do
    case "$path" in /*|*../*) ;; *) rmdir -- "${dir:?}/${path:?}" 2>/dev/null ;; esac
done
rm -f -- "${dir:?}/.basicam-shortcuts" "${dir:?}/.basicam-install" "${dir:?}/uninstall.sh"
rmdir -- "${dir:?}" 2>/dev/null || echo "Some files in $dir were not installed by BasiCAM CNC and stay."
echo "BasiCAM CNC was removed."
