"""tools.emu's parsing and rule building, on hand-written adb output (no emulator needed), and where the machine's
tools are found: `emu.adb_path`, scripts/setup_machine.sh and scripts/rea_mcp.sh (ENV-7), under a temporary HOME."""
import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import emu

V4_ON = """-P OUTPUT ACCEPT
-A OUTPUT -p tcp -m tcp --dport 853 -j REJECT --reject-with icmp-port-unreachable
-A OUTPUT -p tcp -m tcp --dport 53 -j REJECT --reject-with icmp-port-unreachable
-A OUTPUT -p udp -m udp --dport 853 -j REJECT --reject-with icmp-port-unreachable
-A OUTPUT -p udp -m udp --dport 53 -j REJECT --reject-with icmp-port-unreachable
-A OUTPUT -m owner --uid-owner 10038 -j AFK_ISO
-A OUTPUT -j oem_out
"""
CHAIN4 = ("-N AFK_ISO\n-A AFK_ISO -o lo -j RETURN\n-A AFK_ISO -d 10.0.2.2/32 -j RETURN\n"
          "-A AFK_ISO -p tcp -j REJECT --reject-with tcp-reset\n"
          "-A AFK_ISO -j REJECT --reject-with icmp-port-unreachable\n")
CHAIN6 = "-N AFK_ISO\n-A AFK_ISO -o lo -j RETURN\n-A AFK_ISO -j REJECT --reject-with icmp6-port-unreachable\n"
OFF = "-P OUTPUT ACCEPT\n-A OUTPUT -j oem_out\n-A OUTPUT -j fw_OUTPUT\n"


class Emu(unittest.TestCase):
    def test_dumpsys(self):
        text = "    userId=10038\n    versionCode=10899 minSdk=24 targetSdk=36\n    versionName=1.8.22\n"
        self.assertEqual(emu.parse_uid(text), 10038)
        self.assertEqual(emu.parse_version(text), ("1.8.22", 10899))
        self.assertIsNone(emu.parse_uid("Unable to find package"))

    def test_is_isolated_needs_both_families_dns_and_a_rejecting_chain(self):
        self.assertTrue(emu.is_isolated(V4_ON, V4_ON, 10038, CHAIN4, CHAIN6))
        self.assertFalse(emu.is_isolated(V4_ON, OFF, 10038, CHAIN4, CHAIN6))
        self.assertFalse(emu.is_isolated(V4_ON, V4_ON, 10039, CHAIN4, CHAIN6))
        no_dns = "\n".join(l for l in V4_ON.splitlines() if "--dport 53 " not in l)
        self.assertFalse(emu.is_isolated(no_dns, V4_ON, 10038, CHAIN4, CHAIN6))
        # jump present but the chain is empty, lets more through, or does not end in REJECT
        self.assertFalse(emu.is_isolated(V4_ON, V4_ON, 10038, "-N AFK_ISO\n", CHAIN6))
        wide = CHAIN4.replace("-A AFK_ISO -j REJECT", "-A AFK_ISO -d 0.0.0.0/0 -j RETURN\n-A AFK_ISO -j REJECT")
        self.assertFalse(emu.is_isolated(V4_ON, V4_ON, 10038, wide, CHAIN6))
        self.assertFalse(emu.is_isolated(V4_ON, V4_ON, 10038, CHAIN4.rsplit("\n", 2)[0], CHAIN6))
        # a LOG rule before the REJECT is fine
        logged = CHAIN4.replace("-A AFK_ISO -j REJECT", '-A AFK_ISO -j LOG --log-prefix "x "\n-A AFK_ISO -j REJECT')
        self.assertTrue(emu.is_isolated(V4_ON, V4_ON, 10038, logged, CHAIN6))
        # an ACCEPT ahead of the jump defeats it
        late = V4_ON.replace("-P OUTPUT ACCEPT\n", "-P OUTPUT ACCEPT\n-A OUTPUT -j ACCEPT\n")
        self.assertFalse(emu.is_isolated(late, V4_ON, 10038, CHAIN4, CHAIN6))

    def test_pull_pack_says_to_decode_into_a_folder_of_its_own(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out), \
                mock.patch.object(emu, "connect"), mock.patch.object(emu, "adb"), \
                mock.patch.object(emu, "sh", return_value="igame_patch_123.kv other"), \
                mock.patch.object(emu, "work_dir", lambda sub: Path(tmp) / sub):
            self.assertEqual(emu.cmd_pull_pack(None), 0)
        self.assertIn("/hotupdate-123 --out <WORK>/packscope/123/igame`", out.getvalue())

    def test_safe_name(self):
        self.assertEqual(emu.safe_name("session-1.a_b"), "session-1.a_b")
        for bad in ("../x", "/tmp/x", "a/b", ".hidden", "a..b", ""):
            with self.assertRaises(SystemExit):
                emu.safe_name(bad)

    def test_isolate_commands(self):
        on = emu.isolate_commands(10038, True)
        self.assertIn("iptables -A AFK_ISO -d 10.0.2.2 -j RETURN", on)
        self.assertFalse(any("ip6tables" in c and "10.0.2.2" in c for c in on))
        # the final rule of each chain rejects; the jump goes first in OUTPUT and is added only once
        self.assertIn("iptables -A AFK_ISO -j REJECT", on)
        self.assertIn("ip6tables -A AFK_ISO -j REJECT", on)
        self.assertIn("iptables -C OUTPUT -m owner --uid-owner 10038 -j AFK_ISO 2>/dev/null || "
                      "iptables -I OUTPUT 1 -m owner --uid-owner 10038 -j AFK_ISO", on)
        off = emu.isolate_commands(10038, False)
        self.assertIn("while iptables -D OUTPUT -m owner --uid-owner 10038 -j AFK_ISO 2>/dev/null; do :; done", off)
        self.assertEqual(sum("--dport" in c for c in off), 8)  # 2 protocols x 2 ports x 2 families

    def test_reject_count(self):
        listing = ("Chain AFK_ISO (1 references)\n    pkts      bytes target     prot opt in     out     source  dest\n"
                   "       0        0 RETURN     all  --  *      lo      0.0.0.0/0 0.0.0.0/0\n"
                   "      20     1200 REJECT     all  --  *      *       0.0.0.0/0 0.0.0.0/0\n")
        self.assertEqual(emu.reject_count(listing), 20)
        self.assertIsNone(emu.reject_count(""))

    def test_outside_connections(self):
        head = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
        rows = [
            "   0: 0F02000A:D384 0202000A:4E20 01 00000000:00000000 00:00000000 00000000 10038 0 1",  # to 10.0.2.2
            "   1: 0100007F:1F90 0100007F:D000 01 00000000:00000000 00:00000000 00000000 10038 0 2",  # loopback
            "   2: 00000000:1F90 00000000:0000 0A 00000000:00000000 00:00000000 00000000 10038 0 3",  # listening
            "   3: 0F02000A:D385 01010101:01BB 01 00000000:00000000 00:00000000 00000000 10038 0 4",  # 1.1.1.1:443
            "   4: 0F02000A:D386 01010101:01BB 01 00000000:00000000 00:00000000 00000000 10050 0 5",  # other uid
            "   5: 0000000000000000FFFF00000F02000A:D387 0000000000000000FFFF00000202000A:4E20 01 0:0 00:0 0 10038 0 6",
            "   6: 00000000000000000000000001000000:D388 00000000000000000000000001000000:1F90 01 0:0 00:0 0 10038 0 7",
        ]  # 5: ::ffff:10.0.2.2, 6: ::1
        self.assertEqual(emu.outside_connections(head + "\n".join(rows), 10038), ["01010101:01BB"])


class Redirect(unittest.TestCase):
    def test_targets_from_the_config(self):
        cfg = {"host": {"gate": ["g1.example:10000", "1.2.3.4:80"], "aoi": ["5.6.7.8:10000", "a1.example:10000"]}}
        self.assertEqual(emu.redirect_targets(cfg), (["a1.example", "g1.example"], [80, 10000]))

    def test_commands_send_every_port_to_one_server_port(self):
        on = emu.redirect_commands(10038, ["g1.example"], [80, 10000], True, server_port=10000)
        self.assertTrue(any("--dport 80 -m owner --uid-owner 10038 -j DNAT --to-destination 10.0.2.2:10000" in c
                            for c in on))
        self.assertTrue(any("cp /system/etc/hosts /data/local/tmp/gamelab-hosts.orig" in c for c in on))
        self.assertIn("10.0.2.2 g1.example  # gamelab-offline", on[-1])
        off = emu.redirect_commands(10038, ["g1.example"], [80, 10000], False)
        self.assertTrue(off[-1].startswith("test -f /data/local/tmp/gamelab-hosts.orig && cp"))
        # off removes every DNAT rule of the UID, not one rebuilt from the default port
        self.assertIn("grep -- '--uid-owner 10038 -j DNAT'", off[0])
        self.assertNotIn("10.0.2.2:", off[0])

    def test_tcp_reset_is_part_of_isolation(self):
        on = emu.isolate_commands(10038, True)
        self.assertIn("iptables -A AFK_ISO -p tcp -j REJECT --reject-with tcp-reset", on)
        self.assertLess(on.index("iptables -A AFK_ISO -p tcp -j REJECT --reject-with tcp-reset"),
                        on.index("iptables -A AFK_ISO -j REJECT"))


class Input(unittest.TestCase):
    def test_input_args(self):
        self.assertEqual(emu.input_args("tap", ["865", "1305"]), ["tap", "865", "1305"])
        self.assertEqual(emu.input_args("swipe", ["1", "2", "3", "4", "300"]), ["swipe", "1", "2", "3", "4", "300"])
        self.assertEqual(emu.input_args("key", ["back"]), ["keyevent", "KEYCODE_BACK"])
        for cmd, bad in (("tap", ["1"]), ("tap", ["1", "2;rm"]), ("key", ["BACK; reboot"]), ("swipe", ["1"] * 3)):
            with self.assertRaises(ValueError):
                emu.input_args(cmd, bad)


TWO = {"acct1": {"serial": "127.0.0.1:16384"}, "acct2": {"serial": "127.0.0.1:16416"}}


class EmuAccounts(unittest.TestCase):
    """ENV-2 step 8: the serial of an account. Nothing here touches adb or an emulator."""

    def test_two_serials_and_no_env_refuse_naming_both_accounts(self):
        why = emu.serial_refusal(TWO, {})
        self.assertIn("acct1, acct2", why)
        self.assertIn("GAMELAB_ADB_SERIAL", why)

    def test_env_set_one_serial_or_none_do_not_refuse(self):
        self.assertIsNone(emu.serial_refusal(TWO, {"GAMELAB_ADB_SERIAL": "127.0.0.1:16416"}))
        self.assertIsNone(emu.serial_refusal({"acct1": {"serial": "127.0.0.1:16384"}, "acct2": {}}, {}))
        self.assertIsNone(emu.serial_refusal({}, {}))  # no registry: VM 0 as today

    def test_every_command_exits_2_and_import_never_exits(self):
        err = io.StringIO()
        with mock.patch.object(emu, "serial_refusal", return_value="two serials"), \
                mock.patch.object(emu, "cmd_status") as status, contextlib.redirect_stderr(err):
            self.assertEqual(emu.main(["status"]), 2)
            self.assertEqual(emu.main(["stop"]), 2)
        status.assert_not_called()
        self.assertIn("two serials", err.getvalue())

    def test_import_never_exits(self):
        import subprocess
        import sys
        r = subprocess.run([sys.executable, "-c", "import tools.emu"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_serial_with_no_account_is_used_as_given(self):
        self.assertIsNone(emu.account_of_serial("127.0.0.1:9999", TWO))
        self.assertEqual(emu.account_of_serial("127.0.0.1:16416", TWO), "acct2")

    def test_status_names_the_account_of_the_serial(self):
        out = io.StringIO()
        fake_sh = lambda c, check=False: "uid=0 root" if c == "id" else "12\n" if "getprop" in c else ""
        with mock.patch.object(emu, "connect"), mock.patch.object(emu, "game_uid", return_value=1), \
                mock.patch.object(emu, "sh", fake_sh), mock.patch.object(emu, "SERIAL", "127.0.0.1:16416"), \
                mock.patch("gamelab.accounts.settings", return_value=TWO), \
                mock.patch.object(emu, "isolated", return_value=False), contextlib.redirect_stdout(out):
            emu.cmd_status(None)
        self.assertIn("account: acct2", out.getvalue())


class AdbPath(unittest.TestCase):
    """The variable, ~/Applications, /Applications, PATH, exit (ENV-7); the candidates are temporary files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.system = Path(tmp.name) / "home", Path(tmp.name) / "system"
        self.home.touch(), self.system.touch()
        self.enterContext(mock.patch.object(emu, "MUMU_ADBS", (str(self.home), str(self.system))))
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("GAMELAB_ADB", None)

    def test_order(self):
        with mock.patch.dict(os.environ, {"GAMELAB_ADB": "/x/adb"}):
            self.assertEqual(emu.adb_path(), "/x/adb")
        with mock.patch.object(emu.shutil, "which", return_value="/path/adb"):
            self.assertEqual(emu.adb_path(), str(self.home))
            self.home.unlink()
            self.assertEqual(emu.adb_path(), str(self.system))
            self.system.unlink()
            self.assertEqual(emu.adb_path(), "/path/adb")
        with mock.patch.object(emu.shutil, "which", return_value=None), \
                self.assertRaisesRegex(SystemExit, "^no adb: set GAMELAB_ADB$"):
            emu.adb_path()

    def test_candidates_are_the_two_applications_folders(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("emu_fresh", emu.__file__)
        fresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fresh)
        inner = "MuMuPlayer.app/Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools/adb"
        self.assertEqual(fresh.MUMU_ADBS, (str(Path.home() / "Applications" / inner),
                                           str(Path("/Applications") / inner)))
        self.assertIn(fresh.MUMU_ADB, fresh.MUMU_ADBS)  # tools.accounts reads one path


def executable(path, text="#!/bin/sh\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(0o755)


@unittest.skipUnless(os.name == "posix" and shutil.which("sh") and shutil.which("git"), "needs sh and git")
class MachineScripts(unittest.TestCase):
    """The two scripts on copies in a temporary checkout, with a temporary HOME, a made-up tools drive, and stand-ins
    for `uname` (so that a Linux runner tests them too) and `uv` (which only records that it was called)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home, self.repo, self.bin = self.tmp / "home", self.tmp / "repo", self.tmp / "fakebin"
        self.tools, self.apps = self.tmp / "drive" / "Tools", self.tmp / "drive" / "Applications"
        self.home.mkdir()
        shutil.copytree(Path(emu.__file__).resolve().parent.parent / "scripts", self.repo / "scripts",
                        ignore=lambda d, names: [n for n in names if n not in ("setup_machine.sh", "rea_mcp.sh")])
        executable(self.bin / "uname", '#!/bin/sh\n[ "$1" = -m ] && echo arm64 || echo Darwin\n')
        executable(self.bin / "uv", f'#!/bin/sh\necho "$*" >> "{self.tmp}/uv.calls"\n')
        for f in ("node-v22.1.0-darwin-arm64/bin/node", "ghidra/ghidra_12.1.4_PUBLIC/support/analyzeHeadless",
                  "java/jdk-25.jdk/Contents/Home/bin/java", "bin/gh"):
            executable(self.tools / f)
        (self.tools / "npm-cache").mkdir()
        (self.tools / "claude-memory").mkdir()
        for app in ("MuMuPlayer.app", "AdbAutoPlayer.app"):
            (self.apps / app).mkdir(parents=True)
        self.git("init", "-q")

    def env(self, **more):
        return {"HOME": str(self.home), "PATH": f"{self.bin}:{os.environ['PATH']}", "GIT_CONFIG_NOSYSTEM": "1", **more}

    def git(self, *args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env(), check=True, capture_output=True)

    def run_script(self, name, *args, repo=None, **more):
        repo = repo or self.repo
        return subprocess.run(["sh", str(repo / "scripts" / name), *map(str, args)], cwd=repo,
                              env=self.env(**{k: str(v) for k, v in more.items()}),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

    def setup(self, *args, **more):
        return self.run_script("setup_machine.sh", *args, **more)

    def tree(self):
        return sorted((str(p.relative_to(self.tmp)), os.readlink(p) if p.is_symlink() else "")
                      for p in self.tmp.rglob("*"))

    def linker(self):
        executable(self.apps / "Link Portable Apps.command", f'#!/bin/sh\ntouch "{self.tmp}/linker.ran"\n')

    def test_setup_without_a_tools_folder_prints_the_usage(self):
        for args in ((), ("--print",), ("--what",), (self.tools, self.tools)):
            r = self.setup(*args)
            self.assertEqual((r.returncode, r.stdout), (1, ""), args)
            self.assertTrue(r.stderr.startswith("usage: sh scripts/setup_machine.sh"), r.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_setup_argument_that_is_not_a_folder(self):
        r = self.setup(self.tmp / "none")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("none not found", r.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_setup_twice(self):
        first = self.setup(self.tools)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("\nDone.\n", first.stdout)
        for name, target in ((".local/gamelab-tools", self.tools), ("ghidra", self.tools / "ghidra"),
                             ("Applications/MuMuPlayer.app", self.apps / "MuMuPlayer.app"),
                             ("Applications/AdbAutoPlayer.app", self.apps / "AdbAutoPlayer.app")):
            self.assertEqual(os.readlink(self.home / name), str(target))
        before = self.tree()
        second = self.setup()  # no argument: the link of the first run names the folder
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("\nNothing changed.\n", second.stdout)
        self.assertEqual(self.tree(), before)

    def test_setup_argument_before_variable_before_link(self):
        other = self.tmp / "other"
        other.mkdir()
        self.assertIn(f"tools from {self.tools}\n", self.setup("--print", self.tools, GAMELAB_TOOLS_DIR=other).stdout)
        (self.home / ".local").mkdir()
        (self.home / ".local/gamelab-tools").symlink_to(other)
        self.assertIn(f"tools from {self.tools}\n", self.setup("--print", GAMELAB_TOOLS_DIR=self.tools).stdout)
        self.assertIn(f"tools from {other}\n", self.setup("--print").stdout)

    def test_setup_apps_folder_variable(self):
        apps = self.tmp / "myapps"
        (apps / "MuMuPlayer.app").mkdir(parents=True)
        out = self.setup("--print", self.tools, GAMELAB_APPS_DIR=apps).stdout
        self.assertIn(f"MuMuPlayer.app -> {apps}/MuMuPlayer.app\n", out)

    def test_setup_keeps_a_real_app(self):
        app = self.home / "Applications" / "MuMuPlayer.app"
        app.mkdir(parents=True)
        r = self.setup(self.tools)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"kept   {app}", r.stdout)
        self.assertTrue(app.is_dir() and not app.is_symlink())
        self.assertEqual(sorted(p.name for p in app.parent.iterdir()), ["AdbAutoPlayer.app", "MuMuPlayer.app"])

    def test_setup_print_changes_nothing(self):
        self.linker()
        (self.home / "ghidra").mkdir()  # a real folder where a link belongs
        before = self.tree()
        r = self.setup("--print", self.tools)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.tree(), before)  # so neither the linker nor uv ran: each would leave a file
        for line in ("would link  ", "would move  ", "would run   uv sync", "Link Portable Apps.command",
                     "would set   core.hooksPath"):
            self.assertIn(line, r.stdout)
        self.assertIn("nothing was changed", r.stdout)

    def test_setup_memory_link_for_a_main_checkout_only(self):
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x")
        tree = self.tmp / "tree"
        self.git("worktree", "add", "-q", str(tree))
        shutil.copytree(self.repo / "scripts", tree / "scripts")
        self.assertIn(f"/memory -> {self.tools}/claude-memory\n", self.setup("--print", self.tools).stdout)
        r = self.run_script("setup_machine.sh", "--print", self.tools, repo=tree)
        self.assertIn(f"skip   memory of {tree} (a worktree", r.stdout)
        self.assertNotIn("claude-memory", r.stdout)

    def rea(self, **more):
        r = self.run_script("rea_mcp.sh", "--print-env", **more)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_rea_env_with_the_link(self):
        (self.home / ".local").mkdir()
        link = self.home / ".local/gamelab-tools"
        link.symlink_to(self.tools)
        out = self.rea()
        self.assertIn(f"# tools dir: {link} (found)\n", out)
        self.assertIn(f"# node: {link}/node-v22.1.0-darwin-arm64/bin/node (drive)\n", out)
        self.assertIn(f"# java: {link}/java/jdk-25.jdk/Contents/Home (drive)\n", out)
        self.assertIn(f"# ghidra: {link}/ghidra/ghidra_12.1.4_PUBLIC (drive)\n", out)
        self.assertIn(f"npm_config_cache={link}/npm-cache\n", out)

    def test_rea_env_without_the_link(self):
        (self.home / ".local").mkdir()
        (self.home / ".local/node").symlink_to(self.tools / "node-v22.1.0-darwin-arm64")
        (self.home / "ghidra").symlink_to(self.tools / "ghidra")
        out = self.rea()
        self.assertIn("/.local/gamelab-tools (missing)\n", out)
        self.assertIn(f"# node: {self.home}/.local/node/bin/node (local)\n", out)
        self.assertIn(f"# ghidra: {self.home}/ghidra/ghidra_12.1.4_PUBLIC (local)\n", out)
        self.assertIn("(default)\n", out)

    def test_rea_env_variable_wins_over_the_link(self):
        (self.home / ".local").mkdir()
        (self.home / ".local/gamelab-tools").symlink_to(self.tmp)
        out = self.rea(GAMELAB_TOOLS_DIR=self.tools)
        self.assertIn(f"# tools dir: {self.tools} (found)\n", out)
        self.assertIn(f"# node: {self.tools}/node-v22.1.0-darwin-arm64/bin/node (drive)\n", out)


if __name__ == "__main__":
    unittest.main()
