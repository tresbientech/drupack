# One conformance suite covers live behavior, and unit tests cover pure choices

## Context

Behavior must be proven on every platform that Drupack ships. A Windows defect passes every check that runs on Linux alone. The parser, the start plan, the TLS choice, the state store and the Caddyfile writer are Go functions with their own tests. A second layer can assert the same refusals twice.

## Decision

### The conformance suite

- One Python suite in `tests/conformance` defines every behavior of the built executable. It runs on Linux, macOS and Windows. A case class declares its platforms through `PLATFORMS`.
- Every case drives the built executable.
- A conformance case asserts a result that only the executable on a real OS produces. Examples are an HTTP answer, a served certificate, a process, a database or an OS call.
- Under a suite lock, only one run per machine uses the ports at a time.
- One launcher cache per run, in a temporary directory. A run never touches the reader's own cache.
- One port per case, picked below every platform's ephemeral range. The picker checks the port and its successor, because a static listener binds both.
- Every wait in the wait table exceeds the product deadline below it.
### Test shares

- `DRUPACK_SHARD=K/N` runs the Kth of N shares of the test classes, split by measured class time.
- `DRUPACK_SUITE=smoke` runs the start cases that the runner lists once: an engine start, a seeded site with Drush, and the shipped PHP extensions. A site build without an engine runs the last two.

### Unit tests

- A choice that a pure Go or PHP function makes is tested by that function's unit test alone. Such choices include a refusal message, a parsed option, a start plan, a TLS source and an environment entry.
- In a case that asserts both, the live part stays and the pure part goes to the unit test.
- A test of a build script that needs no built executable runs as a `test_*.py` unittest file, through `build/test/unit-tests.sh`.
- Four unit tests assert what an OS does and stay in their unit layer. They cover Ctrl+Break on a process group on Windows, a lock that survives exec and PHP's argv. They also cover a rejected non-loopback dial to the stop channel.
- The mysql and pgsql refusals in `argument_cases.py` stay live. They prove that PHP's `check` writes no Site data before the start exits with an error.
- `phpArguments` and `iniLine` in `runtime/frankenphp/entrypoint.go` build only inside FrankenPHP's main package, in the builder image. Their refusal and `-d` cases stay in the suite.

## Reason

One suite per behavior runs where the behavior exists, so it proves a change on the platform that has it. With separate suites per platform, a defect on one platform passes every check on the others.

A refusal that a unit test asserts, and that a case asserts again, costs suite time and adds no proof. A changed refusal fails `go test` in seconds, while the suite needs a built executable and many minutes. Keeping each fact in one layer shortens both and leaves a failure with one place to read.

A pure function that a start never calls still passes its unit test. The live cases therefore cover the main path of each command, not each refusal. The suite splits by measured class time, because a split by class name leaves some shares far longer than others.
