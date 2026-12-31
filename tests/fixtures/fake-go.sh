#!/bin/sh
# Stand-in for go: `install PKG@VERSION` logs to go-log and writes $GOBIN/NAME; `version -m FILE` prints its mod line, else exit 1.
d=$(dirname "$0")
case "$1" in
  install)
    echo "install $2" >> "$d/go-log"
    pkg=${2%@*}; ver=${2#*@}; name=${pkg##*/}
    [ -n "$GOBIN" ] || { echo "fake go: GOBIN is not set" >&2; exit 1; }
    [ "$ver" != v0.0.0-broken ] || { echo "go: $pkg@$ver: no matching version"; exit 1; }
    mkdir -p "$GOBIN"
    printf '#!/bin/sh\necho %s\n' "$ver" > "$GOBIN/$name"; chmod 755 "$GOBIN/$name"
    printf '%s %s\n' "$pkg" "$ver" > "$GOBIN/.$name.mod"
    ;;
  version)
    [ "$2" = -m ] || { echo "go version go1.22.0 linux/amd64"; exit 0; }
    f=$3; side="$(dirname "$f")/.$(basename "$f").mod"
    [ -f "$side" ] || { echo "go: $f: not a Go executable" >&2; exit 1; }
    read -r pkg ver < "$side"
    printf '%s: go1.22.0\n\tpath\t%s\n\tmod\t%s\t%s\th1:0000\n' "$f" "$pkg" "$pkg" "$ver"
    ;;
  *) echo "fake go: unknown verb $1" >&2; exit 2;;
esac
