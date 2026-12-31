"""scripts/windows_startup.ps1: what its text promises, and that PowerShell can read it. Nothing here registers a task."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "windows_startup.ps1"
CHANGES = r"\b(?:Register|Unregister|Start|Stop|Set|Enable|Disable)-ScheduledTask\b|(?i:\bschtasks|\bInvoke-)"


class Startup(unittest.TestCase):
    def setUp(self):
        self.text = SCRIPT.read_text(encoding="ascii")  # Windows PowerShell 5.1 reads a file without a mark as ANSI
        self.code = re.sub(r"(?m)^\s*#[^>\n]*$", "", re.sub(r"(?s)<#.*?#>", "", self.text))
        # without what stands in quotes: the brackets and words left are the program's own
        self.bare = re.sub(r"'[^'\n]*'|\"[^\"\n]*\"", "''", self.code)

    def block(self, head, after=0):
        """(the text between the braces that follow `head`, where it ends) in `bare`."""
        at = self.bare.index("{", self.bare.index(head, after) + len(head))
        depth = 0
        for i in range(at, len(self.bare)):
            depth += {"{": 1, "}": -1}.get(self.bare[i], 0)
            if not depth:
                return self.bare[at + 1:i], i
        self.fail(f"no end of the block of {head}")

    def test_the_brackets_are_balanced(self):
        opened = []
        for c in self.bare:
            if c in "({[":
                opened.append(c)
            elif c in ")}]":
                self.assertTrue(opened and opened.pop() + c in ("()", "{}", "[]"), "a bracket closes nothing")
        self.assertEqual(opened, [])

    def test_it_runs_logged_on_or_not_without_a_password(self):
        self.assertRegex(self.code, r"-LogonType\s+S4U\b")
        self.assertNotRegex(self.code, r"(?i)password|credential|securestring")

    def test_no_highest_run_level(self):
        self.assertRegex(self.code, r"-RunLevel\s+Limited\b")
        self.assertNotRegex(self.code, r"(?i)highest|runas")

    def test_no_name_is_stored(self):
        params = re.search(r"param\s*\((.*?)\n\)", self.code, re.S).group(1)
        for name in ("Distro", "User"):
            self.assertRegex(params, rf"\[string\]\s*\${name}\s*(,|$)", f"{name} has a stored value")
        self.assertNotRegex(self.text, r"(?i)ubuntu|debian|C:\\Users\\|/home/|\b[\w.-]+@[\w.-]+\b")

    def test_the_definition(self):
        for want in (r"-AtStartup\b", r"-ExecutionTimeLimit\s+\(\[TimeSpan\]::Zero\)", r"-RestartCount\b",
                     r"-RestartInterval\b", r"-MultipleInstances\s+IgnoreNew\b", r"-AllowStartIfOnBatteries\b",
                     r"-DontStopIfGoingOnBatteries\b", r"--exec /usr/bin/sleep infinity"):
            self.assertRegex(self.code, want)

    def test_it_starts_again_every_minute_without_an_end(self):
        triggers = re.search(r"(?ms)^    Trigger\s*= @\((.*?)^    \)", self.code)
        self.assertTrue(triggers, "the definition holds one trigger, not a list")
        boot, again = (line.strip() for line in triggers.group(1).strip().splitlines())
        self.assertRegex(boot, r"^\(New-ScheduledTaskTrigger -AtStartup\),$")
        self.assertRegex(again, r"^\(New-ScheduledTaskTrigger -Once -At \(Get-Date\)\.Date "
                                r"-RepetitionInterval \(New-TimeSpan -Minutes 1\)\)$")
        self.assertNotRegex(self.code, r"-RepetitionDuration|EndBoundary\s*=")  # no duration: no end

    def test_a_task_of_this_script_is_updated_in_place(self):
        update, end = self.block("if ($found)", self.block("if ($DryRun)", self.block("if ($Remove)")[1])[1])
        self.assertIn("Set-ScheduledTask -TaskName $TaskName -TaskPath '' @definition", update)
        self.assertIn("$definition.Remove('')", update)  # Set-ScheduledTask takes no -Description
        self.assertRegex(update, r"exit 0\s*$")
        self.assertNotRegex(update, r"\b(?:Stop|Unregister|Register|Disable|Start)-ScheduledTask\b")
        self.assertGreater(self.bare.index("Register-ScheduledTask", end), end)
        remove, _ = self.block("if ($Remove)")  # nothing outside -Remove stops or unregisters
        self.assertEqual(len(re.findall(r"\b(?:Stop|Unregister)-ScheduledTask\b", self.bare)),
                         len(re.findall(r"\b(?:Stop|Unregister)-ScheduledTask\b", remove)))

    def test_status_shows_what_a_proof_needs(self):
        body = self.code[self.code.index("if ($Status)"):self.code.index("if ($Remove)")]
        for want in (r"\$found\.Triggers", r"\$info\.NextRunTime", r"\$found\.Settings\.RestartCount",
                     r"\$found\.Settings\.RestartInterval"):
            self.assertRegex(body, want)
        shown = re.search(r"(?ms)^function Format-Trigger.*?^\}", self.code)
        self.assertTrue(shown)
        for want in (r"\.StartBoundary", r"\.Repetition\.Interval", r"\.Repetition\.Duration"):
            self.assertRegex(shown.group(), want)
        self.assertEqual(len(re.findall(r"Format-Trigger \$_", self.code)), 2)  # -Status and -DryRun

    def test_only_its_own_task_and_no_wsl_setting(self):
        self.assertNotRegex(self.code, r"(?i)wslconfig|--shutdown|--terminate|Set-Content|Out-File")
        calls = re.findall(r"\b(?:Register|Unregister|Get|Set|Start|Stop|Enable|Disable)-ScheduledTask(?:Info)?\b.*", self.code)
        self.assertGreaterEqual(len(calls), 5)
        for call in calls:
            self.assertRegex(call, r"-TaskName \$TaskName -TaskPath '\\'")
            if re.match(r"Register|Unregister|Set|Disable", call):  # a refused change never prints success
                self.assertRegex(call, r" -ErrorAction Stop\b")
        self.assertNotRegex(self.code, r"Register-ScheduledTask\b.*-Force")

    def test_a_task_it_did_not_make_is_refused_before_anything_changes(self):
        self.assertRegex(self.bare, r"Description\s*= \$Mark")
        body, end = self.block("if ($found -and $found.Description -ne $Mark)")
        self.assertRegex(body, r"exit 2\s*$")
        self.assertIn("not made by this script", self.code)
        self.assertGreater(re.search(CHANGES, self.bare).start(), end)

    def test_a_dry_run_changes_nothing(self):
        remove, after = self.block("if ($Remove)")
        dry = re.search(r"if \(\$DryRun\) \{[^{}]*exit 0\s*\}", remove)
        self.assertTrue(dry)
        self.assertGreater(re.search(CHANGES, remove).start(), dry.end())
        body, end = self.block("if ($DryRun)", after)
        self.assertRegex(body, r"exit 0\s*$")
        self.assertNotRegex(body, CHANGES)
        self.assertEqual([m.start() > end for m in re.finditer(r"\bRegister-ScheduledTask\b", self.bare)], [True])

    def test_remove_takes_one_task_away(self):
        remove, _ = self.block("if ($Remove)")
        self.assertEqual(len(re.findall(r"\bUnregister-ScheduledTask\b", self.bare)), 1)
        self.assertIn("Unregister-ScheduledTask -TaskName $TaskName -TaskPath '' -Confirm:$false", remove)
        # disabled first: the trigger of every minute cannot start it between the stop and the removal
        self.assertEqual(re.findall(r"\b(\w+)-ScheduledTask\b", remove), ["Disable", "Stop", "Unregister"])
        self.assertEqual(len(re.findall(r"\$TaskName\s*=", self.bare)), 1)  # the parameter, and never another name
        self.assertRegex(self.code, r"ValidatePattern\('\^\[A-Za-z0-9_\]\[A-Za-z0-9_\.-\]\*\$'\)\]\s*\[string\]\$TaskName")

    def test_status_tells_an_access_error_from_no_task(self):
        self.assertNotRegex(self.code, r"Get-ScheduledTask\b.*SilentlyContinue")
        body, _ = self.block("catch")
        self.assertRegex(body, r"if \(\$_\.CategoryInfo\.Category -ne ''\) \{[^{}]*exit 3\s*\}")
        self.assertIn("-ne 'ObjectNotFound'", self.code)
        none, _ = self.block("if (-not $found)", self.bare.index("if ($Status)"))
        self.assertRegex(none, r"(?s)if \(-not \$elevated\) \{[^{}]*exit 3\s*\}.*exit 1\s*$")  # Windows may hide a task

    def test_remove_tells_an_access_error_from_no_task(self):
        remove, _ = self.block("if ($Remove)")
        none, _ = self.block("if (-not $found)", self.bare.index("if ($Remove)"))
        self.assertIn(none, remove)
        self.assertRegex(none, r"(?s)if \(-not \$elevated\) \{[^{}]*exit 3\s*\}.*exit 0\s*$")

    def test_the_help_says_what_was_measured_and_the_way_out(self):
        text = self.text.split("#>")[0]
        self.assertNotIn("UNPROVEN", text)
        self.assertEqual(len(re.findall(r"MEASURED \(1 ", text)), 2)
        self.assertIn("schtasks /run", text)
        assumed = text[text.index("ASSUMED"):text.index("To start the task by hand")]
        for want in ("while the task runs", "last start", "last result", "keeps the description"):
            self.assertIn(want, assumed)
        self.assertNotRegex(text[:text.index("ASSUMED")], r"does\s+nothing")  # nobody measured it

    @unittest.skipUnless(shutil.which("pwsh"), "pwsh is not installed: the script's syntax is not checked here")
    def test_powershell_reads_it(self):
        ask = ("$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile("
               f"'{SCRIPT}', [ref]$null, [ref]$e); $e | ForEach-Object {{ $_.ToString() }}; exit $e.Count")
        p = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", ask], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
