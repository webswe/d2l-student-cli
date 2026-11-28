# Windows Job Objects for the agent subprocess runner — evaluation

Status: **evaluation only. Nothing is implemented. No code or dependency changes.**

## What exists today

`agent_integration._run_bounded` runs `d2l ... --json` with no shell, closed stdin, discarded
stderr, a stdout byte cap, a finite timeout, and best-effort tree termination
(`taskkill /T /F` on Windows, `killpg` on POSIX). It is not a sandbox. The tested gap: once the
child has exited, a descendant that was re-parented is no longer reachable through the process
tree and may survive; the runner reports a timeout rather than a truncated success.

## Threat model

In scope: a `d2l` executable on `PATH` that (a) is the genuine CLI and spawns no descendants,
or (b) misbehaves through a bug or a hostile `PATH` entry and leaves descendants running.
Goals: bounded wall time, bounded output, no orphan processes after a timeout.

Out of scope: a hostile executable. It already runs with the student's privileges and can read
files and the network directly; a Job Object limits process lifetime, not capability. The
adapter's safety comes from validating what it parses, not from containing the child.

For the genuine CLI the practical risk is low (it spawns nothing), so the benefit is
defence in depth against a mis-resolved executable and tidy cleanup, not a new trust boundary.

## What a Job Object would add

A job with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` terminates **every** process in the job when the
last handle closes, including descendants that were re-parented. That closes the documented gap
for the runner's own tree. It also survives the runner crashing, because the OS closes the
handle.

## APIs and lifecycle

`CreateJobObjectW`, `SetInformationJobObject(JobObjectExtendedLimitInformation)` with
`KILL_ON_JOB_CLOSE`, `AssignProcessToJobObject`, `TerminateJobObject`, `CloseHandle`.

Race: a process is assigned *after* creation, so it could spawn a child first. Avoid it by
creating the child suspended (`CREATE_SUSPENDED`), assigning it, then resuming. Python's
`subprocess` does not expose the primary thread handle, so this needs `ctypes` over
`CreateProcessW` (replacing `Popen` on Windows) or accepting a small race.

## Compatibility and fallback

- Nested jobs are supported on Windows 8 and later, so a CI runner or terminal that already
  uses a job normally works. Assignment can still fail (`ERROR_ACCESS_DENIED`) if the parent
  job forbids breakaway or nesting.
- Fallback policy: if job creation or assignment fails, fall back to today's best-effort tree
  kill and continue. Never silently claim containment: surface the condition in the runner's
  documentation and, optionally, an explicit `contained: bool` for callers.
- Non-Windows: unchanged (`killpg`). The behavioural contract must be identical; a Job Object
  is an additional guarantee on one platform only.

## Testing approach

Real child processes only, as in `tests/test_agent_views.py`: a grandchild that detaches and
sleeps; assert it is gone after a timeout *and* after the runner object is dropped; a
nested-job case (the test itself running in a job); a forced assignment-failure case that
exercises the fallback. Skip on non-Windows. The tests must clean up any survivor themselves.

## Packaging

`ctypes` is standard library: no new dependency and no compiled extension. The cost is
roughly 100 lines of Windows-only code to audit, plus handle-lifetime correctness.

## Recommendation

Do not hold the adapter on this. Treat it as a **future security milestone**, prepared as a
separate, isolated, experimental change only if the owner wants a stronger guarantee than the
documented best-effort behaviour. It does not expand provider access and needs no live
validation.

Owner decision: implement, or keep the documented limit.
