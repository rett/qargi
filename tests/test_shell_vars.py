#!/usr/bin/env python3
"""lib/shell_vars.py: which variable of a command line has a value only the member's shell knows.
Run: python3 tests/test_shell_vars.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
# hermetic: allow-file tmp (the command lines are text that nothing runs)
import os, sys, unittest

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
        'read K <&-; cat $K', 'read 1x K; cat $K', 'read -u 9 K; cat $K', 'read -t1 K; cat $K',
]
SEEN = [
        'K=a; cat $K', 'for K in a b; do cat $K; done', 'read K; echo $K', 'ls $HOME', 'echo $? $1 $$ $PWD $RANDOM', "awk '{print $NF}' f", "sed -n '$p' f",
        "jq '.[] as $i | $i' f", "perl -ne 'print $x' f", "git commit -m 'costs $five'", 'git commit -m "by $USER"', 'echo $USER $LANG', 'K= ; cat $K',
        "bash -c 'K=a; cat $K'", 'T=$(mktemp -d) && cp a $T/ && ls "$T"', 'while read -r l; do cat "$l"; done < f',
        'cat f | while IFS= read -r a b; do cat $a $b; done', "n=$(awk '{print $NF}' f); cat $n", "awk '{print $NF}' f | sort | uniq",
        'if x; then K=a; else K=b; fi; cat $K', 'for ((i=0;i<3;i++)); do cat $i; done', '{ K=1; cat $K; }; cat $K', 'export K=1; cat $K', 'printf -v K x; cat $K',
        'mapfile -t L < <(ls); cat "${L[@]}"', 'a=(1 2); for i in "${!a[@]}"; do cat ${a[$i]}; done', 'K=1 2>/dev/null; cat $K',
        'while getopts ab: o; do case $o in a) x=1;; b) cat $OPTARG;; esac; done', 'f() { local x=$1; cat $x; }; f a', '((i=1)); cat $i', 'K=$(x) || exit 1; cat $K',
        'if K=$(x); then cat $K; fi', '[ -n "$USER" ] && ls', 'case $K in a|b) ls;; *) ls;; esac', 'ls 2>&1 >/dev/null', 'awk \'{print $NF > "out"}\' f',
        '[[ a =~ ^(a|b)$ ]] && ls', 'x=$((1+2)); cat $x', 'cat x$', 'echo "a $"', 'time ls; ! ls', 'select x in a; do cat $x; done', "git log --format='%H $x'; ls",
        "cat > f <<'EOF'\n$x ${y}\nEOF\nls", 'git commit -m "$(cat <<\'EOF\'\nfix $five (a)\nEOF\n)"', 'K=1\ncat $K', 'if x\nthen\n  K=1\n  cat $K\nfi\n',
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


if __name__ == "__main__":
    unittest.main()
