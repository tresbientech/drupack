# A release is self-extracting executables with versioned names and install scripts

## Context

A reader downloads one file and runs it, with no installer and no antivirus warning. Linux hosts differ in their C library. A reader needs a way to pick the right file, and winget needs a URL that always serves the same file. The directories of the repository must be named after what they contain.

## Decision

### The launcher

- Each executable is a Go launcher with a compressed runtime payload and a manifest. The manifest lists every file with its size and checksum.
- A start unpacks the payload once per release into a per-user cache, then runs the entry from there. [The cache](0003-the-cache.md) records the rules.

### One runtime per Linux file

- Each Linux target publishes two files. `NAME-VERSION-linux-ARCH` contains the glibc runtime, and `NAME-VERSION-linux-ARCH-musl` contains the musl runtime.
- An executable contains one runtime and runs it. `DRUPACK_LIBC` has no effect on a running executable.
- `libc` in `drupack.yml` takes `both`, `glibc` or `musl`, with `both` as the default. It sets the Linux files that a build publishes.
- The launcher drops the dynamic loader's environment variables from every child's environment, because a glibc file loads host libraries.

### Release files and install scripts

- Every executable ships under its versioned name alone: `NAME-VERSION-TARGET`, with `.exe` on Windows.
- A release also contains `install-NAME.sh` for each executable, and `install-NAME.ps1` when NAME has a Windows build.
- Only `checksums.txt`, `release.json`, the SBOM and the install scripts have no version in their name.
- A release publishes the macOS and Windows runtimes as `runtime-VERSION-TARGET.tar.zst`. No install script refers to them.
- A script finds the host's target. An executable file that already has the SHA-256 of that target stays. Otherwise the script downloads the build into the current directory, checks it, and puts it in place of any other file. The script then prints the command that starts the build there, `./NAME`.
- On Linux the script installs the glibc file when the host runs glibc 2.28 or later. Otherwise it installs the musl file.
- `releases/latest/download/` serves the latest scripts, and `releases/download/VERSION/` pins one.

### Pack

- `-target` is a `targets.json` platform with its libc suffix. The architecture, the libc and the entry name follow from it. A target outside the table stops pack.
- A site with `node` listed in `site.json` contains the archive of its target. A missing archive stops pack. A target without a Node build contains none.

## Reason

An executable stays where its script installed it. The engine is one file per project, in its root, so each project has the version that it installed. A site executable defaults its Site data to `./data` in the working directory. A copy on `PATH` would then set up a site in every folder in which the copy starts.

UPX packing trips antivirus products and macOS, and a compressed image still needs a writable place before PHP can run. An unpacked cache avoids both.

A glibc runtime serves authenticated pages several times faster than musl, and a musl runtime runs on any host. Two runtimes in one file cost 54 MB for every reader. The install script tests the host and downloads the right file.

winget pins one SHA-256 per URL, so a file name must change with its release. The scripts take the version and checksums at publish time, so a change on `main` never reaches an old release. A script that requested the latest release from the GitHub API would reach the limit of 60 requests an hour per IP.

Pack derives every value from a target and a directory, so a new target changes one table.
