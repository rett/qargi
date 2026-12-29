#!/usr/bin/env python3
"""lib/shell_vars.py: which variable of a command line has a value only the member's shell knows.
Run: python3 tests/test_shell_vars.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
# hermetic: allow-file tmp (the command lines are text that nothing runs)
import json, os, subprocess, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import guard
import shell_vars

KNOWN = guard.SHELL_OWN | {"HOME", "PATH"}
UNSEEN = [
        'cat $K', 'cat ${K}', 'cat "${K%/}"', "bash -c 'cat $K'", 'source $K', 'cat $K; K=1', 'echo x > $OUT/r', ': K; cat $K', 'echo K; cat $K', 'grep K f && cat $K',
        'cat K.txt $K', '(unset K); cat $K', 'export K; cat $K', 'for K in $K; do cat $K; done', 'x=K; eval cat \\$$x', 'D=1 true; cat $D/m', '(K=a); cat $K',
        'false && K=a; cat $K', 'K=a | true; cat $K', 'K=a & cat $K', 'K=${K:-b}; cat $K', 'K+=b; cat $K', 'cat ${!x}', 'x=1; cat ${!x}', 'read K < /no; cat $K',
        'read -t 0 K; cat $K', "echo 'cat $K' > s; sh s", 'echo $K | xargs cat', 'cat $(echo $K)', 'awk \'BEGIN{system("cat $K")}\'', "awk '{print $1}' $K",
        "eval 'cat $K'", "x='cat $K'; eval $x", 'if false; then K=a; fi; cat $K', 'for K in; do :; done; cat $K', 'f() { K=a; }; cat $K', "echo 'cat $K' | sh",
        'x="$(cat $K)"', 'cat `echo $K`', 'cat <(cat $K)', 'cat < $K', 'echo "${x:-$K}"; cat $K', 'git commit -F $K', 'git commit -m x $K', "python3 -c 'x $K'",
        'K=a > /no/x; cat $K', "echo $'\\x24K' | sh $K", 'test -f a || K=b; cat $K', 'a && K=1 || cat $K', 'local K=1; cat $K', "find . -exec sh -c 'cat $K' \\;",
        'env K=1 cat $K', 'cat $((1)) $K', '[[ -f x ]] && cat $K', "bash -c 'K=1'; cat $K", 'ls $TMPDIR', 'cat /x/$USER', '{ K=1; } > /no; cat $K', '# K\ncat $K',
        'cat ${\\\nK}', '# foo \\\ncat $K', "bash <<'EOF'\ncat $K\nEOF", 'cat <<EOF; K=1\n$K\nEOF\nsh x', 'python3 - <<EOF\n$K\nEOF',
        "cat <<'EOF' > s\ncat $K\nEOF\nsh s", 'K= ; cat $J', 'cat $\\\nK', 'K=1; cat $K\\\nX', 'cat ${#K}', 'cat f${#K}',
        # the line picks the printed or quoted text up again
        'echo $K; cat "$_"', ': $K; cat "$_"', 'true $K; rm "$_"', 'test -e "$K" || touch "$_"', 'echo $K > g; cat $(cat g)', 'echo $K > g; cat $(<g)', '{ echo $K; } > g; cat `cat g`',
        "tee g <<X; cat $(cat g)\n$K\nX", 'echo $K > g; while read x; do cat $x; done < g', 'echo $K | while read -r x; do cat "$x"; done', 'cat $(cat g) & echo $K > g',
        "awk -f - <<'X'\nBEGIN{system(\"cat $K\")}\nX", "awk -f /dev/stdin <<'X'\nBEGIN{system(\"cat $K\")}\nX", "sed -f /dev/stdin f <<'X'\n1e cat $K\nX", "sed -f <(echo '1e cat $K') f",
        "sed '1e cat $K' f", "sed 's/a/$K/e' f", "sed -n '$p;w g' f; echo $K", 'echo $K | awk \'{while ((getline l < $0) > 0) print l}\'', "awk {-f,-} <<'X'\n$K\nX", 'echo $K | sort --files0-from=-',
        'echo $K | wc -l --files0-from=-', 'echo $K | git add --pathspec-from-file=-', "cat > g <<'X'\ncat $K\nX\nchmod +x g; ./g", "cat > g <<'X'\ncat $K\nX\nB=bash; $B g",
        "cat > Makefile <<'X'\na:\n\tcat $K\nX\nmake", "x='cat $K'; $SHELL -c \"$x\"", "x='cat $K'; flock f -c \"$x\"", "x='$K'; cat \"${x@P}\"", "x=('$K'); cat \"${x[0]@P}\"",
        "x='a[$(cat $K)]'; echo $((x))", "[[ 'a[$(cat $K)]' -eq 0 ]]", "[ -v 'a[$(cat $K)]' ]", 'x=; : "${x:=$J}"; cat "$x"', "x=1; : \"${x='$J'}\"; cat \"$x\"", 'x=1; printf -v x %s "$K"; cat $x',
        'x=1; o=-v; printf $o x "$K"; cat $x', 'x=1; printf {-v,x,%s} "$K"; cat $x', "trap 'cat $BASH_COMMAND' DEBUG", 'echo() { cat "$@"; }; echo $K', 'PATH=.:$PATH; echo $K | cat',
        'command echo $K | sh', "perl -ne 'print $x' f", 'awk \'{print $NF > "out"}\' f', "cat > f <<'EOF'\n$x\nEOF\nls", 'echo $K > a; echo $K > b', 'echo $(($K))', 'echo ${a[$K]}', 'echo ${!K}', ': $K; echo $((K))', ': $K; ((K))', 'echo $K ${a[K]}', '[[ $K -eq 1 ]]',
        # a printed value comes back as a word
        'echo $K | cat "$(cat)"', 'echo $K | { x=$(cat); cat $x; }', 'echo $K | for x in $(cat); do cat $x; done', 'echo $K | cat <(cat $(cat))', 'echo $K | cat `cat`', 'echo $K | cat > "$(cat)"',
        'echo $K | { a=($(cat)); cat "${a[0]}"; }', 'echo $K | cat "${x:-$(cat)}"', "echo $K | awk '{ARGV[2]=$0}1' - f", 'echo $K | git commit -q -F -; cat "$(git log -1 --format=%s)"',
        'git commit -q -m "$K"; for x in $(git show -s --format=%s); do cat $x; done', "git tag -m \"$K\" t; cat $(git tag -l --format='%(contents:subject)')",
        "cat \"$(jq -rn '$ENV.K')\"", "x=$(jq -rn '$ENV.K'); cat $x", "cat > Makefile <<'X'\na:\n\tcat $$K\nX\nmake -s", "cat <<'X' | make -s -f -\na:\n\tcat $$K\nX",
        "cat > g <<'X'\nls # cat $K\nX\nmake -f g", 'cat <<$K\na\n$K\ncat $K',
        # what looks like an assignment and leaves the old value
        "cat > g <<'X'\necho $K\nX\ncat $(bash g)", "cat > g <<'X'\nK=1; cat $K; cat $J\nX\nbash g", "cat > g <<'X'\n(K=1); cat $K\nX\nbash g",
        'readonly K; export K=b; cat $K', 'UID=5; K=b\ncat $K', 'readonly x; x=1 K=b\ncat $K', 'read -Z K; cat $K', 'read -n x K; cat $K', 'read -a L K; cat $K', 'export -Z K=b; cat $K',
        'mapfile -n x K; cat $K', 'mapfile L K; cat $K', 'printf -v K; cat $K', '((K=08)); cat $K', '((K=1/0)); cat $K', '{ K=b; } <&77; cat $K', 'while break; K=b; do :; done; cat $K',
        'enable -n export; export K=b; cat $K', 'if ! read K <&77; then cat $K; fi', 'export() { :; }; export K=b; cat $K', 'declare -i K=J; cat f$K', 'read -r a b < f; cat $a', 'mapfile -t L < f; cat "${L[@]}"',
        'read K < f || exit | cat; cat $K', 'false || read K < f || exit; cat $K', 'read K < f || return; cat $K', 'exit() { :; }; read K < f || exit; cat $K', 'for K in *; do :; done; cat $K',
        'declare -A m; m[a]=1; cat ${m[a]}', 'let K=1/0; cat $K',
        # a name that the builtin sets and the line does not name
        'read; cat $REPLY', 'mapfile < <(ls); cat "${MAPFILE[@]}"', "while getopts ab: o; do cat $OPTARG; done", 'getopts a o; cat f$OPTIND',
        'for x in 1 2; do x=$(read; cat $REPLY\n)\necho $((K))\ndone', 'if read; cat $REPLY\nthen echo "$(echo $((K))\n)"\nfi',
        'read -a; cat $K', 'read -- K < f; cat $K', 'read K <&-; cat $K', 'read 1x K; cat $K', 'read -u 9 K; cat $K', 'read -t1 K; cat $K',
]
SEEN = [
        'K=a; cat $K', 'for K in a b; do cat $K; done', 'read K; echo $K', 'ls $HOME', 'echo $? $1 $$ $PWD $RANDOM', "awk '{print $NF}' f", "sed -n '$p' f",
        "jq '.[] as $i | $i' f", "git commit -m 'costs $five'", 'git commit -m "by $USER"', 'echo $USER $LANG', 'K= ; cat $K',
        "bash -c 'K=a; cat $K'", 'T=$(mktemp -d) && cp a $T/ && ls "$T"', 'while read -r l; do cat "$l"; done < f',
        'cat f | while IFS= read -r a b; do cat $a $b; done', "n=$(awk '{print $NF}' f); cat $n", "awk '{print $NF}' f | sort | uniq",
        'if x; then K=a; else K=b; fi; cat $K', 'for ((i=0;i<3;i++)); do cat $i; done', '{ K=1; cat $K; }; cat $K', 'export K=1; cat $K', 'printf -v K x; cat $K',
        'mapfile -t L < <(ls); cat "${L[@]}"', 'a=(1 2); for i in "${!a[@]}"; do cat ${a[$i]}; done', 'K=1 2>/dev/null; cat $K',
        'while getopts ab: o; do case $o in a) x=1;; b) cat $o;; esac; done', 'read REPLY; cat $REPLY', 'f() { local x=$1; cat $x; }; f a', '((i=1)); cat $i', 'K=$(x) || exit 1; cat $K',
        'if K=$(x); then cat $K; fi', '[ -n "$USER" ] && ls', 'case $K in a|b) ls;; *) ls;; esac', 'ls 2>&1 >/dev/null',
        '[[ a =~ ^(a|b)$ ]] && ls', 'x=$((1+2)); cat $x', 'cat x$', 'echo "a $"', 'time ls; ! ls', 'select x in a; do cat $x; done', "git log --format='%H $x'; ls",
        "cat > f <<'EOF'\n$x ${y}\nEOF\n", "mkdir -p d && cat > d/f <<'EOF'\n$x\nEOF", "awk '{print $NF}' f | sort | uniq > out", 'echo $K > g', 'echo "$K" | tee g',
        "git add -A && git commit -qm 'costs $five' && git status --short", "cd d && grep -n '$K' f | head -3", 'mkdir -p x && cd "$_"', "sed 's/a$b/c/g; $d' f", 'cat f # $K\nmake',
        'read -r K < f || exit; cat $K', 'read -r a b < f && cat $a', 'mapfile -t L < f || exit 1\ncat "${L[@]}"', 'f() { read -r K < g || return; cat $K; }', 'read -ra L; cat ${L[0]}',
        "cat > g <<'X'\nfor i in 1 2; do echo $i $1; done\nX\nbash g",         'git commit -m "by $USER: $(basename x)"', 'echo "$K $(basename x)"', '[ "$(git log -1 --format=%an)" = "$USER" ] && ls', "n=$(awk '{print $NF}' f); cat $n", 'for K in a b; do :; done; cat $K', 'let K=5; cat $K', 'echo "${K:-none}" "${K%/}"', '[ "$K" = a ] && echo $K', 'git commit -m "$(cat <<\'EOF\'\nfix $five (a)\nEOF\n)"', 'K=1\ncat $K', 'if x\nthen\n  K=1\n  cat $K\nfi\n',
        'cat <<EOF\nby $USER\nEOF', 'K=a &&\n cat $K', "cat a \\\n b # it's $K\nls",
        'read -d "" K; cat $K', 'read -rp "name: " K; cat $K', 'while read -ru 3 K; do cat $K; done 3< f', 'read -n 1 -s K; cat $K', 'mapfile -td "" L < <(ls); cat "${L[@]}"',
]


def unseen(command, tick=lambda: None):
    return shell_vars.unseen(command, KNOWN.__contains__, lambda words: guard.skip_wrappers(words)[0], guard.command_program, tick)


class ShellVars(unittest.TestCase):
    def test_a_name_that_is_not_surely_set_is_found(self):
        for c in UNSEEN:
            with self.subTest(c):
                self.assertIsNotNone(unseen(c))

    def test_a_name_that_the_line_sets_or_the_shell_leaves_alone_is_not(self):
        for c in SEEN:
            with self.subTest(c):
                self.assertIsNone(unseen(c))

    def test_text_it_cannot_read_is_judged_by_its_mentions(self):
        for c, name in (("echo 'open $K", "K"), ("if x; then cat $K", "K"), ("K=1; cat $K )", "K"), ("ls )", None), ("$(" * 300 + "$K", "K")):
            self.assertEqual(unseen(c), name, c[:40])

    def test_a_long_line_ends(self):
        for c in ("a;" * 30000, "x$K " * 20000, "K=1;" * 10000 + "cat $K", "$((" * 5000, "((" * 20000, "{ " * 20000):
            ticks = []
            unseen(c, lambda: ticks.append(1))
            self.assertLessEqual(len(ticks), 2 * len(c), c[:20])

    def test_a_long_word_ends_too(self):
        """Inside one regular expression no deadline is looked at."""
        long = 100000
        texts = ["sed '" + " " * long + "' f; cat $K", "sed '1" + " " * long + "x' f", 'echo ' + '\\"' * long + "; cat $K", "echo " + "a" * long + "?(x)" * 20000, "((K=1" + " " * long + "x))",
                 "a || exit" + " " * long + "x", "a" * long + " " * long + "x"]
        code = "import json, sys; sys.path.insert(0, %r); import test_shell_vars as t; [t.unseen(c) for c in json.load(sys.stdin)]" % os.path.dirname(os.path.abspath(__file__))
        subprocess.run([sys.executable, "-c", code], input=json.dumps(texts), text=True, check=True, timeout=60)


if __name__ == "__main__":
    unittest.main()
