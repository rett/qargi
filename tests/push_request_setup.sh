# shellcheck shell=bash
# shellcheck disable=SC2034,SC2154  # the variables are read by the files that source this one; rc comes from finish_auto_setup.sh
# What tests/test_push_request.sh and tests/test_push_request_answers.sh share, sourced from the root of the checkout after tests/hermetic.sh.
# shellcheck source=finish_auto_setup.sh
. tests/finish_auto_setup.sh
M=$T/mail K=$S/push-requests/app RB=refs/heads/push/requests
mkdir "$M"
answers '.roles = {build: {base: "develop", push: {mode: "none"}, effort: "high"}} | .budget_cents = 100'
pr() { run "$DA" push-request "$@"; }
rtip() { git -C "$R" rev-parse -q --verify "$RB" 2>/dev/null || echo none; }
untouched() { git -C "$R" rev-parse HEAD; git -C "$R" symbolic-ref HEAD; sha256sum < "$R/.git/index"; git -C "$R" status --porcelain; ls -A "$R"; }
newest() { git -C "$R" cat-file blob "$RB:$(git -C "$R" ls-tree -r --name-only "$RB" | grep 'json$')"; }
# refuses CODE CAUSE WHAT ARGS...: the call is refused with CODE (and the cause, unless empty), and no request is written, kept or sent
refuses() {
  local want=$1 cause=$2 what=$3 before; shift 3; before="$(rtip) $(find "$K" -name '*.json' 2>/dev/null | wc -l)"
  pr "$@"
  if [ "$rc" = 1 ] && [ "$(code)" = "$want" ] && { [ -z "$cause" ] || grep -q "cause=$cause" "$T/e"; } && [ "$(rtip) $(find "$K" -name '*.json' 2>/dev/null | wc -l)" = "$before" ]; then ok "$what: $want${cause:+ ($cause)}"
  else no "$what: rc=$rc code=$(code) $(out)"; fi
}
NUM=0
answer() { # WORD BRANCH NEW [JSON]: the next answer of the program outside
  local n q; NUM=$((NUM + 1)); n=$(printf '%032x' "$NUM"); q=${NONCE:-$(cd "$K" && jq -rs --arg b "$2" --arg c "$3" 'map(select(.branch == $b and .new == $c)) | .[0].nonce' ./*[0-9a-f].json)}
  jq -nc --arg n "$n" --arg q "$q" --arg w "$1" --arg b "$2" --arg c "$3" --argjson more "${4:-{\}}" '{v: 1, nonce: $n, project: "example", role: "lead", request: $q, word: $w, detail: "", branch: $b, new: $c, origin: null, runs: [], failed: [], develop: null, develop_read_at: null, at: "2026-01-01T00:00:00Z"} + $more' > "${TO:-$M}/$NUM-result-$n.txt"
}
NEXT=refs/heads/push/develop-next
place() { git -C "$R" update-ref "$NEXT" "$1"; }                                          # COMMIT
merge_of() { # HEAD OLD [MESSAGE]: the merge of the feature that stands at HEAD
  git -C "$R" commit-tree "$1^{tree}" -p "$2" -p "$1" -m "${3:-Merge branch '$(git -C "$R" for-each-ref --points-at "$1" --format='%(refname:short)' refs/heads/feature/ | head -n 1)' into develop}"
}
finished() { # COMMIT: the journal line that feature finish writes for a merge on the ref, written here for a merge that no finish made
  grep '"push-request:feature"' "$S/ref-journal.jsonl" | tail -1 | jq -c --arg r "$NEXT" --arg c "$1" '.verb = "feature:finish-next" | .ref = $r | .old = ("0" * 40) | .new = $c' >> "$S/ref-journal.jsonl"
}
passed() { # NAME: the record of a pass at the head of the feature, made from the one that a real feature verify wrote for fa
  local h; h=$(tip "feature/$1")
  jq --arg h "$h" --arg t "$(git -C "$R" rev-parse "$h^{tree}")" '.sha = $h | .tree = $t' "$S/releases/app-feature_fa.json" > "$T/rec.new" && mv "$T/rec.new" "$S/releases/app-feature_$1.json"
}
