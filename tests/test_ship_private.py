"""scripts/ship.py private: named branches to the private repository (ENV-7), in the made-up world of test_publish.py with a
second bare repository, login and token. Nothing here reaches GitHub or a keychain, and every name and value is made up."""
import base64
import contextlib
import io
import json
import os
import pty
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import publish  # noqa: E402
import ship  # noqa: E402
from tests.test_publish import OWNER, TOKEN, URL, Base  # noqa: E402

KEEPER = "Made-Up-Keeper"
KEPT = "made-up-token-of-the-keeper"
REPO = f"{KEEPER}/y"
PRIVATE = f"https://github.com/{REPO}" ".git"
PROMPT = "Type the repository's name to send them: "
ONE, TWO, THREE = "env-1-one", "env-2-two", "env-3-three"

GIT = """#!/bin/sh
case "$1" in
  remote) exec "$REAL_GIT" "$@" ;;
  credential) printf 'username=x\\npassword=%s\\n' "$DEFAULT_GIT"; exit 0 ;;
esac
printf 'git' >> "$LOG"; printf ' %s' "$@" >> "$LOG"; printf ' [%s]\\n' "$GH_TOKEN" >> "$LOG"
exec "$REAL_GIT" -c "url.$BARE.insteadOf=$URL" -c "url.$PRIVATE_BARE.insteadOf=$PRIVATE_URL" "$@"
"""
SECURITY = f"""#!/bin/sh
printf 'security' >> "$LOG"; printf ' %s' "$@" >> "$LOG"; printf ' []\\n' >> "$LOG"
[ -f "$SHIP_LOCKED" ] && {{ echo 'User interaction is not allowed.' >&2; exit 36; }}
[ "$*" = "find-generic-password -a {KEEPER} -s gamelab-ship -w $HOME/Library/Keychains/gamelab-ship.keychain-db" ] || exit 44
echo '{KEPT}'
"""
GH = f"""#!{sys.executable} -I
import json, os, sys
a, token = sys.argv[1:], os.environ.get("GH_TOKEN", "")
state = json.load(open(os.environ["STATE"], encoding="utf-8"))
with open(os.environ["LOG"], "a", encoding="utf-8") as f:
    f.write("gh " + " ".join(a) + f" [{{token}}] {{os.environ.get('GH_REPO', '')}}\\n")
if a[:2] == ["api", "user"]:
    who = state["token_of" if token == "{KEPT}" else "default"]
    print(who if "--jq" in a else json.dumps({{"login": who, "id": 8}}))
elif a[:2] == ["api", "repos/{{owner}}/{{repo}}"] and token == "{KEPT}" and os.environ.get("GH_REPO") == "{REPO}":
    print(state[a[3].lstrip(".")])
else:
    sys.exit("HTTP 500")
"""


def only_there(tmp, url):
    """A file of settings that sends a push to `url` nowhere else, for an `includeIf` that asks for a remote with it."""
    file = tmp / "included"
    file.write_text(f'[remote "{url}"]\n\tpushurl = {url}\n', encoding="utf-8")
    return str(file)


def shallow(test, tip):
    """Both ways to tell git that `tip` has no parents, so that it hides them; none is left behind."""
    file, other = test.repo / ".git" / "shallow", test.tmp / "shallow"
    for one in (file, other):
        one.write_text(tip + "\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"GIT_SHALLOW_FILE": str(other)} if one is other else {}):
            yield
        one.unlink()


class PrivateTest(Base):
    main = staticmethod(ship.main)

    def setUp(self):
        super().setUp()
        for name, text in (("git", GIT), ("gh", GH), ("security", SECURITY)):
            (self.tmp / "bin" / name).write_text(text, encoding="utf-8")
        self.bare = self.tmp / "private.git"
        # No protocol but `file`: a stand-in that a test takes away must not lead to the network.
        os.environ.update(PRIVATE_BARE=str(self.bare), PRIVATE_URL=PRIVATE, GIT_ALLOW_PROTOCOL="file")
        self.git("init", "-q", "--bare", "-b", "main", "private.git", cwd=self.tmp)
        self.git("remote", "add", "private", PRIVATE)
        self.keeper = self.work / "keys" / "private.login"
        self.keeper.write_text(KEEPER + "\n", encoding="utf-8")
        self.tips = {name: self.branch(name) for name in (ONE, TWO, THREE)}
        self.answer, self.seen = REPO, None  # what is typed (an exception: raised), what stood there at the question
        self.at_question = self.at_look = self.at_push = lambda: None  # what happens meanwhile
        real = publish.run_git

        def typed(prompt):
            self.assertEqual(prompt, PROMPT)
            self.seen = sys.stdout.getvalue()
            self.at_question()
            if isinstance(self.answer, type):
                raise self.answer
            return self.answer

        def run_git(*args, **kw):
            if "push" in args:
                self.at_push()
            if "ls-remote" in args:
                self.at_look()
            return real(*args, **kw)
        self.terminal = mock.Mock(return_value=True)
        for patch in (mock.patch("builtins.input", typed), mock.patch.object(ship, "terminal", self.terminal),
                      mock.patch.object(publish, "run_git", run_git)):
            patch.start()
            self.addCleanup(patch.stop)

    def state(self, **kw):
        state = {"default": "someone", "token_of": KEEPER, "full_name": REPO, "visibility": "private", **kw}
        Path(os.environ["STATE"]).write_text(json.dumps(state), encoding="utf-8")

    def git(self, *a, cwd=None):
        """Commits as the hooks want them: a noreply address and UTC. These branches are sent as they are."""
        who = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER")
               for k, v in (("NAME", "wip"), ("EMAIL", "8+wip@users.noreply.github.com"))}
        p = publish.subprocess.run(["git", *a], cwd=cwd or self.repo, env={**os.environ, **who, "TZ": "UTC"},
                                   capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def add(self, file, text, message="wip"):
        """A commit on the branch that is checked out."""
        (self.repo / file).write_text(text, encoding="utf-8")
        self.git("add", file)
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def branch(self, name, file=None, text="a clean line\n", message=None):
        """The tip of `name`, built (again) as one commit on main."""
        self.git("switch", "-q", "-C", name, "main")
        return self.add(file or f"{name}.txt", text, message or f"wip on {name}")

    def there(self):
        """{branch: commit} of the private repository."""
        lines = self.git("for-each-ref", "--format=%(refname:lstrip=2) %(objectname)", "refs/heads", cwd=self.bare)
        return dict(line.split(" ") for line in lines.splitlines())

    def tracked(self, name):
        return self.git("for-each-ref", "--format=%(objectname)", f"refs/remotes/private/{name}")

    def unseen(self, name, source=None):
        """`name` is in the private repository and this checkout has no record of it. A newer git (seen: 2.56) records
        a push to an address that a remote has, an older one (seen: 2.54) does not; the record goes either way."""
        self.git("push", "-q", PRIVATE, f"{source or name}:refs/heads/{name}")
        self.git("update-ref", "-d", f"refs/remotes/private/{name}")
        self.assertEqual(self.tracked(name), "")

    def elsewhere(self, name, parent):
        """A commit on `name` of the private repository, which this checkout has not seen."""
        commit = self.git("commit-tree", parent + "^{tree}", "-p", parent, "-m", "from elsewhere", cwd=self.bare)
        self.git("update-ref", f"refs/heads/{name}", commit, cwd=self.bare)
        return commit

    def run_(self, *argv):
        self.seen = None
        code, out = super().run_(*argv)
        self.assertNotIn(KEPT, out)
        self.assertFalse([name for name, value in os.environ.items() if KEPT in value])
        for line in self.lines:
            self.assertNotIn(KEPT, line.rpartition(" [")[0])
        for file in (f for folder in (self.repo, self.work, self.bare) for f in folder.rglob("*")):
            if file.is_file():
                self.assertNotIn(KEPT.encode(), file.read_bytes(), file)
        return code, out

    def send(self, *argv):
        return self.run_("private", *argv)

    def pushes(self):
        return [line for line in self.lines if " push " in line]

    def unsent(self, code, says, *argv, asked=False, question=None):
        """The run stops with `code`, with or without the keychain and the question, and nothing changes there."""
        before = self.there()
        got, out = self.send(*argv)
        self.assertEqual((got, self.asked(), self.seen is not None),
                         (code, asked, asked if question is None else question), out)
        self.assertEqual((self.there(), self.pushes()), (before, []))
        self.assertIn(says, out)
        self.assertNotIn("Traceback", out)
        return out

    def sent(self, *argv):
        code, out = self.send(*argv)
        self.assertEqual(code, 0, out)
        return out

    # Nothing is sent, and the keychain is not asked.

    def test_01_only_at_a_terminal(self):
        self.terminal.return_value = False
        self.unsent(2, "terminal", ONE)
        self.assertEqual(self.lines, [])

    def test_02_no_branch_named(self):
        self.unsent(2, "BRANCH")

    def test_03_an_option_is_no_branch(self):
        self.unsent(2, "usage: ship.py private", "--force")
        self.unsent(2, "--force", "--", "--force")
        self.unsent(2, "--rep", ONE, "--rep")  # never a shortened --replace

    def test_04_never_main(self):
        for name in ("main", "MAIN"):  # one file to a disk that ignores case
            self.unsent(2, "main is never sent", ONE, name)

    def test_05_an_unknown_branch_or_a_name_twice(self):
        for name in ("absent", "../x", f"{ONE}~0", ONE.upper(), f"refs/heads/{ONE}"):
            self.unsent(2, "no such branch here", name)
        self.unsent(2, "named twice", ONE, TWO, ONE)

    def test_06_a_capture(self):
        self.branch(ONE, "x.pcap")
        self.unsent(1, "x.pcap: blocked extension", ONE)

    def test_07_a_key_also_when_a_later_commit_removes_it(self):
        (self.work / "keys" / "made-up.key").write_text("Made-Up-Key-Value\n", encoding="utf-8")
        self.branch(ONE, text="it is made-up-key-value\n")
        self.unsent(1, "the game data check", ONE)
        self.add(f"{ONE}.txt", "gone\n")
        self.unsent(1, "the game data check", ONE)

    def test_08_a_listed_word(self):
        self.branch(ONE, message="wip by listedword")
        self.unsent(1, "the personal check", ONE)
        self.git("branch", "listedword", TWO)
        self.unsent(1, "[L1]", "listedword")

    def test_09_the_login_file(self):
        self.keeper.write_text("two words\n", encoding="utf-8")
        self.unsent(5, "WORK/keys/private.login does not hold one login", ONE)
        self.keeper.unlink()
        self.unsent(3, "WORK/keys/private.login is missing", ONE)

    def test_09b_a_check_with_nothing_to_compare_with(self):
        (self.tmp / "list").unlink()
        self.unsent(3, "could not compare", ONE)

    def test_10_the_remote(self):
        for url in ("git" f"@github.com:{REPO}.git", "https://github.com/" "someone/y.git", f"https://example.com/{REPO}"):
            self.git("remote", "set-url", "private", url)
            self.unsent(2, "private is not a repository of the login in WORK/keys/private.login", ONE)
        self.git("remote", "set-url", "private", PRIVATE)
        self.git("remote", "set-url", "--push", "private", f"https://github.com/{KEEPER}/z" ".git")
        self.unsent(2, "private is not", ONE)
        self.git("remote", "remove", "private")
        self.unsent(2, "private is not", ONE)

    def test_10b_the_repository_of_origin(self):
        self.keeper.write_text(OWNER + "\n", encoding="utf-8")
        self.git("remote", "set-url", "private", URL.lower())
        for origin in (URL, "git" f"@github.com:{OWNER}/x.git"):
            self.git("remote", "set-url", "origin", origin)
            self.unsent(2, "the same repository as origin", ONE)

    def test_10c_an_origin_of_another_owner(self):
        other = "https://github.com/" "someone/x.git"
        self.git("remote", "set-url", "origin", other)
        os.environ["URL"] = other  # the stand-in has a public main there too
        self.unsent(2, "origin is not a repository of the login in WORK/keys/publish.login", ONE)
        self.assertEqual([line for line in self.lines if " fetch " in line], [])

    def test_10d_no_login_that_publishes(self):
        self.login.unlink()
        self.unsent(3, "WORK/keys/publish.login is missing", ONE)

    def test_10e_the_setup_text_names_every_login_file(self):
        text = (Path(ship.__file__).parent.parent / "docs" / "design.md").read_text(encoding="utf-8")
        setup, end, _ = text.partition("\n**The tokens that publish**")[2].partition("\nEach of the two tokens is in ")
        self.assertTrue(end, "the setup part of docs/design.md is not where this test looks for it")
        files = set(re.findall(r"WORK/keys/\w+\.login", ship.__doc__))
        self.assertEqual(files, {"WORK/keys/private.login", "WORK/keys/publish.login"})
        self.assertEqual([file for file in sorted(files) if file not in setup], [])

    def test_11_any_other_answer(self):
        for answer in ("", "yes", ONE, REPO.upper(), EOFError, KeyboardInterrupt):
            self.answer = answer
            self.assertTrue(self.unsent(4, "nothing sent", ONE, question=True).endswith("nothing sent\n"))

    def test_11b_what_was_typed_ahead_is_no_answer(self):
        keyboard, slave = pty.openpty()
        self.addCleanup(os.close, keyboard)
        with open(slave, "r", encoding="utf-8") as tty:
            os.write(keyboard, f"{REPO}\n".encode())

            def late(prompt):
                os.write(keyboard, b"\n")
                return tty.readline()
            with mock.patch.object(sys, "stdin", tty), mock.patch("builtins.input", late):
                self.unsent(4, "nothing sent", ONE)

    # Nothing is sent, after the answer.

    def test_12_the_keychain_gives_no_token(self):
        (self.tmp / "locked").touch()
        self.unsent(5, "the gamelab-ship keychain gave no token for the login in WORK/keys/private.login", ONE, asked=True)

    def test_13_a_token_of_another_login(self):
        self.state(token_of="someone")
        self.unsent(5, "not the one named in WORK/keys/private.login", ONE, asked=True)

    def test_14_a_repository_that_is_not_private(self):
        for visibility in ("public", "internal", ""):
            self.state(visibility=visibility)
            self.unsent(2, "does not call the repository private", ONE, asked=True)

    def test_15_another_repository(self):
        self.state(full_name=f"{KEEPER}/renamed")
        self.unsent(2, "another repository than private names", ONE, asked=True)

    def test_16_a_plain_gh_may_have_the_private_login(self):
        self.state(default=KEEPER)
        self.sent(ONE)
        self.assertEqual(self.there(), {ONE: self.tips[ONE]})

    def test_17_the_private_side_moved(self):
        self.sent(ONE)
        self.git("switch", "-q", ONE)
        self.add("more.txt", "more\n")
        moved = self.elsewhere(ONE, self.tips[ONE])
        self.unsent(8, "run the same command again", TWO, ONE, asked=True)
        self.assertEqual((self.tracked(ONE), self.tracked(TWO)), (moved, ""))
        self.answer = "no"
        self.unsent(4, f"REPLACES {moved[:8]}: 1 commit there is not in this branch", ONE, "--replace", question=True)

    def test_17b_a_branch_there_that_was_never_seen_or_is_gone(self):
        self.unseen(ONE, "main")
        self.unsent(8, "run the same command again", ONE, asked=True)
        self.assertEqual(self.tracked(ONE), self.root)
        self.git("update-ref", "-d", f"refs/heads/{ONE}", cwd=self.bare)
        self.unsent(8, "run the same command again", ONE, asked=True)
        self.assertEqual(self.tracked(ONE), "")
        self.sent(ONE)

    def test_18_commits_there_that_are_not_here(self):
        self.sent(ONE)
        self.branch(ONE, text="rebuilt\n")
        out = self.unsent(1, "--replace gives them up", ONE)  # the view shows it: no question, no keychain
        self.assertIn("REPLACES", out)
        self.assertIn("as last seen, the private side has commits", out)
        self.assertIn("fetch", out.splitlines()[-1])

    def test_18b_the_same_after_the_keychain(self):
        self.sent(ONE)
        self.branch(ONE, text="rebuilt\n")
        branches = ship.found([ONE], self.root)
        before = self.there()
        with self.assertRaises(ship.Stop) as stop, contextlib.redirect_stdout(io.StringIO()):
            ship.send_private(mock.Mock(replace=False), branches, publish.Door(KEEPER, REPO, "private"))
        self.assertEqual((stop.exception.code, self.there()), (1, before))

    # Sent.

    def test_19_a_new_branch_and_one_that_moved_forward(self):
        self.sent(ONE)
        old = self.tips[ONE]
        self.git("switch", "-q", ONE)
        self.add("more.txt", "more\n", "second title")
        tip = self.add("more.txt", "more and more\n", "third title")
        self.git("tag", "-a", "-m", "x", "v1")
        out = self.sent(ONE, TWO)
        self.assertEqual(self.there(), {ONE: tip, TWO: self.tips[TWO]})
        self.assertEqual((self.tracked(ONE), self.tracked(TWO)), (tip, self.tips[TWO]))
        self.assertEqual((len(self.pushes()), len([x for x in self.lines if x.startswith("security ")]),
                          len([x for x in self.lines if " ls-remote " in x])), (1, 1, 1))
        self.assertEqual(self.pushes()[0].split(" push ")[1],
                         f"--atomic --no-follow-tags {PRIVATE} {tip}:refs/heads/{ONE} {self.tips[TWO]}:refs/heads/{TWO} "
                         f"[{KEPT}]")
        self.assertEqual(self.git("tag", cwd=self.bare), "")
        for text in (REPO, f"{ONE}: 2 new commits on {old[:8]}\n", f"{TWO}: 1 new commit, new there\n", "second title",
                     "third title", f"wip on {TWO}", "passed: game data, personal (4 commits)\n",
                     "next: push 2 branches; nothing public changes\n"):
            self.assertIn(text, self.seen)
        self.assertNotIn(f"wip on {ONE}", self.seen)
        self.assertEqual(out.splitlines()[-1],
                         f"sent: {ONE} at {tip[:8]}, {TWO} at {self.tips[TWO][:8]} | same: - | replaced: -")
        self.assertEqual(self.public("*"), self.root)  # nothing public changed

    def test_20_the_same_command_again(self):
        self.sent(ONE, TWO)
        out = self.unsent(0, "nothing to send", ONE, TWO)
        self.assertIn(f"{ONE}: at {self.tips[ONE][:8]} there, as last seen\n", out)
        self.assertTrue(out.endswith("nothing to send, as last seen: the private side was not asked\n"), out)
        self.assertNotIn("already", out)
        self.assertEqual([line for line in self.lines if line.startswith("gh ")], [])

    def test_21_there_already_but_never_seen_here(self):
        self.unseen(ONE)
        out = self.unsent(0, f"sent: - | same: {ONE} at {self.tips[ONE][:8]} | replaced: -", ONE, asked=True)
        self.assertIn("new there", out)
        self.assertEqual(self.tracked(ONE), self.tips[ONE])

    def test_22_a_rebuilt_branch_is_replaced(self):
        self.sent(ONE)
        old, new = self.tips[ONE], self.branch(ONE, text="rebuilt\n", message="rebuilt")
        out = self.sent(ONE, TWO, "--replace")
        self.assertIn(f"{ONE}: REPLACES {old[:8]}: 1 commit there is not in this branch\n", self.seen)
        self.assertIn("rebuilt", self.seen)
        self.assertEqual(self.there(), {ONE: new, TWO: self.tips[TWO]})
        self.assertEqual(out.splitlines()[-1],
                         f"sent: {TWO} at {self.tips[TWO][:8]} | same: - | replaced: {ONE} at {new[:8]}")

    def test_22b_the_lease(self):
        self.sent(ONE)
        old = self.tips[ONE]
        self.branch(ONE, text="rebuilt\n")
        self.at_push = lambda: self.elsewhere(ONE, old)
        code, out = self.send(ONE, TWO, "--replace")
        moved = self.there()[ONE]
        self.assertEqual((code, self.there()), (5, {ONE: moved}), out)
        self.assertEqual(self.git("rev-parse", moved + "^", cwd=self.bare), old)
        self.assertIn("NOT KNOWN whether anything was sent", out)  # the private side is another one than before the push
        self.at_push = lambda: self.elsewhere(TWO, old)  # one that was new in the view
        code, out = self.send(TWO, "--replace")
        self.assertEqual((code, self.git("rev-parse", self.there()[TWO] + "^", cwd=self.bare)), (5, old), out)

    def test_22c_a_branch_that_is_behind(self):
        self.git("switch", "-q", ONE)
        self.add("more.txt", "more\n")
        self.sent(ONE)
        self.git("reset", "-q", "--hard", self.tips[ONE])
        self.unsent(1, "--replace gives them up", ONE)
        self.sent(ONE, "--replace")
        self.assertEqual(self.there(), {ONE: self.tips[ONE]})

    def test_23_one_of_three_refused(self):
        self.branch(TWO, "x.pcap")
        self.unsent(1, TWO, ONE, TWO, THREE)
        self.assertEqual(self.there(), {})

    def test_23b_a_branch_without_a_commit_of_its_own(self):
        self.git("branch", "-q", "empty", "main")
        self.unsent(2, "empty has no commit that origin/main lacks", ONE, "empty")

    def test_24_ctrl_c(self):
        for where, name in ((publish, "target"), (publish, "check_commit")):
            with mock.patch.object(where, name, side_effect=KeyboardInterrupt):
                out = self.unsent(130, "stopped: nothing sent", ONE)
            self.assertTrue(out.endswith("nothing sent\n"), out)
        with mock.patch.object(publish, "Door", side_effect=KeyboardInterrupt):
            code, out = self.send(ONE)
        self.assertEqual((code, out.splitlines()[-1]),
                         (130, "stopped: the branches may be sent; the same command goes on"))
        self.at_push = mock.Mock(side_effect=KeyboardInterrupt)
        self.assertEqual(self.send(ONE)[0], 130)
        self.at_push = lambda: None
        self.sent(ONE)

    def test_24b_ctrl_c_at_the_passphrase_on_linux(self):
        with mock.patch.object(publish, "PLATFORM", "linux"), \
                mock.patch.object(publish.vault, "token", side_effect=KeyboardInterrupt):
            out = self.unsent(130, "stopped: nothing sent", ONE, question=True)
        self.assertTrue(out.endswith("\nstopped: nothing sent\n"), out)

    def test_25_no_token_anywhere_but_in_the_calls_that_need_it(self):
        # `run_` looks at the output, the command lines, the environment and the files of every run above.
        self.sent(ONE)
        got = {line.split(" [")[0].replace("-c credential.helper= -c credential.helper=!gh auth git-credential ", "")
               .split()[1] for line in self.lines if f"[{KEPT}]" in line}
        self.assertEqual(got, {"ls-remote", "push", "api"})
        self.assertFalse([line for line in self.lines if TOKEN in line])

    def test_26_a_title_is_written_out(self):
        self.branch(ONE, message="hid\x1b[2Kden \u202e end")
        self.sent(ONE)
        self.assertIn("hid\\x1b[2Kden \\u202e end\n", self.seen)
        self.assertNotIn("\x1b", self.seen)

    def failing_push(self, stderr, after=None):
        """(exit code, output) of a run whose push fails with `stderr`; `after` is what the next look gives, if not the truth."""
        real, pushed = publish.run_git, []

        def run_git(*a, **kw):
            if "push" in a:
                pushed.append(a)
                return publish.subprocess.CompletedProcess([], 128, "", stderr)
            return after if after and pushed and "ls-remote" in a else real(*a, **kw)
        with mock.patch.object(publish, "run_git", run_git):
            return self.send(ONE)

    def test_27_a_failed_push_is_looked_at_again(self):
        lost = "fatal: the remote end hung up\n"
        code, out = self.failing_push(lost)
        self.assertEqual((code, out.splitlines()[-1]), (5, "nothing sent"), out)
        gone = publish.subprocess.CompletedProcess([], 128, "", lost)
        there = publish.subprocess.CompletedProcess([], 0, f"{self.tips[ONE]}\trefs/heads/{ONE}\n", "")
        for after in (gone, there):
            code, out = self.failing_push(lost, after)
            self.assertEqual(code, 5)
            self.assertIn("NOT KNOWN whether anything was sent", out)
            self.assertNotIn("nothing sent", out)

    def test_28_the_hook_that_refuses_is_heard(self):
        self.hook("#!/bin/sh\necho \"a made-up reason, $GH_TOKEN\"\nprintf 'and\\033[2K more\\n' >&2\nexit 1\n")
        code, out = self.send(ONE)  # `run_` looks for the token
        self.assertEqual((code, self.there()), (5, {}), out)
        self.assertIn("a made-up reason, (token)", out)
        self.assertIn("and\\x1b[2K more", out)
        self.assertEqual(out.splitlines()[-1], "nothing sent")

    def test_28d_the_hint_about_grafts_is_no_reason(self):
        self.hook("#!/bin/sh\ngit log -1 --format=%s >&2\necho 'hint: a made-up hint' >&2\nexit 1\n")
        code, out = self.send(ONE)
        self.assertEqual(code, 5)
        self.assertNotIn("graft", out)
        for line in ("hint: a made-up hint\n", "error: failed to push some refs"):
            self.assertIn(line, out)

    def test_28b_what_a_hook_prints_decides_nothing(self):
        gone = publish.subprocess.CompletedProcess([], 128, "", "fatal: gone\n")
        for said in ("! [rejected] made up\n", "! [remote rejected] made up\n"):
            code, out = self.failing_push(said, gone)
            self.assertEqual(code, 5)
            self.assertIn("NOT KNOWN whether anything was sent", out)

    def test_28c_an_encoded_token(self):
        self.hook("#!/bin/sh\nprintf 'x-access-token:%s' \"$GH_TOKEN\" | base64\nexit 1\n")
        code, out = self.send(ONE)
        self.assertEqual(code, 5)
        self.assertNotIn(base64.b64encode(KEPT[3:-3].encode()).decode()[:12], out)
        self.assertNotIn(base64.b64encode(f"x-access-token:{KEPT}".encode()).decode()[24:-4], out)
        self.assertIn("(token)", out)

    # What stands between the checks and what is sent.

    def rewrite(self, key):
        """Let git turn the private address into the public repository."""
        self.git("config", f"url.{self.tmp / 'public.git'}.{key}", PRIVATE)

    def test_29_an_address_that_git_rewrites(self):
        self.git("remote", "set-url", "private", PRIVATE.removesuffix(".git"))
        self.rewrite("insteadOf")
        os.environ["PRIVATE_URL"] = "none"  # the stand-in's own rewriting would hide this one
        self.unsent(2, "git's url settings turn", ONE)
        self.assertEqual(self.public("*"), self.root)

    def test_29b_an_address_that_git_rewrites_for_a_push(self):
        self.git("config", "remote.private.pushurl", PRIVATE)  # git leaves such an address of a remote alone
        self.rewrite("pushInsteadOf")
        self.unsent(2, "git's url settings turn", ONE)
        self.assertEqual(self.public("*"), self.root)

    def test_29c_a_setting_that_comes_later(self):
        self.git("config", "remote.private.pushurl", PRIVATE)
        for when in ("at_question", "at_look"):
            setattr(self, when, lambda: self.rewrite("pushInsteadOf"))
            self.unsent(2, "git's url settings turn", ONE, asked=True)
            self.assertEqual(self.public("*"), self.root)
            looks = [line for line in self.lines if " ls-remote " in line]
            self.assertEqual(len(looks), when == "at_look")
            self.git("config", "--unset-all", f"url.{self.tmp / 'public.git'}.pushInsteadOf")
            setattr(self, when, lambda: None)

    def test_29d_settings_under_the_address_itself(self):
        for key in ("pushurl", "url"):
            self.git("config", f"remote.{PRIVATE}.{key}", str(self.tmp / "public.git"))
            self.unsent(2, "git's url settings turn", ONE)
            self.assertEqual(self.public("*"), self.root)
            self.git("config", "--unset", f"remote.{PRIVATE}.{key}")

    def test_29e_settings_for_the_check_itself(self):
        self.git("config", "remote.private.pushurl", PRIVATE)
        self.git("config", "remote.ship-address-check.pushurl", PRIVATE)
        self.rewrite("pushInsteadOf")
        self.unsent(2, "git's url settings turn", ONE)
        self.assertEqual(self.public("*"), self.root)

    def test_29f_a_count_of_settings_that_is_no_number(self):
        for value in ("abc", "-1", "\u00b2", "9" * 5000, "10000"):
            os.environ["GIT_CONFIG_COUNT"] = value
            code, out = self.send(ONE)
            self.assertEqual((code, out), (2, "GIT_CONFIG_COUNT is not a small whole number: nothing pushed\n"))

    def test_29g_settings_that_only_the_address_check_would_see(self):
        self.git("remote", "set-url", "private", PRIVATE.removesuffix(".git"))
        pairs = ((f"url.{self.tmp / 'public.git'}.pushInsteadOf", PRIVATE),
                 (f"includeIf.hasconfig:remote.*.url:{PRIVATE}.path", only_there(self.tmp, PRIVATE)))
        for key, value in pairs:  # in the checkout they stop it, and in the user's own file the push does not follow them
            self.git("config", key, value)
        self.unsent(2, "git must not follow", ONE)
        os.environ["GIT_CONFIG_GLOBAL"] = str(self.tmp / "global")
        for key, value in pairs:
            self.git("config", "--unset", key)
            self.git("config", "--global", key, value)
        self.sent(ONE)
        self.assertEqual((self.public("*"), self.there()), (self.root, {ONE: self.tips[ONE]}))

    def hidden(self):
        """ONE as a commit with a listed word and a clean one on top; the first of them."""
        bad = self.branch(ONE, message="wip by listedword")
        self.add("more.txt", "more\n")
        return bad

    def test_30_an_origin_main_that_was_moved_by_hand(self):
        self.git("update-ref", "refs/remotes/origin/main", self.hidden())
        self.unsent(1, "[L1]", ONE)
        self.assertEqual(self.git("rev-parse", "origin/main"), self.root)

    def test_30i_a_false_main_in_the_settings_of_the_user(self):
        false = self.tmp / "false.git"
        self.git("init", "-q", "--bare", "-b", "main", str(false))
        self.git("push", "-q", str(false), f"{self.hidden()}:refs/heads/main")
        self.insteadof(false)
        self.unsent(1, "[L1]", ONE)

    def test_30b_a_public_main_that_cannot_be_asked(self):
        (self.tmp / "public.git").rename(self.tmp / "away.git")
        code, out = self.send(ONE)
        (self.tmp / "away.git").rename(self.tmp / "public.git")
        self.assertEqual((code, self.asked(), self.seen, self.there()), (5, False, None, {}), out)

    def test_30h_a_git_that_is_too_old(self):
        git = self.tmp / "bin" / "git"
        text = git.read_text(encoding="utf-8")  # what git says to an option that it does not know
        git.write_text(text.replace("printf 'git'", '[ "$1 $2" = "fetch --porcelain" ] && exec "$REAL_GIT" fetch --made-up\n'
                                    "printf 'git'", 1), encoding="utf-8")
        out = self.unsent(5, "git is too old", ONE)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertIn("2.41", out)

    def test_30c_bad_content_that_is_there_already(self):
        bad = self.hidden()
        self.git("push", "-q", PRIVATE, f"{bad}:refs/heads/{ONE}")
        self.git("update-ref", f"refs/remotes/private/{ONE}", bad)
        self.unsent(1, "[L1]", ONE)

    def test_30d_the_commit_is_checked_and_not_a_name(self):
        self.hidden()
        self.git("tag", ONE, TWO)  # for a plain name git takes the tag, which is clean
        self.unsent(1, "[L1]", ONE)

    def test_30g_a_public_main_that_moved_on(self):
        self.move_main()
        self.sent(ONE)
        self.assertEqual(self.git("rev-parse", "origin/main"), self.public("main"))
        self.assertIn("passed: game data, personal (1 commit)\n", self.seen)

    def test_30e_a_public_tag_named_main(self):
        self.git("push", "-q", "origin", f"{self.hidden()}:refs/tags/main")
        self.unsent(1, "[L1]", ONE)

    def test_30f_what_the_fetch_gave_is_what_counts(self):
        bad, real = self.hidden(), publish.run_git

        def run_git(*a, **kw):
            p = real(*a, **kw)
            if "fetch" in a and "origin" in a:  # another program right after it
                self.git("update-ref", "refs/remotes/origin/main", bad)
                (self.repo / ".git" / "FETCH_HEAD").write_text(f"{bad}\t\tbranch 'main'\n", encoding="utf-8")
            return p
        with mock.patch.object(publish, "run_git", run_git):
            self.unsent(1, "[L1]", ONE)

    def grafts(self, line):
        """Both ways to give git a file of made-up parents; none is left behind."""
        file, other = self.repo / ".git" / "info" / "grafts", self.tmp / "grafts"
        file.parent.mkdir(exist_ok=True)
        for one in (file, other):
            one.write_text(line + "\n", encoding="utf-8")
            if one is other:
                os.environ["GIT_GRAFT_FILE"] = str(other)
            yield
            one.unlink()
            os.environ.pop("GIT_GRAFT_FILE", None)

    def test_31c_a_graft_hides_no_descent(self):
        self.sent(ONE)
        old, new = self.tips[ONE], self.branch(ONE, text="rebuilt\n")
        for _ in self.grafts(f"{new} {old}"):
            self.unsent(1, f"REPLACES {old[:8]}: 1 commit", ONE)

    def test_31d_a_graft_hides_no_commit_from_the_checks(self):
        self.hidden()
        for _ in self.grafts(f"{self.git('rev-parse', ONE)} {self.root}"):
            self.unsent(1, "[L1]", ONE)

    def test_31e_another_repository_in_the_environment_hides_no_commit(self):
        self.hidden()
        other = self.tmp / "clone"
        self.git("clone", "-q", "--no-local", str(self.repo), str(other), cwd=self.tmp)
        (other / ".git" / "shallow").write_text(self.git("rev-parse", ONE) + "\n", encoding="utf-8")
        with mock.patch.dict(os.environ, GIT_DIR=str(other / ".git")):
            code, out = self.send(ONE)
        self.assertEqual((code, self.there()), (1, {}), out)
        self.assertIn("[L1]", out)

    def test_31f_a_shallow_checkout_hides_no_commit_from_the_checks(self):
        self.hidden()
        for _ in shallow(self, self.git("rev-parse", ONE)):
            out = self.unsent(2, "the checkout is shallow", ONE)
            self.assertEqual(len(out.splitlines()), 1, out)

    def test_31_a_replaced_commit(self):
        true = self.branch(ONE, message="the true title")
        other = self.git("commit-tree", true + "^{tree}", "-p", self.root, "-m", "another title")
        self.git("replace", true, other)
        self.sent(ONE)
        self.assertIn("the true title", self.seen)
        self.assertNotIn("another title", self.seen)

    def test_31b_a_replaced_commit_hides_no_descent(self):
        self.sent(ONE)
        old, new = self.tips[ONE], self.branch(ONE, text="rebuilt\n")
        self.git("replace", new, self.git("commit-tree", new + "^{tree}", "-p", old, "-m", "x"))
        self.unsent(1, f"REPLACES {old[:8]}: 1 commit", ONE)

    def test_32_commits_of_two_branches_are_counted_once(self):
        self.git("switch", "-q", ONE)
        self.add("more.txt", "more\n")
        self.git("switch", "-q", "-C", TWO, ONE)
        self.add("two.txt", "two\n")
        self.sent(ONE, TWO)
        self.assertIn("passed: game data, personal (3 commits)\n", self.seen)

class PublicTest(Base):
    def test_the_public_door_does_not_ask_for_the_visibility(self):
        with contextlib.redirect_stdout(io.StringIO()):
            door = publish.Door(OWNER, f"{OWNER}/x")
        self.assertEqual(door.login, OWNER)
        self.assertNotIn("visibility", self.log.read_text(encoding="utf-8"))

    def test_a_public_address_that_git_rewrites_for_a_push(self):
        other = self.tmp / "other.git"
        self.git("init", "-q", "--bare", str(other))
        self.git("config", "remote.origin.pushurl", URL)
        os.environ["GIT_ALLOW_PROTOCOL"] = "file"

        def rewrite():
            self.git("config", f"url.{other}.pushInsteadOf", URL)
        real = publish.ready

        def ready(*a, **kw):
            plan = real(*a, **kw)
            rewrite()
            return plan
        with mock.patch.object(publish, "ready", ready):  # it comes after the checks
            self.refused(2, "git's url settings turn", asked=True)
        self.refused(2, "git's url settings turn")  # it was there before them
        self.assertEqual(self.git("for-each-ref", cwd=other), "")

    def test_public_settings_that_only_the_address_check_would_see(self):
        other = self.tmp / "other.git"
        self.git("init", "-q", "--bare", str(other))
        (self.tmp / "public").symlink_to("public.git")  # the stand-in for the address without .git, and so for both
        os.environ.update(GIT_ALLOW_PROTOCOL="file", BARE=str(self.tmp / "public"), URL=URL.removesuffix(".git"))
        self.git("remote", "set-url", "origin", URL.removesuffix(".git"))
        pairs = ((f"url.{other}.pushInsteadOf", URL),
                 (f"includeIf.hasconfig:remote.*.url:{URL}.path", only_there(self.tmp, URL)))
        for key, value in pairs:  # in the checkout they stop it, and in the user's own file the push does not follow them
            self.git("config", key, value)
        self.refused(2, "git must not follow")
        os.environ["GIT_CONFIG_GLOBAL"] = str(self.tmp / "global")
        for key, value in pairs:
            self.git("config", "--unset", key)
            self.git("config", "--global", key, value)
        code, out = self.item()
        self.assertEqual((code, self.git("for-each-ref", cwd=other)), (0, ""), out)
        self.assertTrue(self.public())

    def test_a_shallow_checkout_publishes_and_merges_nothing(self):
        os.environ["GIT_ALLOW_PROTOCOL"] = "file"
        for kind, text in (("msg", self.message), ("body", self.body)):
            (self.work / "publish" / f"env-9-thing.{kind}").write_bytes(text.read_bytes())
        for _ in shallow(self, self.git("rev-parse", "env-9-thing")):
            for main, argv in ((publish.main, ("item", "env-9-thing", "--message", self.message, "--body-file", self.body)),
                               (publish.main, ("land", "7")), (ship.main, ("env-9-thing",))):
                self.main = main
                with mock.patch.object(ship, "terminal", return_value=True), \
                        mock.patch("builtins.input", side_effect=AssertionError("no question")):
                    code, out = self.run_(*argv)
                self.assertEqual((code, self.asked(), self.public("*")), (2, False, self.root), out)
                self.assertIn("the checkout is shallow", out)
                self.assertEqual(len(out.splitlines()), 1, out)

    def test_a_public_tag_named_main(self):
        self.git("push", "-q", "origin", f"{self.root}:refs/tags/main")
        self.move_main()
        self.refused(8, "main has moved")

    def test_a_public_address_with_settings_of_its_own(self):
        os.environ["GIT_ALLOW_PROTOCOL"] = "file"
        self.git("config", f"remote.{URL}.pushurl", str(self.tmp / "other.git"))
        self.git("init", "-q", "--bare", str(self.tmp / "other.git"))
        self.refused(2, "git's url settings turn")
        self.assertEqual(self.git("for-each-ref", cwd=self.tmp / "other.git"), "")

    def test_the_merge_asks_for_the_address_again(self):
        os.environ["GIT_ALLOW_PROTOCOL"] = "file"
        other = self.tmp / "other.git"
        self.git("init", "-q", "--bare", str(other))
        self.assertEqual(self.item()[0], 0)
        head = self.public()
        self.git("push", "-q", "origin", f"{head}:refs/pull/7/head")
        view = json.dumps({"headRefName": "env-9-thing", "state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE",
                           "headRefOid": head, "baseRefName": "main",
                           "statusCheckRollup": [{"name": "a", "status": "COMPLETED", "conclusion": "SUCCESS"}]})
        run_gh, check_head = publish.github.run_gh, publish.check_head
        for key in (f"url.{other}.pushInsteadOf", "remote.origin.pushurl"):
            def late(*a):
                check_head(*a)
                self.git("config", key, URL if key.startswith("url") else str(other))
            with mock.patch.object(publish.github, "run_gh", lambda folder, args, input=None, env=None:
                                   view if args[:2] == ("pr", "view") else run_gh(folder, args, input, env)), \
                    mock.patch.object(publish, "check_head", late), mock.patch.object(publish.land, "MERGED_WAIT", 0):
                code, out = self.run_("land", "7")
            self.git("config", "--unset", key)
            self.assertEqual((code, self.git("for-each-ref", cwd=other), self.public("main")), (5, "", self.root), out)
            self.assertIn("nothing pushed", out)

    def test_a_merge_that_the_address_check_stops_moved_nothing(self):
        os.environ["GIT_ALLOW_PROTOCOL"] = "file"
        for kind, text in (("msg", self.message), ("body", self.body)):
            text.rename(self.work / "publish" / f"env-9-thing.{kind}")
        run_gh, check_head = publish.github.run_gh, publish.check_head

        def github(folder, args, input=None, env=None):
            if args[:2] != ("pr", "view"):
                return run_gh(folder, args, input, env)
            self.git("update-ref", "refs/pull/7/head", self.public(), cwd=self.tmp / "public.git")
            return json.dumps({"headRefName": "env-9-thing", "state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE",
                               "headRefOid": self.public(), "baseRefName": "main",
                               "statusCheckRollup": [{"name": "a", "status": "COMPLETED", "conclusion": "SUCCESS"}]})

        def late(*a):
            check_head(*a)
            self.git("config", "remote.origin.pushurl", str(self.tmp / "other.git"))
        self.main = ship.main
        with mock.patch.object(publish.github, "run_gh", github), mock.patch.object(publish, "check_head", late), \
                mock.patch.object(ship, "terminal", return_value=True), \
                mock.patch("builtins.input", return_value="env-9-thing"):
            code, out = self.run_("env-9-thing")
        self.assertEqual((code, self.public("main")), (5, self.root), out)
        self.assertNotIn("NOT KNOWN", out)
        self.assertIn("nothing pushed", out)
        self.assertEqual(out.splitlines()[-1], "not merged: env-9-thing is published, and this run pushed nothing "
                                               "to main")

    def test_a_failed_public_push_shows_no_token(self):
        self.hook("#!/bin/sh\nprintf '! [made up] %s\\033[2K\\n' \"$GH_TOKEN\" >&2\nexit 1\n")
        code, out = self.item()  # `run_` looks for the token
        self.assertEqual(code, 5, out)
        self.assertIn("! [made up] (token)\\x1b[2K", out)

    def test_a_failed_gh_shows_no_token(self):
        with contextlib.redirect_stdout(io.StringIO()):
            door = publish.Door(OWNER, f"{OWNER}/x")
        with mock.patch.object(publish.github, "run_gh", side_effect=publish.github.GhFailed(5, f"bad {TOKEN}\x1b")), \
                self.assertRaises(publish.github.GhFailed) as stop:
            door.gh("api", "user")
        self.assertEqual((stop.exception.code, str(stop.exception)), (5, "bad (token)\\x1b"))

    def test_a_token_over_the_end_of_what_is_shown(self):
        token = "made-up-0123456789-abcdefghij-klmnop"
        self.assertEqual(len(token), 36)
        for name in ("gh", "security"):
            file = self.tmp / "bin" / name
            text = file.read_text(encoding="utf-8").replace(TOKEN, token)
            file.write_text(text.replace('sys.exit("HTTP 500")', 'sys.exit("x" * 170 + " " + token + " y" * 200)'),
                            encoding="utf-8")
        self.state(pr_fails=True)
        code, out = self.run_("comment", "7", self.body)
        self.assertEqual(code, 5, out)
        self.assertNotIn(token[:4], out)
        self.assertIn("x (token) y", out)
        self.assertEqual(len(out), len("gh pr comment failed: ") + 200 + 1)  # it is still cut

    def test_the_forms_of_a_token(self):
        token = "made+up/token=of nobody~at all"
        for text in (token, publish.quote(token, safe=""), publish.quote(token, safe="").lower()):
            self.assertEqual(publish.hide(f"a {text} b", token), "a (token) b")
        for before in ("", "x", "xy", "xyz:"):
            for encode in (base64.b64encode, base64.urlsafe_b64encode):
                said = publish.hide(encode(f"{before}{token}:end".encode()).decode(), token)
                self.assertIn("(token)", said)
                self.assertLess(len(said), len("(token)") + 16)

    def test_a_public_branch_named_private(self):
        for argv in (["--no-merge", "private"], ["--", "private"]):
            with mock.patch.object(ship, "ship", return_value=0) as public:
                self.assertEqual(ship.main(argv), 0)
            self.assertEqual(public.call_args.args[0].branch, "private")


if __name__ == "__main__":
    unittest.main()
