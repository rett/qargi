#!/usr/bin/env python3
"""qargi lead usage | compact-check and the advice line (lib/lead_usage.py), from fixture transcripts, run registries and git repositories.
Nothing reads the real session files: HOME is a fresh directory and the transcripts are written under it, where the runtime's definition
(resources.transcripts of lib/providers/claude-code.json) says they live. Offline. Run: python3 tests/test_lead_usage.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import argparse, io, json, locale, os, re, subprocess, sys, tempfile, time, unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import lead_usage  # noqa: E402
import run_state  # noqa: E402
import provider as P  # noqa: E402
BIN = os.path.join(ROOT, "bin", "qargi")
LEADPY = os.path.join(ROOT, "lib", "lead_usage.py")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.net", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.net"}


UNKNOWN = "window unknown; set lead.context_window"             # what stands for a percentage while the window is only the runtime's guess


def turn(inp=3, read=0, create=0, model="model-a", side=False, kind="assistant"):
    return json.dumps({"type": kind, "isSidechain": side, "message": {"role": kind, "model": model,
                       "usage": {"input_tokens": inp, "cache_read_input_tokens": read, "cache_creation_input_tokens": create, "output_tokens": 77}}})


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="lead.")
        self.home, self.conf, self.state = (os.path.join(self.t, d) for d in ("home", "conf", "state"))
        self.repo = os.path.realpath(os.path.join(self.t, "app"))
        for d in (self.home, os.path.join(self.conf, "projects"), self.state, self.repo):
            os.makedirs(d)
        self.git("init", "-q", "-b", "master")
        self.git("commit", "-q", "--allow-empty", "-m", "one")
        self.git("branch", "develop")
        self.answers = {"schema": 1, "project": "app", "methodology": "gitflow", "repo": {"url": "https://example.net/acme/app", "path": self.repo},
                        "models": {"provider": {"local": "claude-code", "cloud": "claude-platform"}}, "test_command": "true",
                        "lead": {"context_window": 200000}}                                              # a known window, so the fixtures' unknown model ids still give percentages
        self.write_answers()
        key = re.sub(r"[^A-Za-z0-9]", "-", self.repo)
        self.tdir = os.path.join(self.home, ".claude", "projects", key)
        os.makedirs(self.tdir)

    def tearDown(self):
        subprocess.run(["rm", "-rf", self.t])

    def write_answers(self):
        with open(os.path.join(self.conf, "projects", "app.json"), "w") as f:
            json.dump(self.answers, f)

    def git(self, *a, cwd=None):
        r = subprocess.run(["git", "-C", cwd or self.repo, *a], capture_output=True, text=True, env=dict(os.environ, **GIT_ENV))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def env(self, **extra):
        e = dict(os.environ, HOME=self.home, QARGI_CONF=self.conf, QARGI_STATE=self.state, QARGI_PROJECT="app", **GIT_ENV)
        e.update(extra)
        for k in [k for k, v in e.items() if v is None]:
            del e[k]
        return e

    def run_cli(self, *args, cwd=None, **env):
        r = subprocess.run([BIN, *args], capture_output=True, text=True, cwd=cwd or self.repo, env=self.env(**env))
        return r.returncode, r.stdout, r.stderr

    def transcript(self, name, lines, mtime=None):
        p = os.path.join(self.tdir, name + ".jsonl")
        with open(p, "w") as f:
            f.write("\n".join(lines) + "\n")
        if mtime:
            os.utime(p, (mtime, mtime))
        return p

    def assume(self):
        """Take the answer away: the window is the model's, else only the runtime's assumed one."""
        self.answers["lead"] = {}
        self.write_answers()

    def pct(self, tokens):
        """A transcript whose last turn holds exactly that many tokens (window 200000)."""
        return self.transcript("s1", [turn(1, tokens - 1, 0)])


class Usage(Base):
    def test_the_last_assistant_turn_is_the_context_in_use(self):
        self.transcript("s1", [turn(5, 1000, 100), '{"type":"user"}', turn(3, 90000, 2000), '{"type":"user","message":{"role":"user"}}'])
        rc, out, _ = self.run_cli("lead", "usage")
        self.assertEqual(rc, 0)
        self.assertIn("context: 92,003 of 200,000 tokens in use (46%)", out)
        self.assertIn("model: model-a", out)
        self.assertIn("s1.jsonl", out)

    def test_json_has_the_figures(self):
        self.transcript("s1", [turn(3, 49997, 0)])
        rc, out, _ = self.run_cli("lead", "usage", "--json")
        d = json.loads(out)
        self.assertEqual((rc, d["known"], d["tokens"], d["window"], d["percent"], d["session"]), (0, True, 50000, 200000, 25.0, "s1"))
        self.assertEqual(d["window_source"], "answer")
        self.assertGreater(d["bytes"], 0)

    def test_sidechain_and_empty_turns_do_not_count(self):
        self.transcript("s1", [turn(2, 40000, 0), turn(2, 150000, 0, side=True), turn(0, 0, 0, model="<synthetic>"), '{"type":"user"}'])
        self.assertIn("40,002 of 200,000", self.run_cli("lead", "usage")[1])

    def test_a_malformed_line_is_skipped(self):
        self.transcript("s1", [turn(2, 40000, 0), "{not json", "[1,2]", "null", "", "[" * 100000 + "]" * 100000])      # the last one is nested deeper than the parser goes
        self.assertIn("40,002 of 200,000", self.run_cli("lead", "usage")[1])

    def test_a_long_transcript_is_read_from_its_end(self):
        filler = '{"type":"user","message":{"content":"%s"}}' % ("x" * 4000)
        lines = [turn(1, 1000, 0)] + [filler] * 600 + [turn(1, 120000, 0)] + [filler] * 400       # about 4 MB: the turn is several blocks from the end
        self.transcript("s1", lines)
        rc, out, _ = self.run_cli("lead", "usage")
        self.assertIn("120,001 of 200,000", out)

    def test_the_session_id_names_the_transcript(self):
        self.transcript("old", [turn(1, 1000, 0)], mtime=1000)
        self.transcript("mine", [turn(1, 20000, 0)], mtime=2000)
        self.transcript("newest", [turn(1, 90000, 0)], mtime=3000)
        self.assertIn("90,001", self.run_cli("lead", "usage")[1])                                    # no session: the newest of the directory
        self.assertIn("20,001", self.run_cli("lead", "usage", QARGI_LEAD="mine")[1])                 # QARGI_LEAD is the session id
        self.assertIn("1,001", self.run_cli("lead", "usage", "--session", "old", QARGI_LEAD="mine")[1])
        rc, out, _ = self.run_cli("lead", "usage", "--session", "nosuch")
        self.assertEqual(rc, 0)
        self.assertIn("context: unknown (no transcript of session nosuch", out)
        rc, out, _ = self.run_cli("lead", "usage", "--session", "../x")
        self.assertEqual(rc, 0)
        self.assertIn("unknown (../x is not a session id)", out)

    def test_a_lead_id_that_names_no_transcript_reads_no_figure_and_never_the_newest(self):
        """A lead of another runtime has an id of its own: the newest transcript of the work tree is another session's."""
        self.transcript("outgoing", [turn(1, 90000, 0)], mtime=3000)
        for ident in ("codex-lead", "user@host", "a b"):
            rc, out, _ = self.run_cli("lead", "usage", QARGI_LEAD=ident)
            self.assertEqual(rc, 0, ident)
            self.assertIn("context: unknown (", out)
            self.assertNotIn("90,001", out)
            d = json.loads(self.run_cli("lead", "usage", "--json", QARGI_LEAD=ident)[1])
            self.assertEqual((d["known"], d["tokens"], d["percent"], d["transcript"]), (False, None, None, ""), ident)
        rc, out, _ = self.run_cli("lead", "usage", QARGI_LEAD="codex-lead")
        self.assertIn("no transcript of session codex-lead in ", out)
        for unset in (None, ""):                                                                      # no id (unset or empty): the newest of the work tree
            self.assertIn("90,001", self.run_cli("lead", "usage", QARGI_LEAD=unset)[1])
        rc, out, _ = self.run_cli("lead", "compact-check", "--advise", QARGI_LEAD="codex-lead")
        self.assertIn("context: unknown", out)
        self.assertNotIn("45%", out)

    def test_a_transcript_file_can_be_named(self):
        p = self.transcript("elsewhere", [turn(1, 30000, 0)])
        os.rename(p, os.path.join(self.t, "t.jsonl"))
        rc, out, _ = self.run_cli("lead", "usage", "--transcript", os.path.join(self.t, "t.jsonl"))
        self.assertIn("30,001 of 200,000", out)
        rc, out, _ = self.run_cli("lead", "usage", "--transcript", os.path.join(self.t, "none.jsonl"))
        self.assertEqual(rc, 0)
        self.assertIn("unknown (no such file", out)

    def test_it_finds_the_transcript_from_a_subdirectory_of_the_checkout(self):
        self.transcript("s1", [turn(1, 70000, 0)])
        os.makedirs(os.path.join(self.repo, "sub", "dir"))
        self.assertIn("70,001", self.run_cli("lead", "usage", cwd=os.path.join(self.repo, "sub", "dir"))[1])

    def test_the_window_is_the_answer_lead_context_window(self):
        self.transcript("s1", [turn(1, 99999, 0)])
        self.answers["lead"] = {"context_window": 1000000}
        self.write_answers()
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["window"], d["percent"], d["window_source"]), (1000000, 10.0, "answer"))
        self.answers["lead"] = {"context_window": "big"}                                              # not a number: the runtime's window
        self.write_answers()
        self.assertEqual(json.loads(self.run_cli("lead", "usage", "--json")[1])["window"], 200000)

    def test_the_window_follows_the_model_of_the_last_turn(self):
        self.assume()
        self.transcript("s1", [turn(1, 99999, 0, model="model-a"), turn(1, 192117, 0, model="model-b[1m]")])
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["window"], d["window_source"], d["percent"], d["model"]), (1000000, "model", 19.2, "model-b[1m]"))
        self.transcript("s1", [turn(1, 192117, 0, model="model-b-1m")])
        self.assertEqual(json.loads(self.run_cli("lead", "usage", "--json")[1])["window"], 1000000)
        self.transcript("s1", [turn(1, 192117, 0, model="model-b[1m]"), turn(1, 99999, 0, model="model-a")])      # the last turn's model, not an earlier one
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["window"], d["window_source"]), (200000, "assumed"))

    def test_a_plain_model_id_of_the_table_has_its_window_without_a_suffix(self):
        self.assume()
        self.transcript("s1", [turn(1, 197000, 0, model="claude-opus-5-5")])
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["window"], d["window_source"], d["percent"], d["model"]), (1000000, "model", 19.7, "claude-opus-5-5"))
        self.assertIs(d["window_exceeded"], False)
        self.assertIn("context: 197,001 of 1,000,000 tokens in use (19.7%)\n", self.run_cli("lead", "usage")[1])
        self.transcript("s1", [turn(1, 197000, 0, model="claude-opus-5-60")])                           # a sibling the table does not name: only assumed
        self.assertEqual(json.loads(self.run_cli("lead", "usage", "--json")[1])["window_source"], "assumed")

    def shipped_window(self, model):
        """(tokens, source) of a model id by the table the runtime ships (lib/providers/claude-code.json), read through the provider module."""
        tr = P.transcripts("claude-code", self.repo, root=os.path.join(ROOT, "lib", "providers"), home=self.home, conf=self.conf)
        return P.transcript_window(tr, model)

    def test_the_shipped_table_knows_the_claude_models_by_family_and_generation(self):
        one, two = (1000000, "model"), (200000, "model")
        for model in ("claude-opus-4-6", "claude-opus-4-7", "claude-opus-4-8", "claude-opus-5", "claude-opus-5-5", "claude-opus-5-6", "claude-sonnet-5-6", "claude-sonnet-4-6", "claude-sonnet-5",
                      "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5", "claude-fable-5-1", "claude-fable-5-2", "claude-mythos-5", "claude-mythos-5-1",
                      "claude-mythos-5-2", "claude-opus-4-6-20260101", "claude-fable-5-2-20260101", "claude-opus-5-20260101", "claude-opus-5-5-20260901",
                      "claude-opus-5-6-20261215", "claude-sonnet-5-6-20261215", "claude-opus-4-6[1m]",
                      "claude-opus-4-5[1m]", "claude-opus-4-5-1m"):
            self.assertEqual(self.shipped_window(model), one, model)
        for model in ("claude-opus-4-5", "claude-opus-4-1", "claude-opus-4", "claude-sonnet-4-5", "claude-sonnet-4", "claude-haiku-4-5",
                      "claude-opus-4-5-20251101", "claude-haiku-4-5-20251001", "claude-opus-4-1-20250805", "claude-opus-4-20250514",
                      "claude-sonnet-4-20250514", "claude-sonnet-4-5-20250929", "claude-opus-4-0", "claude-sonnet-4-0"):
            self.assertEqual(self.shipped_window(model), two, model)
        # a generation the data does not name, a family of no entry, and an id of another runtime: only the assumed window
        for model in ("claude-opus-9", "claude-opus-6", "claude-sonnet-6", "claude-haiku-6", "claude-fable-6", "claude-opus-4-9", "claude-opus-5-60", "claude-sonnet-5-60",
                      "claude-opus-5-60-20261215", "claude-sonnet-5-6x", "claude-opus-5-6-x",
                      "claude-opus-50", "claude-opus-4-10", "claude-opus-4-100", "claude-haiku-5", "claude-haiku-4", "claude-sonnet-4-9", "claude-mythos-6",
                      "claude-opus", "claude-plain-9", "gpt-5", "model-a", "", "claude-opus-4-9[1m]x",
                      "claude-opus-4-00", "claude-sonnet-4-01", "claude-opus-4-0-1"):
            self.assertEqual(self.shipped_window(model), (200000, "assumed"), model)

    def test_no_entry_of_the_shipped_table_takes_an_id_of_another_generation(self):
        tr = P.transcripts("claude-code", self.repo, root=os.path.join(ROOT, "lib", "providers"), home=self.home, conf=self.conf)
        patterns = [pat for pat, _ in tr["windows"]]
        self.assertEqual(patterns[:2], ["*[1m]", "*-1m"])                                              # the suffixes come first and win
        self.assertLessEqual(len(patterns), P.WINDOWS_MAX)
        self.assertEqual(len(patterns), len(set(patterns)))
        # past the two suffix entries the entries do not overlap: an id is taken by one of them, so their order does not matter
        for model in ("claude-opus-4", "claude-opus-4-1", "claude-opus-4-5", "claude-opus-4-6", "claude-opus-4-6-20260101", "claude-opus-4-20250514",
                      "claude-opus-4-1-20250805", "claude-opus-4-5-20251101", "claude-sonnet-4", "claude-sonnet-4-5", "claude-sonnet-4-6", "claude-sonnet-4-20250514",
                      "claude-opus-5", "claude-opus-5-5", "claude-opus-5-6", "claude-sonnet-5-6", "claude-opus-5-6-20261215", "claude-sonnet-5-6-20261215", "claude-fable-5", "claude-fable-5-1", "claude-fable-5-2", "claude-mythos-5-2", "claude-haiku-4-5", "claude-haiku-5-5",
                      "claude-opus-4-0", "claude-sonnet-4-0"):
            self.assertEqual(sum(1 for pat in patterns[2:] if P._glob(pat, model)), 1, model)
        self.assertEqual(self.shipped_window("claude-opus-4"), (200000, "model"))                      # claude-opus-4 is no prefix of claude-opus-4-6, nor the reverse
        self.assertEqual(self.shipped_window("claude-opus-4-6"), (1000000, "model"))
        self.assertEqual(self.shipped_window("claude-sonnet-4"), (200000, "model"))
        self.assertEqual(self.shipped_window("claude-sonnet-4-6"), (1000000, "model"))

    def test_the_lead_usage_of_a_claude_model_uses_the_window_of_its_family(self):
        self.assume()
        for model, window in (("claude-opus-4-5", 200000), ("claude-opus-4-6", 1000000), ("claude-fable-5-2", 1000000), ("claude-sonnet-4-5-20250929", 200000)):
            self.transcript("s1", [turn(1, 99999, 0, model=model)])
            d = json.loads(self.run_cli("lead", "usage", "--json")[1])
            self.assertEqual((d["window"], d["window_source"], d["percent"]), (window, "model", 100000 * 100 / window), model)
        self.transcript("s1", [turn(1, 99999, 0, model="claude-opus-9")])
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["window"], d["window_source"], d["percent"]), (200000, "assumed", None))

    def test_an_unknown_model_gets_the_runtimes_window_marked_assumed_and_no_percentage(self):
        self.assume()
        self.transcript("s1", [turn(1, 99999, 0, model="model-a")])
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["window"], d["window_source"], d["percent"], d["tokens"], d["window_exceeded"]), (200000, "assumed", None, 100000, False))
        for k in ("known", "tokens", "window", "percent", "model", "session", "transcript", "bytes", "why"):      # the keys that were there stay
            self.assertIn(k, d)

    def test_an_assumed_window_shows_the_tokens_and_no_percentage(self):
        self.assume()
        self.transcript("s1", [turn(1, 192117, 0, model="model-a")])
        rc, out, _ = self.run_cli("lead", "usage")
        self.assertEqual(rc, 0)
        self.assertIn("context: 192,118 tokens in use; " + UNKNOWN + "\n", out)
        self.assertNotIn("%", out)
        self.assertNotIn("200,000", out)
        self.assertNotIn("compact", out)
        self.transcript("s1", [turn(1, 192117, 0, model="model-b[1m]")])
        out = self.run_cli("lead", "usage")[1]
        self.assertIn("context: 192,118 of 1,000,000 tokens in use (19.2%)\n", out)
        self.assertNotIn("unknown", out)
        self.transcript("s1", [turn(1, 192117, 0, model="model-a")])
        self.answers["lead"] = {"context_window": 200000}                                                # the answer, even when it equals the guess
        self.write_answers()
        out = self.run_cli("lead", "usage")[1]
        self.assertIn("context: 192,118 of 200,000 tokens in use (96.1%)\n", out)
        self.assertNotIn("unknown", out)

    def test_tokens_beyond_an_assumed_window_say_the_window_is_larger_and_show_no_percentage(self):
        self.assume()
        self.transcript("s1", [turn(1, 249999, 0, model="model-a")])
        rc, out, _ = self.run_cli("lead", "usage")
        self.assertEqual(rc, 0)
        self.assertIn("context: 250,000 tokens in use; window unknown (tokens exceed the assumed 200,000); set lead.context_window\n", out)
        self.assertNotIn("%", out)
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["window"], d["window_source"], d["percent"], d["window_exceeded"]), (200000, "assumed", None, True))
        self.transcript("s1", [turn(1, 199999, 0, model="model-a")])                                   # exactly the window: not beyond it
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertIs(d["window_exceeded"], False)
        self.assertIn("context: 200,000 tokens in use; " + UNKNOWN + "\n", self.run_cli("lead", "usage")[1])
        self.transcript("s1", [turn(1, 249999, 0, model="model-b[1m]")])                               # a window from the model, not exceeded: a known one
        self.assertIs(json.loads(self.run_cli("lead", "usage", "--json")[1])["window_exceeded"], False)
        self.transcript("s1", [turn(1, 249999, 0, model="model-a")])
        self.answers["lead"] = {"context_window": 200000}                                              # the answer: the owner's number, not flagged
        self.write_answers()
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertIs(d["window_exceeded"], False)
        self.assertIn("(125%)", self.run_cli("lead", "usage")[1])

    def test_tokens_beyond_a_window_from_the_model_make_it_an_assumed_one(self):
        self.assume()
        self.transcript("s1", [turn(1, 999999, 0, model="model-b[1m]")])                               # exactly the window: still the model's
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["window"], d["window_source"], d["percent"], d["window_exceeded"]), (1000000, "model", 100.0, False))
        self.transcript("s1", [turn(1, 1100000, 0, model="model-b[1m]")])                              # beyond it: the table is wrong for this id
        rc, out, _ = self.run_cli("lead", "usage")
        self.assertEqual(rc, 0)
        self.assertIn("context: 1,100,001 tokens in use; window unknown (tokens exceed the assumed 1,000,000); set lead.context_window\n", out)
        self.assertNotIn("%", out)
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["window"], d["window_source"], d["percent"], d["window_exceeded"]), (1000000, "assumed", None, True))
        rc, out, _ = self.run_cli("lead", "compact-check", "--advise")
        self.assertIn("no advice on compacting: 1.1M tokens in use, window unknown (tokens exceed the assumed 1,000,000); set lead.context_window", out)
        self.assertNotIn("compact advised", out)
        self.assertNotIn("strongly", out)
        self.answers["lead"] = {"context_window": 2000000}                                             # the answer is never doubted
        self.write_answers()
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["window"], d["window_source"], d["percent"], d["window_exceeded"]), (2000000, "answer", 55.0, False))

    def test_the_answer_wins_over_the_model(self):
        self.transcript("s1", [turn(1, 99999, 0, model="model-b[1m]")])
        self.answers["lead"] = {"context_window": 400000}
        self.write_answers()
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["window"], d["window_source"], d["percent"]), (400000, "answer", 25.0))

    def test_everything_that_cannot_be_read_is_unknown_with_exit_0(self):
        rc, out, _ = self.run_cli("lead", "usage")                                                    # an empty transcripts directory
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"^context: unknown \(no transcript under ")
        self.transcript("s1", ['{"type":"user"}'])
        self.assertIn("unknown (no turn with a token count", self.run_cli("lead", "usage")[1])
        os.chmod(os.path.join(self.tdir, "s1.jsonl"), 0)
        if os.geteuid() != 0:
            rc, out, _ = self.run_cli("lead", "usage")
            self.assertEqual(rc, 0)
            self.assertIn("unknown (cannot read the transcript", out)
        rc, out, _ = self.run_cli("lead", "usage", "--project", "nosuch")
        self.assertEqual(rc, 0)
        self.assertIn("unknown (no stored answers for project nosuch)", out)
        self.answers["models"] = {}
        self.write_answers()
        rc, out, _ = self.run_cli("lead", "usage")
        self.assertEqual(rc, 0)
        self.assertIn("context: unknown (", out)
        d = json.loads(self.run_cli("lead", "usage", "--json")[1])
        self.assertEqual((d["known"], d["tokens"], d["percent"]), (False, None, None))

    def test_a_runtime_with_no_transcripts_is_unknown(self):
        self.answers["models"] = {"provider": {"local": "claude-platform", "cloud": "claude-platform"}}
        self.write_answers()
        rc, out, _ = self.run_cli("lead", "usage")
        self.assertEqual(rc, 0)
        self.assertIn("context: unknown (", out)

    def test_usage_refuses_unknown_options(self):
        self.assertEqual(self.run_cli("lead", "usage", "--advise")[0], 2)
        self.assertEqual(self.run_cli("lead", "compact-check", "--session", "x")[0], 2)
        self.assertEqual(self.run_cli("lead", "usage", "--bogus")[0], 2)

    def test_it_writes_nothing(self):
        self.transcript("s1", [turn(1, 1000, 0)])
        self.run_cli("lead", "usage")                                                                     # the first call makes the state files every verb makes
        before = sorted(os.listdir(self.state))
        self.run_cli("lead", "usage")
        self.run_cli("lead", "compact-check", "--advise")
        self.assertEqual(sorted(os.listdir(self.state)), before)


class Check(Base):
    def registry(self, *runs):
        with open(os.path.join(self.state, "local-runs.jsonl"), "a") as f:
            for r in runs:
                f.write(json.dumps(r) + "\n")

    def run_dir(self, name, *files, base="feature/lc", repo=None, slug=None, cls="write", **fields):
        d = os.path.join(self.t, name)
        os.makedirs(d)
        for fn, text in files:
            with open(os.path.join(d, fn), "w") as f:
                f.write(text)
        rec = {"run": d, "slug": slug or name, "ability": "build", "base": base, "started": "1", "repo": repo or self.repo}
        if cls is not None:
            rec["class"] = cls                                                                            # the class prepare records in the lead's registry
        self.registry(dict(rec, **fields))
        return d

    def check(self, *args, **env):
        return self.run_cli("lead", "compact-check", *args, **env)

    def open_cli(self, project="app"):
        return subprocess.run([sys.executable, '-I', LEADPY, 'open-runs', '--state', self.state, '--conf', self.conf,
                               '--project', project, '--feature', 'lc'], env=self.env(), capture_output=True, text=True, timeout=10)

    def test_strict_open_cli_distinguishes_empty_open_and_errors(self):
        result = self.open_cli()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '', ''))
        d = self.run_dir('strict-open')
        result = self.open_cli()
        self.assertEqual((result.returncode, result.stderr), (1, ''))
        self.assertTrue(result.stdout.startswith(d + '\tstrict-open\tbuild\t'))
        for project in ('', 'missing'):
            result = self.open_cli(project)
            self.assertEqual((result.returncode, result.stdout), (2, ''))
            self.assertNotIn('Traceback', result.stderr)

    def test_strict_open_cli_refuses_unknown_answers_and_repository_identity(self):
        self.run_dir('answers-open')
        path = os.path.join(self.conf, 'projects/app.json')
        for data in (None, b'{broken', b'[]', b'{}', b'{"project":"other","repo":{"path":"/example"}}',
                     b'{"project":"app","repo":{}}', b'{"project":"app","repo":{"path":[]}}',
                     b'{"project":"app","repo":{"url":17}}'):
            with self.subTest(data=data):
                if data is None:
                    os.unlink(path)
                else:
                    with open(path, 'wb') as f:
                        f.write(data)
                result = self.open_cli()
                self.assertEqual((result.returncode, result.stdout), (2, ''))
                self.assertIn('qargi:', result.stderr)
                self.assertNotIn('Traceback', result.stderr)
                self.write_answers()

    def test_strict_open_cli_keeps_url_identity(self):
        d = os.path.join(self.t, 'url-run')
        os.makedirs(d)
        url = self.answers['repo']['url']
        self.answers['repo'] = {'url': url}
        self.write_answers()
        self.registry({'run': d, 'url': url, 'base': 'feature/lc', 'slug': 'url-run', 'role': 'build', 'class': 'write'})
        self.assertEqual(self.open_cli().returncode, 1)

    def test_strict_open_missing_identity_requires_confirmed_absence(self):
        d = os.path.join(self.t, 'legacy-gone')
        row = {'run': d, 'slug': 'legacy', 'ability': 'build', 'base': 'feature/lc', 'started': '2026-01-01T00:00:00Z',
               'lead': 'old-lead', 'profile': '', 'tmpdir': os.path.join(self.t, 'old-tmp')}
        path = os.path.join(self.state, 'local-runs.jsonl')
        def write(value):
            with open(path, 'w') as f:
                f.write(json.dumps(value) + '\n')
        write(row)
        with open(path, 'rb') as f:
            before = f.read()
        result = self.open_cli()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '', ''))
        with open(path, 'rb') as f:
            self.assertEqual(f.read(), before)
        os.mkdir(d)
        self.assertEqual(self.open_cli().returncode, 2)
        os.rmdir(d)
        os.symlink(os.path.join(self.t, 'missing-target'), d)
        self.assertEqual(self.open_cli().returncode, 2)
        os.unlink(d)
        with patch.object(run_state.os, 'lstat', side_effect=PermissionError('private-error')):
            with self.assertRaises(run_state.OpenRunsError):
                run_state.registry_snapshot(self.state)
        for inactive in (dict(row, **{'class': 'write'}), dict(row, cleaned='2026-01-02T00:00:00Z'), dict(row, lead=None)):
            write(inactive)
            self.assertEqual(self.open_cli().returncode, 0)
        for invalid in (dict(row, repo=17), dict(row, url=[]), dict(row, closed=True), dict(row, answers=[]), dict(row, run=d + '/')):
            write(invalid)
            self.assertEqual(self.open_cli().returncode, 2)
        write(row)
        current = self.run_dir('current-open')
        result = self.open_cli()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stdout.startswith(current + '\t'))

    def test_strict_open_cli_refuses_every_damaged_registry_without_partial_rows(self):
        self.run_dir('registry-open')
        path = os.path.join(self.state, 'local-runs.jsonl')
        with open(path, 'rb') as f:
            valid = f.read()
        row = json.loads(valid)
        invalid = [b'{broken\n', b'[]\n', b'null\n', b'{}\n', b'\xff\n']
        for key, value in (('run', ''), ('repo', 17), ('base', []), ('slug', None), ('ability', {}), ('answers', []), ('closed', True)):
            invalid.append((json.dumps(dict(row, **{key: value})) + '\n').encode())
        for data in invalid:
            with self.subTest(data=data):
                with open(path, 'wb') as f:
                    f.write(valid + data)
                result = self.open_cli()
                self.assertEqual((result.returncode, result.stdout), (2, ''))
                self.assertIn('cannot read the open-run registry', result.stderr)
                self.assertNotIn('Traceback', result.stderr)
        os.unlink(path)
        for kind in ('dangling', 'directory', 'fifo'):
            with self.subTest(kind=kind):
                if kind == 'dangling':
                    os.symlink(os.path.join(self.t, 'missing-registry'), path)
                elif kind == 'directory':
                    os.mkdir(path)
                else:
                    os.mkfifo(path)
                result = self.open_cli()
                self.assertEqual((result.returncode, result.stdout), (2, ''))
                self.assertIn('cannot read the open-run registry', result.stderr)
                os.rmdir(path) if kind == 'directory' else os.unlink(path)

    def test_strict_open_command_enumerates_the_same_validated_snapshot(self):
        d = self.run_dir('snapshot-open')
        original, calls = run_state.registry, []
        def replaced_after_read(state, strict=False):
            calls.append(strict)
            records = original(state, strict=strict)
            with open(os.path.join(state, 'local-runs.jsonl'), 'w') as f:
                f.write('{replacement-is-malformed\n')
            return records
        out, err = io.StringIO(), io.StringIO()
        with patch.object(run_state, 'registry', replaced_after_read), patch('sys.stdout', out), patch('sys.stderr', err):
            rc = lead_usage.cmd_open_runs(argparse.Namespace(project='app', feature='lc'), self.conf, self.state)
        self.assertEqual((rc, calls, err.getvalue()), (1, [True], ''))
        self.assertTrue(out.getvalue().startswith(d + '\t'))

    def test_strict_open_registry_permission_error_is_sanitized(self):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(run_state.os, 'open', side_effect=PermissionError('fixture-permission-secret')), patch('sys.stdout', out), patch('sys.stderr', err):
            rc = lead_usage.cmd_open_runs(argparse.Namespace(project='app', feature='lc'), self.conf, self.state)
        self.assertEqual((rc, out.getvalue()), (2, ''))
        self.assertEqual(err.getvalue(), 'qargi: cannot read the open-run registry\n')

    def test_merged_git_errors_keep_the_applied_run_open(self):
        tip = self.git('rev-parse', 'HEAD')
        d = self.run_dir('git-error', ('applied', 'agent/error ' + tip))
        import merged as module
        for result in (OSError('fixture-exception-secret'), subprocess.CompletedProcess([], 1, '', 'fixture-stderr-secret'),
                       subprocess.CompletedProcess([], 0, b'', b'')):
            kwargs = {'side_effect': result} if isinstance(result, Exception) else {'return_value': result}
            with patch.object(module.subprocess, 'run', **kwargs):
                self.assertIsNone(module.git_common(self.repo))
                rows = run_state.open_runs(self.state, self.repo, '')
            self.assertEqual([r[0] for r in rows], [d])

    def test_nothing_open_is_safe_and_prints_the_restart_block(self):
        rc, out, _ = self.check()
        self.assertEqual(rc, 0)
        self.assertIn("compact is safe now", out)
        self.assertIn("After the compact, resume from stored state, not from memory:", out)
        self.assertIn("no handoff note is recorded", out)
        self.assertIn("qargi marshal status --all --brief", out)
        self.assertIn("no feature branch is open", out)
        self.assertIn("open runs: none", out)

    def test_the_restart_block_names_the_features_the_runs_and_the_note(self):
        self.git("branch", "feature/lc", "develop")
        d = self.run_dir("r1", ("verified", "x"))
        rc, out, _ = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("qargi feature status lc", out)
        self.assertIn("build r1 [verified, not applied]", out)
        self.assertIn(d, out)

    def test_a_run_prepared_and_not_verified_is_not_safe(self):
        d = self.run_dir("r1")
        rc, out, _ = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("do not compact now:", out)
        self.assertIn("a local run is prepared and not verified: " + d, out)

    def runs_missing_private_state(self):
        runs = []
        for name, cls in (("qargi.Wri123", "write"), ("qargi.Rev123", "read-only")):
            d = os.path.join(self.t, name)
            os.makedirs(os.path.join(d, "out"))
            with open(os.path.join(d, "out", "report.md"), "w") as f:
                f.write("DONE\n")
            self.assertTrue(run_state.has_report(d))
            self.registry({"run": d, "slug": name, "ability": "build", "base": "feature/lc",
                           "repo": self.repo, "class": cls, "lifecycle": 1})
            runs.append(d)
        return runs

    def test_missing_private_state_blocks_both_classes_even_with_a_report(self):
        runs = self.runs_missing_private_state()
        result = self.open_cli()
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        rows = [line.split("\t") for line in result.stdout.splitlines()]
        self.assertEqual([row[0] for row in rows], runs)
        for row in rows:
            self.assertEqual(len(row), 5)
            self.assertEqual(row[3], "inspection failed")
            self.assertIn("preserve", row[4])
            self.assertIn("inspect", row[4])

        rc, text, err = self.check()
        self.assertEqual((rc, err), (1, ""))
        rc, raw, err = self.check("--json")
        self.assertEqual((rc, err), (1, ""))
        data = json.loads(raw)
        self.assertFalse(data["safe"])
        self.assertEqual([row["run"] for row in data["open_runs"]], runs)
        self.assertEqual(len(data["reasons"]), len(runs))
        for row, reason in zip(data["open_runs"], data["reasons"]):
            self.assertEqual(set(row), {"run", "slug", "role", "base", "state"})
            self.assertEqual(row["state"], "inspection failed")
            self.assertIn(row["run"], reason)
            self.assertIn("preserve", reason.lower())
            self.assertIn("inspect the private", reason)
            self.assertIn(reason, text)
        for output in (result.stdout, text, raw):
            self.assertNotRegex(output, r"prepared, not verified|qargi local (verify|clean|close)|discard|close it|qargi review apply|qargi feature merge")

    def finish_refusal(self, runs, *flags):
        import refusal
        refs = self.git("show-ref")
        rc, out, err = self.run_cli("feature", "finish", "lc", *flags)
        self.assertEqual(rc, 1, err)
        self.assertEqual(self.git("show-ref"), refs)
        self.assertIn("qargi-refusal/1 ", err)
        record = json.loads(err.split("qargi-refusal/1 ", 1)[1].splitlines()[0])
        self.assertEqual((record["code"], record["exit"], record["verb"]), ("feature-runs-open", 1, "feature finish"))
        names = ",".join(os.path.basename(d) for d in runs)
        detail = "count=%d runs=%s" % (len(runs), refusal.digest(names))
        self.assertEqual(record["detail"], ("dry=1 " if flags else "") + detail)
        if flags:  # the fixture also lacks a passing suite, an independent refusal
            self.assertIn("dry-run: 2 would refuse; nothing was changed", out)
        self.assertIn("Nothing was changed.", err)
        return err

    def test_feature_finish_preserves_runs_when_inspection_fails(self):
        self.git("branch", "feature/lc")
        writer = self.run_dir("fresh")
        for flags in ((), ("--dry-run",)):
            err = self.finish_refusal([writer], *flags)
            self.assertIn("finish it when they are taken in or dropped", err)
            self.assertIn("close it: qargi local verify " + writer, err)
            self.assertIn("qargi local clean RUN", err)
            self.assertIn("qargi local close RUN --applied-by-am", err)

        fresh, = run_state.registry_snapshot(self.state)
        failed = self.runs_missing_private_state()
        for mixed in (True, False):
            if not mixed:
                self.registry(dict(fresh, cleaned="1"))
            runs = [writer, *failed] if mixed else failed
            for flags in ((), ("--dry-run",)):
                with self.subTest(mixed=mixed, flags=flags):
                    err = self.finish_refusal(runs, *flags)
                    for d in failed:
                        self.assertIn(f"{d} (build {os.path.basename(d)}): inspection failed\n"
                                      "    preserve the run, keep its output and inspect the private attempt and apply records", err)
                    if mixed:
                        advice = (f"    close it: qargi local verify {writer} "
                                  f"(then take its work in, or drop it with qargi local clean {writer} --discard)")
                        self.assertIn(f"{writer} (build fresh): prepared, not verified\n" + advice, err)
                        err = err.replace(advice, "", 1)
                    self.assertNotRegex(err.replace(self.t, ""), r"close it|qargi local (verify|clean|close)|discard|drop|taken? in|qargi review apply|qargi feature merge")

    def test_nested_runs_hold_both_classes_before_project_and_feature_filtering(self):
        import attempts
        self.git("branch", "feature/lc")
        writer = self.run_dir("outer", ("verified", "refs"))
        nested = self.run_dir("outer/qargi.Bad123", slug="nested", base="feature/other", lifecycle=1)
        tmp = os.path.join(self.t, "external")
        reader = self.run_dir("reader", cls="read-only", tmpdir=tmp)
        os.mkdir(os.path.join(reader, "out"))
        report = os.path.join(reader, "out", "report.md")
        with open(report, "w") as f:
            f.write("DONE\n")
        self.assertTrue(run_state.has_report(reader))
        self.run_dir("external/qargi.Hid123", slug="private-slug", repo=self.t, lifecycle=1)
        sibling = self.run_dir("outer-extra", tmpdir=os.path.join(self.t, "outer-extra", "tmp"))

        def evidence():
            paths = [os.path.join(self.state, "local-runs.jsonl"), report, os.path.join(writer, "verified")]
            result = []
            for path in paths:
                with open(path, "rb") as f:
                    result.append(f.read())
            return result

        before = evidence()
        with patch.object(attempts, "observe_apply", wraps=attempts.observe_apply) as observed:
            with patch("sys.stdout", io.StringIO()):
                self.assertEqual(lead_usage.cmd_open_runs(argparse.Namespace(project="app", feature="lc"),
                                                         self.conf, self.state), 1)
            self.assertTrue(all(call.args[1]["run"] in (writer, reader, sibling) for call in observed.call_args_list))
        result = self.open_cli()
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        rows = [line.split("\t") for line in result.stdout.splitlines()]
        self.assertEqual([r[0] for r in rows], [writer, reader, sibling])
        self.assertTrue(rows[2][4].startswith("qargi local verify " + sibling))
        rc, text, err = self.check()
        self.assertEqual((rc, err), (1, ""))
        rc, raw, err = self.check("--json")
        self.assertEqual((rc, err), (1, ""))
        data = json.loads(raw)
        self.assertFalse(data["safe"])
        self.assertEqual([(r["run"], r["state"]) for r in data["open_runs"]],
                         [(writer, "nested run hold"), (nested, "inspection failed"),
                          (reader, "nested run hold"), (sibling, "prepared, not verified")])
        self.assertIn("inspect the private", data["reasons"][1])
        self.assertIn("qargi local verify " + sibling, data["reasons"][3])
        for row, reason in zip(rows[:2], data["reasons"][::2], strict=True):
            self.assertEqual(len(row), 5)
            self.assertEqual(row[3], "nested run hold")
            self.assertIn(row[0], reason)
            self.assertIn(reason, text)
            for advice in (row[4], reason.lower()):
                self.assertIn("preserve", advice)
                self.assertIn("inspect", advice)
                self.assertNotRegex(advice, r"qargi (local|review|feature)|discard|close it|clean it")
        for output in (result.stdout, raw, text):
            self.assertNotRegex(output, r"private-slug|qargi\.Hid123|external/")
        for flags in ((), ("--dry-run",)):
            err = self.finish_refusal([writer, reader, sibling], *flags)
            for d, slug, role, state, advice in rows[:2]:
                self.assertIn(f"{d} ({role} {slug}): {state}\n    {advice}", err)
            self.assertIn("close it: " + rows[2][4], err)
            self.assertNotRegex(err.replace("close it: " + rows[2][4], ""),
                                r"close it|qargi local (verify|clean|close)|discard|drop|taken in|qargi review apply|qargi feature merge|private-slug|Bad123|Hid123")
        self.assertEqual(evidence(), before)

    def test_registered_tmp_reserves_ancestors_and_equal_paths_even_when_closed(self):
        tmp = os.path.join(self.t, "external")
        os.mkdir(tmp)
        alias = os.path.join(self.t, "alias")
        os.symlink(tmp, alias)
        outer = self.run_dir("outer", tmpdir=tmp)
        row, = run_state.registry_snapshot(self.state)
        other = dict(row, run=os.path.join(self.t, "elsewhere"), repo=self.t, closed="1")
        os.mkdir(other["run"])
        for path in (tmp, alias, os.path.join(alias, "child"), os.path.join(outer, "tmp", "child"), outer):
            for cleaned in ("", "1"):
                with self.subTest(path=path, cleaned=cleaned):
                    records = [dict(other, tmpdir=path, cleaned=cleaned), row]
                    run, = run_state.open_runs(self.state, self.repo, "", records=records)
                    self.assertEqual(run[4], "prepared, not verified" if cleaned else "nested run hold")
        for path in (tmp + "-suffix", outer + "-suffix"):
            records = [row, dict(other, tmpdir=path)]
            run, = run_state.open_runs(self.state, self.repo, "", records=records)
            self.assertIn("qargi local verify", run_state.closing(run))

    def test_shared_parent_link_does_not_hold_siblings(self):
        alias = os.path.join(self.t, "alias")
        os.symlink(self.t, alias)
        siblings = [dict(run=os.path.join(alias, name)) for name in ("one", "two")]
        self.assertEqual(run_state.nested_holds(siblings), set())
        with patch.object(os, "lstat", side_effect=PermissionError("private")):
            with self.assertRaises(run_state.OpenRunsError):
                run_state.nested_holds(siblings)

    def test_invalid_path_evidence_stops_advice_without_disclosing_it(self):
        self.run_dir("outer")
        self.run_dir("foreign", repo=self.t, tmpdir=["private-path"])
        path = os.path.join(self.state, "local-runs.jsonl")
        for damaged in (False, True):
            if damaged:
                with open(path, "a") as f:
                    f.write("{private-error\n")
            result = self.open_cli()
            self.assertEqual((result.returncode, result.stdout), (2, ""))
            rc, raw, err = self.check("--json")
            self.assertEqual((rc, err), (1, ""))
            data = json.loads(raw)
            self.assertFalse(data["safe"])
            self.assertIn("open runs: unknown", raw)
            self.assertNotRegex(result.stderr + raw, r"private-(path|error)|Traceback|qargi local (verify|clean|close)")

    def test_cleaned_alias_cannot_replace_an_uninspectable_run(self):
        self.git("branch", "feature/lc")
        run = self.run_dir("qargi.Bad123", lifecycle=1)
        row, = run_state.registry_snapshot(self.state)
        alias = os.path.join(self.t, "alias")
        os.symlink(run, alias)
        self.registry(dict(row, run=alias, cleaned="1"))
        self.assertIn("inspection failed", self.finish_refusal([run], "--dry-run"))
        rc, raw, err = self.check("--json")
        self.assertEqual((rc, err), (1, ""))
        self.assertEqual(json.loads(raw)["open_runs"][0]["state"], "inspection failed")
        self.registry(dict(row, cleaned="1"))
        self.assertEqual(self.open_cli().returncode, 0)

    def test_distinct_registered_names_for_one_directory_hold_each_other(self):
        run = self.run_dir("outer")
        row, = run_state.registry_snapshot(self.state)
        alias = os.path.join(self.t, "alias")
        os.symlink(run, alias)
        self.registry(dict(row, run=alias, repo=self.t, closed="1"))
        result = self.open_cli()
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        self.assertIn("\tnested run hold\t", result.stdout)
        rc, raw, err = self.check("--json")
        self.assertEqual((rc, err), (1, ""))
        self.assertEqual(json.loads(raw)["open_runs"][0]["state"], "nested run hold")

    def test_ambiguous_json_refuses_both_readers_without_partial_advice(self):
        self.run_dir("outer")
        row, = run_state.registry_snapshot(self.state)
        path = os.path.join(self.state, "local-runs.jsonl")
        for fields in ('"run":"/private-name"', '"cleaned":"1","cleaned":""',
                       '"tmpdir":42,"tmpdir":"/other"', '"answers":{"a":1,"a":2}',
                       '"tmpdir":NaN', r'"tmpdir":"\ud800"', r'"url":"\ud800"'):
            with self.subTest(fields=fields):
                with open(path, "w") as f:
                    f.write(json.dumps(row) + "\n{" + fields + "," + json.dumps(row)[1:] + "\n")
                result = self.open_cli()
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                rc, raw, err = self.check("--json")
                self.assertEqual((rc, err), (1, ""))
                self.assertFalse(json.loads(raw)["safe"])
                self.assertIn("open runs: unknown", raw)
                self.assertNotRegex(result.stderr + raw, r"private-name|Traceback|qargi local (verify|clean)")

    def test_nested_invalid_apply_keeps_its_own_inspection_failure(self):
        os.chmod(self.state, 0o700)
        shared = os.path.join(self.t, "shared")
        outer = self.run_dir("outer", tmpdir=shared)
        child = self.run_dir("outer/qargi.Bad123", slug="child", tmpdir=shared)
        os.mkdir(os.path.join(self.state, "apply"), 0o700)
        path = os.path.join(self.state, "apply", "qargi.Bad123.json")
        with open(path, "w") as f:
            json.dump(dict(run=child, status="private-error"), f)
        os.chmod(path, 0o600)
        result = self.open_cli()
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        rows = [line.split("\t") for line in result.stdout.splitlines()]
        self.assertEqual([(r[0], r[3]) for r in rows], [(outer, "nested run hold"), (child, "inspection failed")])
        self.assertNotRegex(result.stdout, r"private-error|qargi local|discard")
        with open(path) as f:
            self.assertEqual(json.load(f), dict(run=child, status="private-error"))

    def test_observation_errors_do_not_leak_or_fall_back_to_report_advice(self):
        import attempts
        self.run_dir("writer")
        self.run_dir("reader", cls="read-only")
        for error in (attempts.Refuse, OSError, ValueError):
            with (
                self.subTest(error=error),
                patch.object(attempts, "observe_apply", side_effect=error("private-error")),
                patch.object(run_state, "has_report", side_effect=AssertionError("unexpected report lookup")),
                patch("sys.stdout", io.StringIO()) as out, patch("sys.stderr", io.StringIO()) as err,
            ):
                args = argparse.Namespace(project="app", feature="lc", json=False, advise=False)
                self.assertEqual(lead_usage.cmd_open_runs(args, self.conf, self.state), 1)
                self.assertEqual(lead_usage.cmd_check(args, self.conf, self.state), 1)
                args.json = True
                self.assertEqual(lead_usage.cmd_check(args, self.conf, self.state), 1)
                self.assertIn("inspection failed", out.getvalue())
                self.assertNotIn("private-error", out.getvalue())
                self.assertEqual(err.getvalue(), "")

    def test_unverified_is_distinct_from_failed_verification_inspection(self):
        import attempts
        row = {"run": os.path.join(self.t, "qargi.Wri123"), "repo": self.repo, "class": "write", "lifecycle": 1}
        with patch.object(attempts, "observe_apply", return_value=(object(), None)), \
                patch.object(attempts, "current_verified", side_effect=[False, OSError("private-error")]):
            fresh, = run_state.open_runs(self.state, self.repo, "", records=[row])
            held, = run_state.open_runs(self.state, self.repo, "", records=[row])
        self.assertEqual(fresh[4], "prepared, not verified")
        self.assertIn("qargi local verify", run_state.closing(fresh))
        self.assertEqual(held[4], "inspection failed")
        self.assertIn("preserve", run_state.closing(held))

    def test_a_run_verified_and_not_applied_is_not_safe(self):
        d = self.run_dir("r1", ("verified", "refs"))
        rc, out, _ = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("a local run is verified and not applied: " + d, out)

    def test_an_applied_run_matters_until_its_work_is_merged(self):
        self.git("checkout", "-q", "-b", "agent/x")
        self.git("commit", "-q", "--allow-empty", "-m", "work")
        tip = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "master")
        d = self.run_dir("r1", ("verified", "refs"), ("applied", "agent/x %s\n" % tip))
        rc, out, _ = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("a local run is applied and not merged: " + d, out)
        self.git("branch", "feature/lc", tip)                                                          # the work is on a feature branch now
        rc, out, _ = self.check()
        self.assertEqual(rc, 0, out)
        with open(os.path.join(d, "applied"), "w") as f:                                                 # a word that is not a commit is not merged
            f.write("agent/x not-a-sha\n")
        self.assertEqual(self.check()[0], 1)

    def journal_rewrite(self, old, new, repo=None, verb="ref:rewrite"):
        common = os.path.join(repo or self.repo, ".git")
        with open(os.path.join(self.state, "ref-journal.jsonl"), "a") as f:
            f.write(json.dumps({"at": "x", "epoch": 1, "verb": verb, "project": "app", "repo": common, "ref": "refs/heads/agent/x", "old": old, "new": new, "by": "t"}) + "\n")

    def test_a_rewritten_and_merged_run_is_settled_here_as_in_local_list_and_clean(self):
        """merged is one test (lib/merged.py) for local list, local clean and compact-check: a tip the lead rewrote (qargi ref record --rewrite,
        journaled as ref:rewrite) counts by the commit it was rewritten to, and the run directory may sit in any (old) scratch directory."""
        self.git("checkout", "-q", "-b", "agent/x")
        self.git("commit", "-q", "--allow-empty", "-m", "work")
        old = self.git("rev-parse", "HEAD")
        self.git("commit", "-q", "--allow-empty", "--amend", "-m", "work, reworded")
        new = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "master")
        self.git("branch", "-D", "agent/x")                                                              # only the rewritten commit is left, on the feature branch
        self.git("branch", "feature/lc", new)
        old_scratch = os.path.join(self.t, "scratch-from-last-month")
        os.makedirs(old_scratch)
        d = os.path.join(old_scratch, "qargi.old001")
        os.makedirs(d)
        for fn, text in (("applied", "agent/x %s\n" % old), ("refs.before", ""), ("ability", "build\n")):                # what local list needs of a run directory
            with open(os.path.join(d, fn), "w") as f:
                f.write(text)
        self.registry({"run": d, "slug": "old", "ability": "build", "class": "write", "base": "feature/lc", "started": "1", "repo": self.repo})
        rc, out, _ = self.check()
        self.assertEqual(rc, 1)                                                                          # not journaled: the old commit is nowhere, so the run is not merged
        self.assertIn("a local run is applied and not merged: " + d, out)
        self.journal_rewrite(old, new)
        rc, out, _ = self.check()
        self.assertEqual(rc, 0, out)                                                                     # journaled: merged, wherever its directory is
        self.assertIn("open runs: none", out)
        rc, out, _ = self.run_cli("feature", "finish", "lc")
        self.assertNotIn("open run", out)
        rc, out, _ = self.run_cli("local", "list")
        self.assertRegex(out, r"build +old +\S+ +yes +yes +[a-z]+ +" + re.escape(d))                                    # the same verdict in local list
        os.remove(os.path.join(self.state, "ref-journal.jsonl"))
        self.journal_rewrite(old, new, repo=os.path.join(self.t, "elsewhere"))                           # a rewrite of another repository is not this run's
        self.assertEqual(self.check()[0], 1)

    def test_a_rewrite_chain_is_followed_and_only_a_rewrite_counts(self):
        self.git("checkout", "-q", "-b", "agent/x")
        self.git("commit", "-q", "--allow-empty", "-m", "work")
        a = self.git("rev-parse", "HEAD")
        self.git("commit", "-q", "--allow-empty", "--amend", "-m", "two")
        b = self.git("rev-parse", "HEAD")
        self.git("commit", "-q", "--allow-empty", "--amend", "-m", "three")
        c = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "master")
        self.git("branch", "-D", "agent/x")
        self.git("branch", "feature/lc", c)
        d = self.run_dir("r1", ("applied", "agent/x %s\n" % a))
        self.journal_rewrite(a, b)
        self.assertEqual(self.check()[0], 1)                                                             # a -> b: b is on no branch yet
        self.journal_rewrite(b, c)
        self.assertEqual(self.check()[0], 0)                                                             # a -> b -> c: c is on feature/lc
        os.remove(os.path.join(self.state, "ref-journal.jsonl"))
        self.journal_rewrite(a, c, verb="ref:note")                                                      # another verb is no rewrite
        self.assertEqual(self.check()[0], 1)
        self.assertTrue(os.path.isdir(d))

    def test_closing_requires_the_private_branch_at_this_runs_tip(self):
        os.chmod(self.state, 0o700)
        d = self.run_dir("qargi.Old123", ("applied", "agent/x forged"), slug="x")
        self.git("checkout", "-q", "-b", "agent/custom")
        self.git("commit", "-q", "--allow-empty", "-m", "applied")
        tip = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "master")
        self.git("branch", "agent/x")
        os.mkdir(os.path.join(self.state, "apply"), 0o700)
        path = os.path.join(self.state, "apply", "qargi.Old123.json")

        def record(status, branch):
            with open(path, "w") as f:
                json.dump(dict(run=d, status=status, branch=branch, tip=tip), f)
            os.chmod(path, 0o600)

        def advice():
            result = self.open_cli()
            self.assertEqual((result.returncode, result.stderr), (1, ""))
            fields = result.stdout.rstrip("\n").split("\t")
            self.assertEqual(fields[:4], [d, "x", "build", "applied, not merged"])
            self.assertEqual(len(fields), 5)
            return fields[4]

        self.assertNotIn("feature merge", advice())  # marker alone
        for status in ("started", "built"):
            record(status, "agent/custom")
            result = advice()
            self.assertIn("unfinished", result)
            self.assertNotIn("feature merge", result)
        record("done", "agent/custom")
        self.assertEqual(advice(), "qargi feature merge lc agent/custom, then qargi local clean " + d)
        with patch.dict(os.environ, QARGI_STATE=self.state):
            run, = run_state.open_runs(self.state, self.repo, "")
            with patch.object(run_state, "git", return_value=None):
                result = run_state.closing(run)
            self.assertIn(tip, result)
            self.assertNotIn("feature merge", result)
        os.remove(os.path.join(d, "applied"))
        os.rmdir(d)
        self.git("branch", "-f", "agent/custom", "master")
        for branch in ("agent/custom", "agent/missing", "agent/x"):
            record("done", branch)
            result = advice()
            self.assertIn(tip, result)
            self.assertNotIn("feature merge", result)
            self.assertNotIn("local clean", result)
        with patch.dict(os.environ, QARGI_STATE=self.state):
            check = lead_usage.check(argparse.Namespace(project="app"), self.conf, self.state)
            self.assertIn(tip, check["reasons"][0])
            self.assertNotIn("feature merge", check["reasons"][0])

    def test_every_open_run_names_the_command_that_closes_it(self):
        """open-runs (what feature finish lists) carries the exact closing command: a read-only run with its report closes with a plain clean, a run of
        work by the next step it waits for."""
        ro = self.run_dir("ro", ("class", "read-only\n"), slug="advice", cls="read-only")
        os.makedirs(os.path.join(ro, "out"))
        with open(os.path.join(ro, "out", "report.md"), "w") as f:
            f.write("# report\n")
        ro2 = self.run_dir("ro2", ("class", "read-only\n"), slug="waiting", cls="read-only")
        wr = self.run_dir("wr", ("class", "write\n"), ("verified", "refs"), slug="work")
        pr = self.run_dir("pr", slug="fresh")
        rc, out, _ = self.run_cli("lead", "compact-check")
        self.assertEqual(rc, 1)
        self.assertIn("a read-only local run is open: %s (build advice on feature/lc, prepared, not verified); read its report, then close it: qargi local clean %s\n" % (ro, ro), out)
        self.assertIn("close it: qargi local clean %s (once the member has written OUT/report.md" % ro2, out)
        self.assertIn("a local run is verified and not applied: " + wr, out)
        rows = {}
        for ln in subprocess.run([sys.executable, "-I", LEADPY, "open-runs", "--state", self.state, "--conf", self.conf, "--project", "app", "--feature", "lc"],
                                 capture_output=True, text=True).stdout.splitlines():
            f = ln.split("\t")
            self.assertEqual(len(f), 5, ln)
            rows[f[1]] = f
        self.assertEqual(rows["advice"][4], "qargi local clean " + ro)
        self.assertTrue(rows["waiting"][4].startswith("qargi local clean %s (once the member" % ro2))
        self.assertTrue(rows["work"][4].startswith("qargi local close %s --applied-by-am" % wr))
        self.assertIn("qargi review apply %s, qargi feature merge lc agent/work, qargi local clean %s" % (wr, wr), rows["work"][4])
        self.assertTrue(rows["fresh"][4].startswith("qargi local verify %s" % pr))

    def test_the_class_is_the_registrys_and_a_report_is_a_regular_file_named_report_md(self):
        """Only the registry class is trusted. A report must be a regular file directly in OUT."""
        fg = self.run_dir("fg", ("class", "read-only\n"), cls="write", slug="forged")
        old = self.run_dir("old", ("class", "read-only\n"), slug="oldrec", cls=None)
        none = self.run_dir("none", slug="nothing", cls=None)
        sym = self.run_dir("sym", cls="read-only", slug="symrep")
        pre = self.run_dir("pre", cls="read-only", slug="prerep")
        for d, make in ((sym, lambda o: os.symlink("/etc/hostname", os.path.join(o, "report.md"))),
                        (pre, lambda o: open(os.path.join(o, "review-report.md"), "w").close())):
            os.makedirs(os.path.join(d, "out"))
            make(os.path.join(d, "out"))
        rc, out, _ = self.run_cli("lead", "compact-check")
        self.assertEqual(rc, 1)
        self.assertNotIn("a read-only local run is open: " + fg, out)          # the registry says write; the member's file does not matter
        self.assertIn("a local run has an unknown class: " + none, out)
        self.assertIn("a local run has an unknown class: " + old, out)
        self.assertIn("close it: qargi local clean %s (once the member has written OUT/report.md" % sym, out)   # a link is no report
        self.assertIn("close it: qargi local clean %s (once the member has written OUT/report.md" % pre, out)
        with open(os.path.join(pre, "out", "review-report.md"), "w") as f:
            f.write("# report\n")
        rc, out, _ = self.run_cli("lead", "compact-check")
        self.assertEqual(rc, 1)
        self.assertIn("close it: qargi local clean %s\n" % pre, out)

    def test_exact_registry_classes_agree_with_permission_consumers(self):
        with open(os.path.join(ROOT, "tests", "fixtures", "run-classes.json")) as f:
            cases = json.load(f)
        for i, case in enumerate(cases):
            d = self.run_dir("class%02d" % i, ("class", "read-only\n"), cls=case.get("value"))
            rows = [r for r in run_state.open_runs(self.state, self.repo, "") if r[0] == d]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].cls, case["value"] if case.get("valid") else None, case["name"])

    def test_runs_of_another_repository_and_cleaned_runs_are_not_counted(self):
        self.run_dir("other", repo=os.path.join(self.t, "elsewhere"))
        gone = self.run_dir("gone")
        subprocess.run(["rm", "-rf", gone])
        self.assertEqual(self.check()[0], 0)
        self.registry({"run": os.path.join(self.t, "nourl"), "url": "https://example.net/acme/app"})
        os.makedirs(os.path.join(self.t, "nourl"))
        rc, out, _ = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("nourl", out)

    def test_a_merge_waiting_for_its_resolution_is_not_safe(self):
        os.makedirs(os.path.join(self.state, "conflicts", "app-feature-lc-merge-agent_x"))
        os.makedirs(os.path.join(self.state, "conflicts", "other-feature-z"))
        rc, out, _ = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("a merge waits to be resolved or applied (app-feature-lc-merge-agent_x", out)
        self.assertNotIn("other-feature-z", out)
        subprocess.run(["rm", "-rf", os.path.join(self.state, "conflicts", "app-feature-lc-merge-agent_x")])
        with open(os.path.join(self.state, "conflicts", "app-feature-lc-merge-agent_x.done"), "w") as f:      # resolved, not yet applied
            f.write("a b c\n")
        self.assertEqual(self.check()[0], 1)

    def test_a_merge_of_another_project_whose_name_starts_with_this_one_does_not_wait_here(self):
        """An entry is PROJECT-KIND-...: the project app owns app-feature-*, app-detached-*, app-release-* and app-hotfix-*, not app-web-feature-x (the merges of a project
        called app-web), whether it is a parked worktree or the .done mark of a resolved merge."""
        for n in ("app-web-feature-x", "app-web-release-0.2.0-into-develop", "app-webfeature-y"):
            os.makedirs(os.path.join(self.state, "conflicts", n))
            with open(os.path.join(self.state, "conflicts", n + ".done"), "w") as f:
                f.write("a b c\n")
        rc, out, _ = self.check()
        self.assertEqual((rc, "a merge waits" in out), (0, False), out)
        self.assertEqual(lead_usage.conflicts(self.state, "app"), [])
        own = ("app-feature-lc-merge-agent_x", "app-detached-develop-merge-agent_x", "app-release-0.2.0-into-master", "app-hotfix-0.1.1-into-develop")
        for n in own:
            os.makedirs(os.path.join(self.state, "conflicts", n))
        self.assertEqual(lead_usage.conflicts(self.state, "app"), sorted(own))
        self.assertEqual(lead_usage.conflicts(self.state, "app-web"), ["app-web-feature-x", "app-web-feature-x.done", "app-web-release-0.2.0-into-develop", "app-web-release-0.2.0-into-develop.done"])

    def test_bookkeeping_is_not_a_merge_that_waits(self):
        """The .master file of a release finish (kept beside a parked worktree, and left by a finish that stopped after writing it) and the records of finish-intent/ are
        bookkeeping, not a merge to resolve: they do not make a compact unsafe. A parked worktree (a directory) and the .done mark of a resolved merge still do."""
        os.makedirs(os.path.join(self.state, "conflicts"))
        os.makedirs(os.path.join(self.state, "finish-intent"))
        with open(os.path.join(self.state, "conflicts", "app-release-0.2.0-into-develop.master"), "w") as f:
            f.write("a b c\n")
        with open(os.path.join(self.state, "finish-intent", "app-release-0.2.0.json"), "w") as f:
            f.write("{}\n")
        os.makedirs(os.path.join(self.state, "finish-intent", "app-release-0.2.0.json.run"))
        rc, out, _ = self.check()
        self.assertEqual((rc, "a merge waits" in out), (0, False), out)
        os.makedirs(os.path.join(self.state, "conflicts", "app-release-0.2.0-into-develop"))                  # the parked worktree of the same merge
        rc, out, _ = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("a merge waits to be resolved or applied (app-release-0.2.0-into-develop under", out)
        self.assertNotIn(".master", out)

    def test_a_whole_suite_run_in_progress_is_not_safe_and_a_dead_pid_is_ignored(self):
        os.makedirs(os.path.join(self.state, "busy"))
        pidf = os.path.join(self.state, "busy", "app.verify.lc.pid")
        proc = subprocess.Popen(["sleep", "30"])
        try:
            with open(pidf, "w") as f:
                f.write("%d\n" % proc.pid)
            rc, out, _ = self.check()
            self.assertEqual(rc, 1)
            self.assertIn("the whole suite is running (verify.lc, pid %d)" % proc.pid, out)
        finally:
            proc.kill()
            proc.wait()
        self.assertEqual(self.check()[0], 0)                                                           # the process is gone: the file is stale
        with open(pidf, "w") as f:
            f.write("not a pid\n")
        self.assertEqual(self.check()[0], 0)

    def test_a_handoff_note_older_than_the_last_merge_is_not_safe(self):
        os.makedirs(os.path.join(self.state, "handoff"))
        note = os.path.join(self.t, "note.md")
        with open(os.path.join(self.state, "handoff", "app.json"), "w") as f:
            json.dump({"epoch": 1000, "at": "x", "file": note, "by": "me", "features": []}, f)
        self.assertEqual(self.check()[0], 0)                                                           # no merge yet
        with open(os.path.join(self.state, "ref-journal.jsonl"), "w") as f:
            for e, verb, proj in ((900, "feature:merge", "app"), (2000, "feature:merge", "other"), (3000, "review:apply", "app"), (4000, "feature:start", "app")):
                f.write(json.dumps({"epoch": e, "verb": verb, "project": proj}) + "\n")
        self.assertEqual(self.check()[0], 0)                                                           # merges before the note, other projects, other verbs
        with open(os.path.join(self.state, "ref-journal.jsonl"), "a") as f:
            f.write(json.dumps({"epoch": 2500, "verb": "feature:merge", "project": "app"}) + "\n")
        rc, out, _ = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("the handoff note (written 1970-01-01 00:16:40Z) is older than the last merge (1970-01-01 00:41:40Z)", out)
        self.assertIn("read the handoff note: " + note, out)                                          # the restart block names the note
        with open(os.path.join(self.state, "handoff", "app.json"), "w") as f:                          # written again after the merge
            json.dump({"epoch": 2600, "file": note}, f)
        self.assertEqual(self.check()[0], 0)

    def test_a_release_in_progress_is_not_safe(self):
        self.git("branch", "release/0.2.0", "develop")
        rc, out, _ = self.check()
        self.assertEqual(rc, 1)
        self.assertIn("a release is in progress (release/0.2.0)", out)
        self.git("branch", "-D", "release/0.2.0")
        self.git("branch", "hotfix/0.1.1", "master")
        self.assertIn("hotfix/0.1.1", self.check()[1])

    def test_every_reason_is_listed(self):
        self.run_dir("r1")
        self.git("branch", "release/0.2.0", "develop")
        os.makedirs(os.path.join(self.state, "conflicts", "app-feature-x"))
        rc, out, _ = self.check()
        self.assertEqual(rc, 1)
        self.assertEqual(out.count("\n  - "), 3, out)

    def test_advise_combines_the_context_with_the_verdict(self):
        for tokens, word in ((50000, "no compact needed (25%, 50k tokens of the context)"), (100000, "compact advised (50%, 100k tokens of the context)"),
                             (140000, "compact strongly advised (70%, 140k tokens of the context)")):
            self.pct(tokens)
            rc, out, _ = self.check("--advise")
            self.assertEqual(rc, 0)
            self.assertIn(word, out)
            self.assertIn("tokens in use", out)
        self.run_dir("r1")                                                                                 # not safe: the advice says so, the exit status is the check's
        rc, out, _ = self.check("--advise")
        self.assertEqual(rc, 1)
        self.assertIn("compact strongly advised (70%, 140k tokens of the context), but not safe yet", out)
        os.remove(os.path.join(self.tdir, "s1.jsonl"))
        rc, out, _ = self.check("--advise")
        self.assertIn("context unknown", out)
        self.assertNotIn("compact advised", out)

    def test_advise_on_an_assumed_window_gives_the_tokens_and_never_says_to_compact(self):
        self.assume()
        for tokens in (50000, 100000, 140000, 250000):
            self.pct(tokens)
            rc, out, _ = self.check("--advise")
            self.assertEqual(rc, 0, out)
            self.assertIn("context: %s tokens in use; " % format(tokens, ","), out)
            self.assertNotIn("%", out)
            self.assertIn("no advice on compacting: %s tokens in use, " % lead_usage.short(tokens), out)
            self.assertIn("window unknown", out)
            self.assertIn("set lead.context_window", out)
            for word in ("compact advised", "compact strongly advised", "no compact needed", "compact now", "safe yet"):
                self.assertNotIn(word, out)
        self.run_dir("r1")                                                                                 # not safe: still no word of compacting in the advice
        self.pct(140000)
        rc, out, _ = self.check("--advise")
        self.assertEqual(rc, 1)
        self.assertNotIn("not safe yet", out)
        d = json.loads(self.check("--advise", "--json")[1])
        self.assertEqual((d["usage"]["window_source"], d["usage"]["percent"], d["usage"]["tokens"]), ("assumed", None, 140000))
        self.assertEqual(d["advice"], "no advice on compacting: 140k tokens in use, " + UNKNOWN)
        self.assertIs(d["safe"], False)
        self.transcript("s1", [turn(1, 139999, 0, model="model-b[1m]")])                                   # a recognised model: a verdict, 14% of 1,000,000
        rc, out, _ = self.check("--advise")
        self.assertIn("no compact needed (14%, 140k tokens of the context)", out)
        self.assertNotIn("unknown", out)

    def test_advice_beyond_an_assumed_window_says_so_without_a_percentage(self):
        self.assume()
        self.pct(250000)
        rc, out, _ = self.check("--advise")
        self.assertIn("no advice on compacting: 250k tokens in use, window unknown (tokens exceed the assumed 200,000); set lead.context_window", out)
        self.assertNotIn("%", out)
        d = json.loads(self.check("--advise", "--json")[1])
        self.assertIs(d["usage"]["window_exceeded"], True)
        self.assertIn("exceed the assumed 200,000", d["advice"])
        self.assertNotIn("%", d["advice"])

    def test_json_carries_the_reasons_and_the_restart_block(self):
        self.pct(100000)
        self.run_dir("r1")
        rc, out, _ = self.check("--advise", "--json")
        d = json.loads(out)
        self.assertEqual((rc, d["safe"]), (1, False))
        self.assertEqual(len(d["reasons"]), 1)
        self.assertEqual(d["open_runs"][0]["state"], "prepared, not verified")
        self.assertEqual(d["usage"]["tokens"], 100000)
        self.assertIn("compact advised", d["advice"])
        self.assertTrue(d["restart"][0].startswith("After the compact"))

    def test_it_needs_a_project(self):
        rc, _, err = self.run_cli("lead", "compact-check", "--project", "nosuch")
        self.assertEqual(rc, 2)
        self.assertIn("no stored answers for project nosuch", err)


class SharedMergedTest(Base):
    """lib/run_state.py asks lib/merged.py whether the applied runs of one read are merged with one parse of the ref journal and one journal key
    for the repository. Every answer is the one a test of its own for each run (merged.merged, as before) gives: on generated registries, run
    directories, private apply records, ref journals and branches, hostile and malformed ones among them, the open runs, the open-runs command
    and compact-check print the same, fail the same and warn the same."""
    URL = "https://example.net/acme/app"
    registry, run_dir = Check.registry, Check.run_dir

    def setUp(self):
        super().setUp()
        os.chmod(self.state, 0o700)
        tree = self.git("write-tree")
        self.c = [self.git("commit-tree", tree, "-m", "c%d" % i) for i in range(7)]
        for branch, tip in (("feature/lc", 0), ("agent/x", 1), ("worktree-bridge-y", 2), ("runtime-own", 3), ("develop", 5)):
            self.git("update-ref", "refs/heads/" + branch, self.c[tip])                                  # c4 is on no branch: a rewrite takes it to c0
        r = subprocess.run([b"git", b"-C", self.repo.encode(), b"update-ref", b"refs/heads/\xffhostile", self.c[6].encode()], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)                                                      # c6 only on a branch whose name is not UTF-8
        self.common = os.path.join(self.repo, ".git")
        env = patch.dict(os.environ, QARGI_STATE=self.state)
        env.start()
        self.addCleanup(env.stop)

    def private(self, d, rng):
        """A private apply record of the run (STATE/apply/ID.json), valid or not, or none."""
        apply = os.path.join(self.state, "apply")
        os.makedirs(apply, 0o700, exist_ok=True)
        if rng.random() < 0.2:
            return
        rec = dict(run=d, status=rng.choice(("done", "done", "done", "built", "started", "lost")), branch=rng.choice(("agent/x", "agent/y", "")),
                   tip=rng.choice(self.c[:6] + ["not-a-tip"]))
        path = os.path.join(apply, os.path.basename(d) + ".json")
        with open(path, "w") as f:
            f.write(json.dumps(rec) if rng.random() > 0.05 else "{broken")
        os.chmod(path, 0o600)

    def journal(self, rng):
        lines = []
        for _ in range(rng.randint(0, 5)):
            kind = rng.randrange(7)
            if kind == 0:
                lines.append(dict(verb="ref:rewrite", repo=self.common, old=self.c[4], new=self.c[0]))
            elif kind == 1:
                lines.append(dict(verb="ref:rewrite", repo=self.common, old=self.c[1], new=self.c[4]))
            elif kind == 2:
                lines.append(dict(verb="review:apply", repo=self.common, ref="refs/heads/agent/x", new=rng.choice(self.c[:5])))
            elif kind == 3:
                lines.append(dict(verb="review:apply", repo=self.common, ref="refs/heads/agent/y", new=self.c[0], remote="origin"))
            elif kind == 4:
                lines.append(dict(verb="ref:rewrite", repo=os.path.join(self.t, "elsewhere", ".git"), old=self.c[1], new=self.c[0]))
            elif kind == 5:
                lines.append(dict(verb="feature:merge", project="app", repo=self.common, epoch=1))
            else:
                lines.append("{cut off")
        with open(os.path.join(self.state, "ref-journal.jsonl"), "w") as f:
            f.write("".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines))

    def state_of(self, n, rng):
        """Case N: the registry, its run directories and apply records, and the journal, all new."""
        for name in ("local-runs.jsonl", "ref-journal.jsonl"):
            if os.path.lexists(os.path.join(self.state, name)):
                os.unlink(os.path.join(self.state, name))
        subprocess.run(["rm", "-rf", os.path.join(self.state, "apply")])
        root = os.path.join(self.t, "case%03d" % n)
        os.mkdir(root)
        rows, hostile = [], n % 8 == 7
        if hostile:                                                                                      # git names a branch that is not UTF-8
            os.mkdir(os.path.join(root, "hostile"))
            with open(os.path.join(root, "hostile", "applied"), "w") as f:
                f.write("agent/x %s\n" % self.c[6])
            rows.append({"run": os.path.join(root, "hostile"), "slug": "h", "ability": "build", "base": "feature/lc", "class": "write", "repo": self.repo})
        for k in range(rng.randint(1, 7)):
            kind = rng.choice(("marker", "marker", "private", "private", "lifecycle"))
            name = "run%d" % k if kind == "marker" else "qargi." + "".join(rng.choice("ABCDEFabcdef0123") for _ in range(5)) + str(k)
            d = os.path.join(root, name)
            if rng.random() > 0.1:
                os.mkdir(d)
                if kind == "marker":
                    marker = rng.choice((None, "verified", "applied", "applied", "applied"))
                    if marker == "verified":
                        open(os.path.join(d, "verified"), "w").close()
                    elif marker:
                        tips = self.c[:6] + [self.c[3], self.c[4], "not-a-tip"]                     # c3 merged unless the answers own runtime-*
                        words = [rng.choice(("agent/x", "agent/y", "feature/lc")), rng.choice(tips)][:rng.choice((0, 1, 2, 2, 2, 2, 2))]
                        with open(os.path.join(d, "applied"), "w") as f:
                            f.write(" ".join(words) + "\n")
            if kind == "private":
                self.private(d, rng)
            row = {"run": d, "slug": "s%d" % k, "ability": "build", "base": rng.choice(("feature/lc", "feature/lc", "feature/other")), "started": "1"}
            cls = rng.choice(("write", "write", "read-only", None))
            if cls:
                row["class"] = cls
            where = rng.random()
            if where < 0.7:
                row["repo"] = self.repo
            elif where < 0.85:
                row["url"] = self.URL                                                                    # matched by the url: merged in the project's repository
            else:
                row["repo"] = os.path.join(self.t, "elsewhere")
            answers = rng.choice((None, {}, {"runs": {"owned_refs": ["refs/heads/runtime-*"]}}, {"runs": {"owned_refs": ["refs/heads/runtime-*"]}},
                                  {"runs": {"owned_refs": "refs/heads/runtime-*"}}))
            if answers is not None:
                row["answers"] = answers
            if kind == "lifecycle":
                row["lifecycle"] = 1
            if rng.random() < 0.08:
                row[rng.choice(("cleaned", "closed"))] = "1"
            rows.append(row)
            if rng.random() < 0.08:
                rows.append(dict(row, slug="again"))                                                     # the same name again: the later line holds
        self.answers["repo"] = {"url": self.URL, "path": self.repo} if rng.random() < 0.85 else {"url": self.URL}   # the project's repository by its url alone
        self.write_answers()
        text = "".join(json.dumps(r) + "\n" for r in rows)
        if rng.random() < 0.05:
            text += "{broken\n"
        with open(os.path.join(self.state, "local-runs.jsonl"), "w") as f:
            f.write(text)
        self.journal(rng)

    def outcome(self, fn):
        import merged
        merged._warned = False                                                                           # the journal's warning is given once in a process
        with patch("sys.stdout", io.StringIO()) as out, patch("sys.stderr", io.StringIO()) as err:
            try:
                value = fn()
            except Exception as e:                                                                      # noqa: BLE001  (a failure is a result to compare)
                value = ("raised", type(e).__name__, str(e))
        return value, out.getvalue(), err.getvalue()

    def results(self):
        args = argparse.Namespace(project="app", feature="lc", json=True, advise=False)
        repo = self.answers["repo"].get("path", "")
        runs = lambda: [(tuple(r), r.cls, r.apply_status, r.private_tip, r.private_branch, r.repo, run_state.closing(r))
                        for r in run_state.open_runs(self.state, repo, self.URL)]
        return [self.outcome(runs), self.outcome(lambda: lead_usage.cmd_open_runs(args, self.conf, self.state)),
                self.outcome(lambda: lead_usage.cmd_check(args, self.conf, self.state))]

    def test_one_read_answers_as_a_test_for_each_run(self):
        import merged
        import random
        rng, seen = random.Random(20261224), set()
        for n in range(64):
            self.state_of(n, rng)
            answers = []
            def tip(*a, original=merged.merged_tip):
                answers.append(original(*a))
                return answers[-1]
            with patch.object(merged, "merged_tip", tip):
                shared = self.results()
            seen.update(("merged", "not merged", "no tip")[rc] for rc in answers)
            with patch.object(run_state, "merged_check", lambda state: merged.merged):
                each = self.results()
            self.assertEqual(shared, each, "case %d" % n)
            value, _, err = shared[0]
            if isinstance(value, list):
                seen.update(r[0][4] for r in value)
            else:
                seen.add(value[1])                                                                       # the name of what was raised
            if "ref journal" in err:
                seen.add("warned")
        expected = {"applied, not merged", "verified, not applied", "prepared, not verified", run_state.INSPECTION_FAILED, "warned",
                    "merged", "not merged", "no tip"}
        if locale.getpreferredencoding(False).lower().replace("-", "") == "utf8":
            expected.add("UnicodeDecodeError")                                                           # git's answer names the branch that is not UTF-8
        self.assertLessEqual(expected, seen)

    def test_open_runs_parses_the_journal_once_and_resolves_the_repository_once(self):
        import merged
        names = []
        for i, tip in enumerate(self.c[:5]):
            owned = {"answers": {"runs": {"owned_refs": ["refs/heads/runtime-*"]}}} if i % 2 else {}
            names.append(self.run_dir("applied%d" % i, ("applied", "agent/x %s\n" % tip), **owned))
        with open(os.path.join(self.state, "ref-journal.jsonl"), "w") as f:
            f.write(json.dumps(dict(verb="ref:rewrite", repo=self.common, old=self.c[4], new=self.c[0])) + "\n")
        with patch.object(merged, "journal_records", wraps=merged.journal_records) as journal, \
                patch.object(merged, "journal_keys", wraps=merged.journal_keys) as common, \
                patch.object(merged, "excluder", wraps=merged.excluder) as excluder:
            runs = run_state.open_runs(self.state, self.repo, "")
        self.assertEqual([r[0] for r in runs], [names[1], names[2], names[3]])                        # c0 on feature/lc, c4 rewritten to c0: merged
        self.assertEqual((journal.call_count, common.call_count, excluder.call_count), (1, 1, 2))


class Advice(Base):
    def advice(self, *args):
        r = subprocess.run([sys.executable, "-I", LEADPY, "advice", "--state", self.state, "--conf", self.conf, "--project", "app", "--cwd", self.repo, *args],
                           capture_output=True, text=True, env=self.env())
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_it_speaks_from_the_threshold_up(self):
        self.pct(78000)                                                                                   # 39%
        self.assertEqual(self.advice(), "")
        self.pct(80000)                                                                                   # 40%
        self.assertEqual(self.advice(), "lead: 40%, 80k tokens of context; compact is safe now: compact the session\n")

    def test_the_threshold_is_the_rounded_percent_on_a_known_window_and_the_raw_ratio_on_an_assumed_one(self):
        self.pct(79990)                                                                                   # 39.995%: the percent rounds to 40.0, the raw ratio is below 40
        self.assertEqual(self.advice(), "lead: 40%, 80k tokens of context; compact is safe now: compact the session\n")
        self.assume()
        self.assertEqual(self.advice(), "")                                                               # assumed window: the raw ratio decides, so it stays silent
        self.pct(80000)
        self.assertEqual(self.advice(), "lead: 80k tokens of context, " + UNKNOWN + "\n")

    def test_the_token_count_is_beside_the_percentage(self):
        self.transcript("s1", [turn(1, 179999, 0, model="model-b[1m]")])
        self.answers["lead"] = {"compact_advice_pct": 10}
        self.write_answers()
        self.assertEqual(self.advice(), "lead: 18%, 180k tokens of context; compact is safe now: compact the session\n")
        self.answers["lead"] = {"compact_advice_pct": 10, "context_window": 4000000}
        self.write_answers()
        self.transcript("s1", [turn(1, 1199999, 0)])
        self.assertEqual(self.advice(), "lead: 30%, 1.2M tokens of context; compact is safe now: compact the session\n")

    def test_a_known_window_has_no_label_in_the_line(self):
        self.assume()
        self.transcript("s1", [turn(1, 499999, 0, model="model-b[1m]")])                                    # 50% of 1,000,000
        self.assertEqual(self.advice(), "lead: 50%, 500k tokens of context; compact is safe now: compact the session\n")

    def test_the_stage_line_on_an_assumed_window_names_the_tokens_and_no_percentage_or_compact(self):
        self.assume()
        self.pct(100000)
        self.assertEqual(self.advice(), "lead: 100k tokens of context, " + UNKNOWN + "\n")
        self.pct(250000)
        self.assertEqual(self.advice(), "lead: 250k tokens of context, window unknown (tokens exceed the assumed 200,000); set lead.context_window\n")
        self.pct(78000)                                                                                   # below the threshold of the guess: nothing to say
        self.assertEqual(self.advice(), "")
        self.transcript("s1", [turn(1, 1099999, 0, model="model-b[1m]")])                                 # beyond a window the model gave: the same line, no percentage
        self.assertEqual(self.advice(), "lead: 1.1M tokens of context, window unknown (tokens exceed the assumed 1,000,000); set lead.context_window\n")
        d = os.path.join(self.t, "r1")                                                                    # a compact that is not safe: still no word of it
        os.makedirs(d)
        with open(os.path.join(self.state, "local-runs.jsonl"), "w") as f:
            f.write(json.dumps({"run": d, "slug": "r1", "ability": "build", "class": "write", "base": "feature/lc", "repo": self.repo}) + "\n")
        self.pct(100000)
        self.assertEqual(self.advice(), "lead: 100k tokens of context, " + UNKNOWN + "\n")
        self.answers["lead"] = {"context_window": 200000}                                                 # the answer: the percentage and the advice are back
        self.write_answers()
        self.assertIn("lead: 50%, 100k tokens of context; compact is not safe yet", self.advice())

    def test_the_threshold_is_an_answer_and_zero_turns_it_off(self):
        self.pct(100000)
        self.answers["lead"] = {"compact_advice_pct": 60, "context_window": 200000}
        self.write_answers()
        self.assertEqual(self.advice(), "")
        self.answers["lead"] = {"compact_advice_pct": 50, "context_window": 200000}
        self.write_answers()
        self.assertIn("lead: 50%, 100k tokens of context;", self.advice())
        self.answers["lead"] = {"compact_advice_pct": 0, "context_window": 200000}
        self.write_answers()
        self.assertEqual(self.advice(), "")

    def test_it_says_why_not_when_a_compact_is_not_safe(self):
        self.pct(100000)
        d = os.path.join(self.t, "r1")
        os.makedirs(d)
        with open(os.path.join(self.state, "local-runs.jsonl"), "w") as f:
            f.write(json.dumps({"run": d, "slug": "r1", "ability": "build", "class": "write", "base": "feature/lc", "repo": self.repo}) + "\n")
        out = self.advice()
        self.assertEqual(out, "lead: 50%, 100k tokens of context; compact is not safe yet: a local run is prepared and not verified (qargi lead compact-check)\n")

    def test_for_a_merge_it_waits_for_the_last_open_run_of_the_feature(self):
        self.pct(100000)
        d = os.path.join(self.t, "r1")
        os.makedirs(d)
        with open(os.path.join(self.state, "local-runs.jsonl"), "w") as f:
            f.write(json.dumps({"run": d, "slug": "r1", "ability": "build", "class": "write", "base": "feature/lc", "repo": self.repo}) + "\n")
        self.assertEqual(self.advice("--feature", "lc"), "")                                              # a run of feature/lc is still open
        self.assertIn("compact is not safe yet", self.advice("--feature", "other"))                       # not a run of that feature
        subprocess.run(["rm", "-rf", d])
        self.assertIn("compact is safe now", self.advice("--feature", "lc"))

    def test_it_never_fails_and_prints_nothing_when_it_cannot_tell(self):
        self.assertEqual(self.advice(), "")                                                               # no transcript
        r = subprocess.run([sys.executable, "-I", LEADPY, "advice", "--state", self.state, "--conf", self.conf, "--project", "nosuch"], capture_output=True, text=True, env=self.env())
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        os.makedirs(os.path.join(self.state, "ref-journal.jsonl"))                                          # a journal that is a directory
        self.pct(100000)
        self.assertIn("lead: 50%, 100k tokens of context;", self.advice())


if __name__ == "__main__":
    unittest.main()
