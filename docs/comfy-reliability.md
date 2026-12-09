# Why ComfyUI dies mid-load, and what now stops it

Status: the failure *category* is proven, the individual killer for the 18 Nov runs is
not. This page separates the two, records the one controlled experiment, and says what
would close the gap. Written after the deaths on 17-18 Nov 2026.

The logs and commands below are quoted as they were at the time, when Opsis still ran
ComfyUI on port 8188 and paths pointed at the author's machine. Opsis has since moved to
port 8189 (see the changelog).

## The symptom

A motion job fails with:

```
opsis.comfy.ComfyError: Comfy stopped answering while 5a832b39-a3e5-4fe8-aea5-98fbe17406db
was rendering (<urlopen error [WinError 10061] No connection could be made because the
target machine actively refused it>)
```

and the ComfyUI log of that job stops dead at the model-load step. From
`...\Opsis\projects\faraday-researches\jobs\6245f807.log` (job 6245f807, motion, 9 beats,
started 10:22:42, failed 10:31:46):

```
=== C:\Apps\FaradayFilm\comfy\.venv\Scripts\python.exe main.py --port 8188 --disable-dynamic-vram ===
...
[INFO] Prompt executed in 426.16 seconds          <- beat 1 finished, 10:30:40
[INFO] got prompt                                 <- beat 2 accepted
...
[INFO] Using GGUF to load and assign model weights to device...
                                                  <- nothing. ever again.
```

The same signature - a clean log, no traceback, the port refusing seconds later - is in
`385b09f0` (18 Nov 09:39-09:42), `d73bdd0e` (18 Nov 10:03-10:16) and `080f652b`
(17 Nov 16:05-16:23). `d73bdd0e` and `6245f807` both died on the **second** prompt
of a process that had just rendered a beat successfully: the model had to be reloaded,
and the reload is where the process disappeared.

`ea644c7f` (10:19:57-10:22:18) is a different failure ("worker died mid-job") and is not
counted here.

## What each piece of evidence rules in and out

### Ruled out: a Python exception

A traceback would be in the log. Python's stderr is line-buffered even when redirected to
a file (3.9+), so a `MemoryError`, a `HIP out of memory` from torch, or ComfyUI's own
`SystemExit` would appear. Nothing appears after the GGUF line.

### Ruled out: a crash Windows recorded

`Get-WinEvent -LogName Application` over the fourteen hours to 10:45 on 18 Nov contains
exactly three error-or-warning events (`atieclxx.exe` twice, one DbxSvc warning) and
**no** `Application Error` for `python.exe`.
`C:\ProgramData\Microsoft\Windows\WER\ReportArchive` has `AppCrash_atieclxx.exe`,
`AppCrash_powershell.exe`, `AppCrash_charmap.exe`, `AppCrash_armoredcore6.exe` and
`AppCrash_python.exe` entries - the last ones are all from **2 Nov**, none from this
window. Windows Error Reporting is working on this machine; it simply had nothing to
report for these deaths.

That matters, because a native abort (`hipMalloc` failure, `std::terminate`, `__fastfail`)
*is* reported: it shows up as `BEX64` or `APPCRASH`, and this machine logs those for other
programs on 17 Nov. So: not a crash, terminated.

### Ruled out: a GPU reset (TDR)

`Display driver amdkmdap stopped responding` (event 4101) does not exist in the log at
all. The only GPU events are `LiveKernelEvent` `LKD_0x141_Tdr:6_IMAGE_amdkmdag.sys` at
11-18 07:01:54 and 11-17 17:58-18:07, i.e. around a sleep/resume and an hour *before* the
17 Nov evening deaths - not at any death.

### Ruled out: Windows killing the process for low memory

No `Resource-Exhaustion-Detector` (event 2004) entries. Commit limit is 67.2 GB against
31.2 GB of RAM, pagefile peak 8.5 GB, and free physical memory was 15.3 GB when measured
after the fact. RAM is tight at render time (the log records
`Enabled pinned memory 12763.0` plus a ~10 GB GGUF, on 31.9 GB) but nothing in the event
log says the OS intervened.

### Not the cause, but a real hazard: ephemeral port exhaustion

`System` log, 11-18 10:31:41, five seconds before the job failed:

```
Tcpip 4231  A request to allocate an ephemeral port number from the global TCP port
            space has failed due to all such ports being in use.
```

The same alert appears at 11-17 19:01:38 and 09:41:13, and 16 Nov 08:16:25. At the time of
writing there were **17,585 sockets in TIME_WAIT**, 13,611 of them against
`127.0.0.1:28894`, which is the local `opencode-cli` service, not Opsis. A client that
cannot get an ephemeral port fails with `10049`, and Opsis's polls are frequent enough to
be a candidate for one such call - but the observed error is `10061` (refused = no
listener), so port exhaustion does not explain the observed failures. It is recorded here
because it makes any "did it die or did my connect fail" reasoning unreliable on this box,
and because it is worth fixing separately.

### Ruled out: Opsis's own hotswap, for these particular moments

`Comfy.stop()` is the only code in the tree that kills a process by port, and `hotswap`
calls it for `director`, `continuity`, `keyframes` and `voice` jobs. No such job overlapped
any of the deaths: the job records show only motion jobs in those windows (`35ad12e6`
keyframes ended 10:00:30, `d73bdd0e` motion started 10:03:07). The lone `.claim` file in
the project is `ea644c7f`. So Opsis's own stop path did not do it on 18 Nov.

### Ruled in: a second actor existed, and nothing reaped it

Three `main.py --port 8188` processes were alive at once. How that is possible, and why it
is the real defect:

1. `Comfy.ensure()` asked "is /system_stats answering?". While a copy is importing custom
   nodes it is not listening yet (import takes 10-30 s: `Import times for custom nodes`
   in the log), so the answer was "no".
2. So it spawned another copy. Nothing ever reaped a copy it did not start, so booting
   copies accumulated - three at a time.
3. A copy that finds the port taken exits by itself with code 1 and
   `Port 8188 is already in use on address 127.0.0.1.` (proven below). That copy is
   harmless; the harm is the one that *was* bound and rendering, while a later copy (or a
   human, or a script) treated "no answer yet" as "stale listener".
4. The machine already contains exactly that script:
   `C:\Apps\FaradayFilm\pipeline\night_resume.ps1` starts with
   `# free a stale listener so main.py can bind` and runs `Stop-Process -Force` on
   whatever owns 8188, while `night_guard.ps1` relaunches it every ten minutes if it
   thinks the launcher is gone. On 17 Nov at 07:40 the guard did exactly that
   (`[2026-11-17 07:40:02] launcher not running and job unfinished - restarting`) and a
   second `run_chapter` was pointed at the same ComfyUI.

### Proven by experiment (once, controlled, no render)

Two boots of `C:\Apps\FaradayFilm\comfy\ComfyUI\main.py --port 8188
--disable-dynamic-vram` through the Comfy venv, one kill, VRAM measured around each step:

| step | result |
| --- | --- |
| VRAM before | `free_mb=16153 total_mb=16304` |
| instance A boots | `/system_stats` answers; VRAM still `16153` free (an idle Comfy holds none) |
| instance B on the same port | logs `[ERROR] Port 8188 is already in use on address 127.0.0.1.` and **exits code 1** |
| A killed with `Stop-Process -Force` (the exact command `Comfy.stop()` issues) | **exit code 4294967295**, log ends at `To see the GUI go to: ...` with **no traceback**, no `Application Error` or WER event, next request gets `10054` |
| VRAM after, everything killed | `free_mb=16153`, no `main.py` process left |

The kill fingerprint is *identical* to the real deaths: silent log, refused socket, no
crash record. And the exit code is a signature worth having: `4294967295` is
TerminateProcess (something killed it), `1` is ComfyUI's own "port already in use",
a negative value is an NTSTATUS from a native crash.

## What is still unproven

**Who killed the ComfyUI for 6245f807 and d73bdd0e is not proven.** The evidence proves
the category (terminated from outside, not crashed, not a TDR, not the OS) and that the
machine had a duplicate-instance habit plus a script whose first act is to kill the port
holder, but no record names the caller for those two runs. Process-creation auditing is
off, so there is no 4688 trail:

```
Get-WinEvent -LogName Security -Id 4688  ->  0 events for 18 Nov 10:00-10:40
```

Three things would close it, in increasing order of effort:

1. **Record the exit code** for every start. This is now done - a `4294967295` in the next
   job log is proof of an external kill, and `1` is proof of a port collision.
2. **Keep one log per instance and name its pid** in the job log. Also done; the
   supervisor writes `comfy supervisor: started ComfyUI pid N on port 8188` and, on death,
   the exit code plus the last lines of that instance's log.
3. **Turn on Audit Process Creation** (`auditpol /set /subcategory:"Process Creation"
   /success:enable`) if the kill recurs: 4688 then records the command line of the
   process that ran `Stop-Process`.

## The fix

`opsis/comfy.py` now has a `Supervisor` that every `Comfy` owns. It is built from
injected callables (`processes`, `port_owner`, `kill`, `vram_probe`), so all of it is
tested without a GPU, a server or Windows.

- **Exactly one instance.** `ensure()` adopts the server that answers `/system_stats`
  (recording its pid) and reaps every other `main.py --port 8188` it can see, including
  leftovers it did not start. Nothing is left to accumulate. Its own child is never
  reaped, and a process on another port is never touched.
- **Real readiness.** `Comfy.up()` now requires a `/system_stats` payload with `system` or
  `devices`, not any JSON and not a bare accepting socket. A bound-but-silent leftover is
  therefore not adopted; it is reaped, and if a *non-ComfyUI* program holds the port the
  start fails with a message naming the pid instead of killing a stranger.
- **Preflight.** Before starting, free VRAM is read through the Comfy interpreter (the
  only torch on the box, and a probe that cannot run never blocks a render). Below
  `motion.min_free_mb` (default 10240 MB - a beat reserved 10.06 GB) the start is refused
  with the holder named from the process list, e.g.
  `only 4200 MB of 16304 MB VRAM is free and the storyboard lane (llama-server) pid 900 is
  holding the card`. That lands in the job detail as one line, not a traceback.
- **Death with a reason.** `ensure()` fails at once when the child it started exits,
  instead of waiting out the 180 s timeout; `wait()` checks the handle before each poll
  and reports the exit code with the last log lines; the supervisor appends the same
  sentence to the job log, so the next failure is diagnosable from the job alone.

### No automatic retry, deliberately

A retry is not proven safe or cheap here. The two candidate causes are (a) an external kill
from a second actor on the port, and (b) a native abort during weight assignment. For (a) a
retry re-creates the race that caused it, and the retry would land on a card whose state
nobody has checked; for (b) the reload costs about seven minutes and 10 GB of VRAM plus
12.7 GB of pinned RAM, and repeating it under the same pressure is how the three-instance
pile-up happened. So the job fails loudly with the exit code, and the human decides. If the
exit code turns out to be a TDR-class NTSTATUS on a box with free VRAM, a single retry
would become justifiable - the recorded code is what will show that.
