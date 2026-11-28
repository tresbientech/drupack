# A daily run tests the bump as a canary, a dispatch releases on green CI and the maintainer's approval, and the run posts the drupal.org release form

## Context

Drupack pins PHP, FrankenPHP, Go and its modules, Composer and the CA bundle. static-php-cli links about 40 C libraries into every platform's file, each at its newest release. A new upstream version reaches readers when the owner dispatches a release and approves it. A release builds five platforms and tests each one, so the graph must build each thing once. drupal.org has no API that creates a release node, and Packagist takes each `drupal/drupack` version from one.

## Decision

### The plan

- `build/release/release-plan.py` owns the release plan. It returns the version, the candidate run, the image tags, the unit rows, the runtime rows, the engine rows, the site's platforms and the test rows.
- `fetch` is the one port to GitHub. A failed call stops the gate.
- A main push first looks for a successful candidate run at its commit. With one, it builds nothing.
- Dispatches and the weekly run cover every platform, and a dispatch can name one. Another main push covers Linux amd64 when it touched a path an executable carries.
- `release-plan.py candidate` prints the run `publish.yml` reads: the run named for the version at the commit, with a live `release` artifact.

### The graph

- A builder image takes a tag that digests its inputs. A Linux runtime leg pulls that tag, and a miss builds the image in the job. A fork builds and skips the push. The image holds the toolchain and the compiled PHP that `embed.sh` links: 1.2 GB (glibc) or 1.5 GB (musl) compressed, with a 0.4 GB or 0.6 GB compile layer.
- Every platform passes the same stages: `unit`, then `runtime`, then `image`, then `engine`, `site` and `variant`, then `test`. A job needs only the jobs whose output it reads.
- `unit` runs the Go unit tests on each system, in every run that builds. A main push that builds Linux amd64 alone still tests macOS and Windows. The Linux row also lints, runs the Python unit tests and, on the weekly run and an all-platform dispatch, `govulncheck`.
- `runtime` is one matrix: one leg per Linux architecture and libc, one for macOS arm64 and one for Windows amd64. A red unit test starts no compile. Each system's steps live in a composite action, `runtime-linux`, `runtime-macos` or `runtime-windows`.
- A leg uploads `runtime-TARGET`, and a Linux glibc leg adds `-glibc` to the name. Its component report runs the runtime's version and PHP.
- `image` builds the job image from the Linux runtimes, pushes it and exports the engine payload. It runs no site code. A failed leg on any system stops it, with QA and the demo.
- A job records a sha256 digest of each upload a release file is made from, as a job output: `image` for the engine payload, each `runtime` and `engine` leg, and `sbom`. `engine`, `sbom` and `bundle` check each such download against its record.
- `engine` packs `drupack` for each target on that target's runner and runs `--version` on each file.
- `site` calls `build.yml` on `tests/fixture-site` with `run-runtimes`. Each file runs the start cases.
- The `site` call runs the `build`, `native` and `windows-arm` jobs a site repository runs, from a branch. It skips what a caller pinned to a tag adds: the tag check, the runtime download from a release, and `publish`.
- `variant` exports the variant fixture's payload in the job image. Its macOS and Windows test rows pack it and run its cases.
- `test` runs one `DRUPACK_SHARD` share or the start cases per row, on the files `site` and `engine` uploaded. It starts only when `engine` and `site` succeeded.
- release.yml runs the `full` suite each Monday on `main`, with QA, under a `dev-` version. The weekly run publishes nothing.
- A candidate with a version and every platform ends with `sbom` and `bundle`. `sbom` scans the executables and the macOS and Windows runtimes with syft, in a job that can attest nothing.
- `bundle` needs `test`, `qa` and `sbom`. It writes the release files and the SBOM, and archives them as `release.tar`. It attests each file and the archive, then uploads the archive as `release`. No other job of `release.yml` can attest.
- A Linux or macOS runtime's SBOM report adds the libraries its link step names, from their pkg-config records, one component per project. PHP's own report wins where both name a library. A Windows report adds the source library releases from static-php-cli's download record, saved with the compile.
- The SBOM merge drops a scanned component sharing a name and version with a listed one, unless both carry a `purl` and the two differ.
- image pushes the Linux builder images every runtime leg built, on amd64, one lane per architecture in parallel. After `docker load`, docker uploads a layer before it learns ghcr holds it, so a lane's second image reuses its first image's base layers. `builder-tag.sh` takes each image's machine type as an argument. QA pulls them, so it needs image.

### The upstream run

- `.github/workflows/upstream.yml` runs on GitHub, and drupal.org's pipeline schedule dispatches it daily with no input. That run is a canary: it builds and tests the bump and stops before `approve`.
- A dispatch with `release` releases the bump. A dispatch with `version` releases `main` under that version with no bump.
- `build/release/upstream.py` moves each pin to its newest version inside its line.
- A newer Composer release is written only after its `composer.phar.sig` verifies against a key kept in the repository.
- A newer curl extract replaces `runtime/cacert.pem` once it matches curl's published SHA-256.
- A newer major of a pin is never written. A library takes the release static-php-cli's own pattern allows, and a newer major can be that release.
- A candidate starts when something the executables carry moves: PHP, Composer, FrankenPHP, Go, the CA bundle, SQLite, a library or libaom's tag. The run stops when none moves.
- `runtime/builder/library-versions.txt` holds one `NAME RELEASE FILE SHA256` line for each source static-php-cli downloads for the builds. The probe resolves the set from `php-embed` and the two extension lists, for the Linux musl target, and hashes each file.
- A source at a fixed URL, such as bzip2, records `-` as its release. A branch-head source gets an empty `custom-local` folder in the probe and stays out of the file. `runtime/builder/branch-pins.txt` holds its commit. The probe stops on any other `git` download.
- The run moves libaom's line of `branch-pins.txt` to the newest `vX.Y.Z` tag gitiles lists, with the commit the tag names. A newer major counts, as for any library. Gitiles' answer is remote input, and the run checks the tag and the commit before it writes.
- static-php-cli runs in the `libraries` job, which holds no secret and whose token reads public content. The job first picks the PHP, FrankenPHP with static-php-cli, and SQLite pins in its own checkout. It then downloads on them with `--source-only --no-alt`, so the record holds the candidate's sources from their primary URLs.
- The upstream job picks the same pins again, and stops unless they equal the ones the probe downloaded on. A release published between the two jobs stops that night's run. The job takes the answers as data and checks each name, release, file and hash.
- The file records what the run downloaded. GitHub can serve a generated archive with new bytes under the same release. The next run then records the new hash, and its `bumped` row shows both hash prefixes. A candidate's compile stops on a source the file lacks or whose bytes differ.
- `runtime/builder/spc-sqlite.patch` names SQLite's release as a URL. The run rewrites it from sqlite.org's product list, inside the 3 line.
- A moved `watcher` line writes the same release into the Windows build, which downloads its own copy.
- The ICU archive the Windows build links has no release to record. Its SHA-256 pin in `build.ps1` moves by hand.
- `golangci-lint`, `govulncheck` and the launcher's Go modules move only in a run that releases. The modules stay inside their majors, and a module that needs a newer Go waits.
- The candidate is the bump on `main` HEAD, on a GitHub-only branch named by the SHA-256 of the bump's diff. A hand version names its branch by the version.
- A canary skips a bump whose candidate already finished, and a release skips one whose candidate failed, unless the dispatch sets `force`. A named version always builds.

### The candidate and the tag

- The `upstream` job dispatches `release.yml` on every platform with `version`. The run is named `Release candidate VERSION`.
- A bump that moves PHP, Composer, FrankenPHP, Go or the CA bundle runs the `full` suite. Every platform runs every case. A bump that moves SQLite, libraries or libaom alone runs `gate`, as a named version does. The docs pin, which every candidate moves, changes no suite. Under `gate`, Linux amd64, macOS arm64 and Windows amd64 run every case. Linux arm64 and Windows arm64 run the start cases.
- The QA fixture and host builds run the start cases. The Linux test rows run the same file in full.
- A release's `site` job calls `build.yml` on the fixture. A candidate's `demo` job dispatches `site-build.yml` at the candidate's branch, which builds the Drupacked Demo's latest release on the candidate's `dev-COMMIT` image. Nothing waits for that run.
- `build/release/wait-for-run.sh` finds the run by the candidate's commit and polls it. It names each failed job and, once the run completes, reruns the failed jobs once.
- The candidate's `qa` jobs are the release's QA. No local run precedes a release.
- On green, a release's candidate waits in the `approve` job for the maintainer's approval in the `release` environment. A canary skips `approve`, so it pushes and tags nothing.
- The `release` job then sends `main` as a fast-forward and the next tag to drupal.org in one atomic push. A second push sends both to GitHub.
- A run dispatched while a release waits stays pending behind it, in the `upstream` concurrency group. A later dispatch replaces a pending one.
- A `cleanup` job deletes the candidate branch for any result: a red candidate, a rejection or a release.
- The gate of the `main` run finds the candidate run at the commit. When it exists, every build job skips.
- The tag starts `publish.yml`, which builds nothing. It finds the candidate run named for the tag's version at the tag's commit, and downloads `release`. A tag with no such run fails.
- `publish.yml` runs `gh attestation verify` on the archive, against `release.yml` and the commit. It checks the version and the commit in `release.json`. Then it names the job image after the version and creates the GitHub Release.
- A dispatch of `publish.yml` with a version verifies the candidate's files at the dispatched commit and publishes nothing.
- The builder image archives live one day, and only their own run reads them.
- A `tag` job waits for the tag's `publish.yml` run with the same script. No person pushes a version tag; the maintainer approves the push.

### The drupal.org release form

- The `notes` job writes the release notes with `drupalorg-cli`, pinned by version and SHA-256, from the commits that name an issue. Bug gives "Bug fixes" and Feature gives "New features". The script never ticks "Security update".
- A bump release's notes open with an "Upgraded packages" list: every `bumped` row of the summary in the tag commit's body, as name, old value and new value. The node on drupal.org and the GitHub Release both carry it. `upstream.py` holds the one reader of that table.
- A "Security fixes" list follows it in both. A PHP move lists each release it crosses that php.net tags `security`, linked to PHP's ChangeLog.
- Every other move lists the OSV.dev advisories that match its old value and not its new one. An advisory whose alias the new value still matches is left out. Each appears once, under its CVE when it has one, linked to its OSV.dev record.
- `build/release/osv-packages.txt` names the OSV.dev package of each summary row, or `none`. A launcher Go module row is its own Go package. A unit test fails on a row the file lacks.
- OSV.dev reads a git tag only once it has indexed it, and holds no tag records for libwebp, libaom, libavif, libsodium, libyaml, APCu, gettext or libiconv. Their moves list nothing.
- A source that fails or answers out of shape gives "Security fixes unchecked: SOURCE did not answer", and the release goes on. The list never states that a release has no fixes.
- The `node` job posts the form as `nod_bot` with `build/release/release-node.py`, once the tag run has published.
- `DRUPAL_ORG_SESSION` holds the `Cookie` header of a browser logged in as `nod_bot`. The cookie goes to `www.drupal.org` only. A redirect that leaves that site stops the script.
- The `node` job runs this repository's code alone. The `notes` job runs `drupalorg-cli` and holds no secret.
- `release-node.yml` goes red while Packagist lists no release for the highest tag, and when the session fails to open the form. A session lasts about four weeks.

## Reason

A builder image tagged by its inputs answers the objection that one image cannot serve several extension sets: another list is another tag. Testing in shares keeps the wall clock near the longest share.

A job that waits only for what it reads shows each failure in the stage that owns it. A unit test fails within four minutes, before any compile. A compile fails in its runtime leg, a pack in `engine` or `site`. The release calls `build.yml` on its own runtimes, so every candidate runs the build and test jobs of the workflow site repositories call.

macOS builds for Apple silicon alone. FrankenPHP publishes no macOS x86_64 build since 1.13.6. Intel Macs are the least used target, and GitHub retires its last Intel runner image in 2027.

A bump of PHP or FrankenPHP changes every platform's file, so it tests every platform before its tag. A named version changes Drupack's own code, which the three full platforms run on each system. A library release changes every platform's file, and October 20 to November 20, 2026 held ten of them. Its bump runs `gate` too, which runs every case once on each system. Windows arm64 runs the amd64 file under emulation, and Linux arm64 runs the code Linux amd64 tests. The weekly run shows a defect on Linux arm64 and Windows arm64 within seven days.

A script plans the run so a unit test checks the plan. A plan written in workflow expressions shows its mistakes in a finished run alone. A failed lookup that read as no candidate would rebuild what a candidate already built.

The engine ships the pinned `composer.phar`. Its bump checks the SHA-384 signature `composer self-update` checks, against a key kept in the repository, so a tampered download server cannot pass.

A release gives readers a new executable, so a tool no executable carries starts no candidate. Go modules publish more often than a run on every platform is worth, so they join a bump that already pays for one.

A library fix once waited for the next PHP or FrankenPHP bump: six releases shipped libpq 18.6 after 18.7 existed. static-php-cli already resolves each library's newest release for the build, so the run asks it and keeps no list of its own. The run hashes each file it downloads, so a build can refuse a file that differs from the one the run recorded.

The upstream job commits its working tree and pushes the candidate branch with its job token. The release job holds the mirror's deploy key and the drupal.org token. Third-party code that ran in the upstream job could edit a tracked file or push a branch. In its own job, a wrong answer can start a candidate and nothing else.

A tag publishes from a workflow of its own, so each graph draws one concern. A candidate shows no skipped publish job, and a tag no skipped build. The run that builds the files attests them, and the tag run verifies before it writes, so a release ships the files that were tested.

The upstream run lives on GitHub, where the builds run. A red platform never ships, since the candidate is tested before the tag moves, and the tag run publishes the candidate's files. The approval lets the owner read the bump summary before a release: a bad upstream release otherwise reaches every executable and self-update within a day.

A canary keeps upstream moves off the release line. From November 1 to 22, 2026, the daily release gave 19 tags in 16 days, and a red bump blocked the line until a same-day fix. A red canary blocks nothing, and the owner releases a set of pins a green canary tested.

drupal.org staff accept a plain HTTP post with an honest user agent for limited use. They advise against a browser driver. A maintainer's own cookie would act as a person on all of drupal.org. A release cannot be deleted, so the post follows a green tag run and is sent once.
