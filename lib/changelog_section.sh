#!/usr/bin/env bash
# changelog_section.sh VERSION [FILE [HEADING]]: the body of one version's section; exit 1 when it is missing or empty.
# FILE defaults to CHANGELOG.md, HEADING (the template of the heading, "## {version} ({date})") to the form of Keep a Changelog.
set -u
version=${1:-}; file=${2:-CHANGELOG.md}; template=${3:-}
[ -n "$version" ] && [ -r "$file" ] || { echo "usage: changelog_section.sh VERSION [FILE [HEADING]]" >&2; exit 2; }
if [ -z "$template" ]; then
  body=$(awk -v v="$version" '
    /^## \[/ { if (on) exit; on = (index($0, "## [" v "]") == 1); next }
    on { print }
  ' "$file")
else
  prefix=${template//\{version\}/$version}; prefix=${prefix%%\{date\}*}
  prefix=$(printf '%s' "$prefix" | sed -e 's/[[:space:]:,(–—-]*$//')
  level=$(printf '%s' "$template" | sed -e 's/[^#].*$//' | awk '{ print length($0) }')
  body=$(HEAD_PREFIX=$prefix awk -v lvl="$level" '
    BEGIN { p = ENVIRON["HEAD_PREFIX"] }
    /^#+ / { match($0, /^#+/); if (on && RLENGTH <= lvl) exit }
    index($0, p) == 1 && !on && substr($0, length(p) + 1) !~ /^([0-9A-Za-z]|\.[0-9])/ { on = 1; next }
    on { print }
  ' "$file")
fi

body=$(printf '%s\n' "$body" | sed -e '/./,$!d' | sed -e ':a' -e '/^\n*$/{$d;N;ba' -e '}')
[ -n "$body" ] || { echo "changelog_section.sh: no section for $version in $file" >&2; exit 1; }
printf '%s\n' "$body"
