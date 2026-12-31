<#
.SYNOPSIS
Keeps the Linux side (WSL) up: one scheduled task that opens it when Windows starts, holds it open, and opens it
again within about a minute when it ended.

.DESCRIPTION
WSL shuts its machine down when the last program started through wsl.exe ends. The task starts, at Windows start,
    wsl.exe -d DISTRO -u USER --exec /usr/bin/sleep infinity
which never ends. It runs as the Windows user who registers it, with the logon type S4U: whether that user is logged on
or not, and nothing secret is asked for or stored. It has no time limit, starts again after a failure, runs once at a
time, and is not stopped on battery. A second trigger starts it every minute, without an end, to open Linux again after
its wsl.exe ended, however it ended.

Run it in a PowerShell "as administrator", because Windows lets only an administrator register a task at startup. It
touches one task, the one named by -TaskName, and refuses when a task of that name was not made by this script. It changes
no WSL setting.

When a task made by this script exists, it is updated in place: nothing stops the running instance, so Linux stays up.
The instance that runs keeps its old command until it ends.

MEASURED (1 restart of Windows, nobody logged on): the task starts by itself under S4U.
MEASURED (1 incident): Windows does not count an ended wsl.exe as a failure. It ended with result 9, and the task stayed
ended although "restart after a failure" was set. That is why the trigger of every minute exists.
ASSUMED, until a run shows it:
  - the start of every minute brings Linux back, and does nothing while the task runs;
  - while the task runs, "last start" and "last result" of -Status can be those of the start that Windows refused last
    (0x800710E0), not of the instance that runs. After a restart, the exit code of the wsl.exe that ended is gone;
  - an update leaves the instance running and keeps the description, by which this script knows its task: -Status after
    an update shows it (exit code 2 when the description is lost).
scripts/heartbeat.py in Linux shows what really happened.
To start the task by hand, also over SSH:
    schtasks /run /tn gamelab-wsl-stay-up
To keep Linux down, disable or -Remove the task: after "wsl --shutdown" alone it is back within about a minute.

.PARAMETER Distro
The WSL distribution, as "wsl --list" prints it.

.PARAMETER User
The Linux user.

.PARAMETER TaskName
The name of the task.

.PARAMETER Status
Shows the task, its triggers, its next run, its restart settings and its last result. Exit code 1 when
there is none, 3 when Windows does not let us know (an access error, or no task seen without being administrator).

.PARAMETER Remove
Stops and removes the task. Exit code 0 also when there is none, 3 as for -Status.

.PARAMETER DryRun
Prints what would be done and changes nothing.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File windows_startup.ps1 -Distro DISTRO -User USER -DryRun

.EXAMPLE
powershell -ExecutionPolicy Bypass -File windows_startup.ps1 -Status
#>
[CmdletBinding(DefaultParameterSetName = 'Register')]
param(
    [Parameter(ParameterSetName = 'Register', Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9_][A-Za-z0-9_.-]*$')]
    [string]$Distro,

    [Parameter(ParameterSetName = 'Register', Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9_][A-Za-z0-9_.-]*$')]
    [string]$User,

    [ValidatePattern('^[A-Za-z0-9_][A-Za-z0-9_.-]*$')]
    [string]$TaskName = 'gamelab-wsl-stay-up',

    [Parameter(ParameterSetName = 'Status', Mandatory = $true)]
    [switch]$Status,

    [Parameter(ParameterSetName = 'Remove', Mandatory = $true)]
    [switch]$Remove,

    [Parameter(ParameterSetName = 'Register')]
    [Parameter(ParameterSetName = 'Remove')]
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$Mark = 'Made by scripts/windows_startup.ps1: holds WSL open'

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$elevated = ([Security.Principal.WindowsPrincipal]$identity).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)

$found = $null
try {
    $found = Get-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction Stop
} catch {
    if ($_.CategoryInfo.Category -ne 'ObjectNotFound') {
        Write-Output "cannot read the task ${TaskName}: $($_.Exception.Message)"
        exit 3
    }
}
if ($found -and $found.Description -ne $Mark) {
    Write-Output "refused: the task $TaskName was not made by this script"
    exit 2
}

function Format-Trigger($trigger) {
    $kind = $trigger.CimClass.CimClassName -replace '^MSFT_Task', ''
    if (-not $trigger.Repetition.Interval) { return "$kind, no repetition" }
    $length = if ($trigger.Repetition.Duration) { $trigger.Repetition.Duration } else { 'without an end' }
    "$kind, from $($trigger.StartBoundary), every $($trigger.Repetition.Interval), $length"
}

if ($Status) {
    if (-not $found) {
        if (-not $elevated) {
            Write-Output "no task $TaskName to be seen, but Windows may hide it: ask again as administrator"
            exit 3
        }
        Write-Output "no task $TaskName"
        exit 1
    }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName -TaskPath '\'
    Write-Output "task:        $TaskName"
    Write-Output "state:       $($found.State)"
    Write-Output "runs:        $($found.Actions[0].Execute) $($found.Actions[0].Arguments)"
    Write-Output "as:          $($found.Principal.UserId), logon type $($found.Principal.LogonType)"
    $found.Triggers | ForEach-Object { Write-Output "trigger:     $(Format-Trigger $_)" }
    Write-Output "restarts:    $($found.Settings.RestartCount), every $($found.Settings.RestartInterval)"
    Write-Output "next run:    $($info.NextRunTime)"
    Write-Output "last start:  $($info.LastRunTime)"
    Write-Output ('last result: 0x{0:X}' -f $info.LastTaskResult)
    exit 0
}

if ($Remove) {
    if (-not $found) {
        if (-not $elevated) {
            Write-Output "no task $TaskName to be seen, but Windows may hide it: ask again as administrator"
            exit 3
        }
        Write-Output "no task $TaskName"
        exit 0
    }
    if ($DryRun) {
        Write-Output "would stop and remove the task $TaskName"
        exit 0
    }
    # disabled first, or the trigger of every minute could start it between the stop and the removal
    Disable-ScheduledTask -TaskName $TaskName -TaskPath '\' -ErrorAction Stop | Out-Null
    Stop-ScheduledTask -TaskName $TaskName -TaskPath '\'
    Unregister-ScheduledTask -TaskName $TaskName -TaskPath '\' -Confirm:$false -ErrorAction Stop
    Write-Output "removed the task $TaskName"
    exit 0
}

$wsl = Join-Path $env:SystemRoot 'System32\wsl.exe'
$wslArguments = "-d $Distro -u $User --exec /usr/bin/sleep infinity"
$account = $identity.Name

$definition = @{
    Action      = New-ScheduledTaskAction -Execute $wsl -Argument $wslArguments
    Trigger     = @(
        (New-ScheduledTaskTrigger -AtStartup),
        (New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 1))
    )
    Principal   = New-ScheduledTaskPrincipal -UserId $account -LogonType S4U -RunLevel Limited
    Settings    = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Description = $Mark
}

if ($DryRun) {
    $verb = if ($found) { 'update in place' } else { 'register' }
    Write-Output "would $verb the task $TaskName (nothing is changed):"
    $definition.Trigger | ForEach-Object { Write-Output "trigger: $(Format-Trigger $_)" }
    foreach ($part in 'Action', 'Trigger', 'Principal', 'Settings') {
        Write-Output "[$part]"
        $definition[$part] | Format-List -Property * | Out-String | Write-Output
    }
    exit 0
}

if ($found) {
    # Set-ScheduledTask has no parameter for the description; that it keeps the text is ASSUMED (see the top)
    $definition.Remove('Description')
    Set-ScheduledTask -TaskName $TaskName -TaskPath '\' @definition -ErrorAction Stop | Out-Null
    Write-Output "updated the task $TaskName in place; what runs goes on"
    exit 0
}
Register-ScheduledTask -TaskName $TaskName -TaskPath '\' @definition -ErrorAction Stop | Out-Null
Write-Output "registered the task $TaskName. It starts with Windows; to start it now: schtasks /run /tn $TaskName"
exit 0
