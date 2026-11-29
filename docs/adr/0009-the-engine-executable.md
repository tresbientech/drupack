# The engine executable serves a project folder as it is, installs through Composer and updates itself

## Context

A developer with a Drupal project on disk, such as a ddev checkout, needs to serve it without building it first. The project's own settings must stay in charge. Its Drupack settings must read the same whether the engine serves the folder or a build packs it.

## Decision

### Serving a folder

- Each release publishes a generic `drupack` executable per platform. It contains the runtimes and the engine's files, and no application.
- `drupack [DIR]` serves the project folder DIR, the working directory by default. The docroot comes from the scaffold's web root in `composer.json`, or `web` when unset.
- A start exits with an error on a docroot without Drupal core. It exits with an error on a `composer.lock` that requires an extension that the runtime lacks, or that the runtime has outside a declared constraint. The error message lists each missing extension. For a version outside the constraint, it lists the extension, its version, the constraint and the declarer.
- The version check follows Composer's reading of an extension's version, with the `Composer\Semver` classes of the engine's `composer.phar`.

These rules cover a start in a folder:

- A start that finds no Drupal core in a folder that has a `composer.json` and no `vendor/` prompts, on a terminal, to run `drupack composer install`. Then it serves. `--yes` runs it without a prompt. Without a terminal or `--yes`, or after a no, the start prints that command. It checks the docroot before the lock.
- The folder's own settings define the database, the paths of the files and the hash salt. Drupack writes nothing into the folder, apart from the `composer install` that a start runs after a yes or with `--yes`.
- The engine serves on `127.0.0.1:3787`. It runs no cron and has no Site data. A cache entry keyed by the folder's path has its [lease and stop channel](0006-one-server-per-site-data.md).
- `drupack drush` runs the folder's Drush on the runtime's PHP. `drupack dr` runs Drupal core's `vendor/bin/dr`. In a site executable, the Drush command is `drush`.

These rules cover the commands and the child environment:

- `drupack php` takes `SCRIPT [ARGUMENTS]` or `-r CODE [ARGUMENTS]`, after any `-d KEY[=VALUE]`. On any other option, it exits with an error before PHP starts, and the message contains the option.
- FrankenPHP's `php-cli` reads no PHP option before PHP 8.6. The runtime writes the `-d` settings to an ini file in a temporary directory for that run.
- Every child environment sets the runtime's `php` as the PHP binary, which Composer's `@php` runs. On Windows it is a `php.exe`, because PHP does not accept a batch file.
- A reader's `php` line, `drush`, `export` and the server also lead `PATH` with `bin/`. So a `vendor/bin` script's `#!/usr/bin/env php` runs the runtime's PHP.
- Relative paths resolve against the reader's directory. `restart` resolves them against the directory of the start that it replays.
- [A 1.x release](0019-the-stable-surface.md) does not change these commands, their options or the `extra.drupack` keys.

### The composer command

- `drupack composer ARGS` runs the engine's `composer.phar` on the runtime's `php-cli`, with the environment that `drupack php` gets. A site executable has no such command.
- The engine build puts a copy of the phar that the job image pins beside the engine's application files. Site builds install with the same phar.
- The working directory has a `composer.json`. Its `composer.lock` lists a `drupal/core` release. With no lock, its `type` does not start with `drupal-`, which core's own `composer.json` and each module's have. A folder made with `create-project --no-install` has no lock, and its project package may require core through a profile only.
- The command exits with an error on `-d`, `--working-dir` and a non-blank `COMPOSER`, before the options end at `--`. Each of them points Composer at a project other than the one checked. `-d` counts inside a cluster such as `-nd`. A short option that takes a value in any Composer command reads the rest of its word, as `-s` does in `-sdev`.

These rules cover the command word of `drupack composer`:

- The command word is the first word with no leading dash, also after `--`, as Composer reads it.
- It exits with an error on `global`, `self-update` and `selfupdate`, under any prefix in any case, because Composer runs a command from a unique abbreviation.
- `create-project`, from a prefix of two letters on, runs from any working directory with no check of its package. A distribution's project package, such as `farmos/project`, requires Drupal core through its profile only.
- The project's scripts and plugins run as the reader's own code.

### composer.json settings

- One reader of a project's `composer.json` takes a mode, packed for a build and folder for the engine.
- A packed build exits with an error on a missing file, a missing web root and a web root of `.`. A packed site's `settings.php` loads the engine's support files from the docroot's parent.
- The engine takes a missing file or web root as `web`, and `.` as the project itself.
- Every other rule applies in both modes. The error message contains the file, the field, its rule and the value.

These rules cover the file that has each setting:

- `extra.drupack` contains what an engine start reads: `mercure`, `subdomain` and `static`. `drupack.yml` contains what only packing needs, and the build copies what a packaged start needs into `site.json`.
- A choice made for one start is an option of that start, in neither file. `--listen`, `--static-listen`, `--host`, `--access-log`, `--error-log` and `--trusted-proxies` are such options.
- A `drupack.yml` with a key that belongs in `composer.json` is rejected, and the error message contains the place of the key in `composer.json`.
- Composer hashes `extra` into the lock, so a change to an `extra.drupack` key needs `composer update --lock`.

### The Composer package

- `drupal/drupack` comes from the drupal.org project `drupack`. It is a Composer plugin with one bin script, `vendor/bin/drupack-install`. `.gitattributes` excludes every other file from the package.
- The plugin runs `drupack-install` after each `composer install` and `composer update`, in a PHP process of its own, which loads the project's autoloader. A failed run fails the Composer command.
- Composer runs a plugin only once `allow-plugins` lists it, so a project allows `drupal/drupack` once. Composer's own root scripts would need two `composer config` lines per project.
- `drupack-install` reads the package's installed version and fetches that release's `install-drupack.sh`, or the `.ps1` on Windows. It runs the script from a temporary file with the project root as the working directory.

These rules cover the install script:

- It adds `/drupack` to the project's `.gitignore` when the project root or a parent has `.git`.
- The script leaves an executable `./drupack` in place when its SHA-256 equals the host target's, and replaces any other file. `drupack-install` never runs that file.
- The script picks the C library as it does on its own, so a chosen build stays only when `DRUPACK_LIBC` reaches the Composer run.
- A `dev-main` install fails.

### Self-update

- `drupack self-update` reads `release.json` from GitHub's `latest` link and downloads this file's target beside it. It checks the size and SHA-256, and renames the download over the file. `--check` reports alone.
- A site executable, a Composer copy and a local build exit with an error. Those updates come from Composer and the site's publisher.
- A version is newer by `X.Y.Z`, then by prerelease, with digit runs compared as numbers. The command never installs an older release.
- A musl file takes the musl build. A glibc file takes the glibc build on glibc 2.28 or later, and the musl build otherwise.
- Windows moves the running file to `.old`, and a later run removes it.
- Once a day an engine run starts `self-update --check` detached. The `update-check` file in the cache root contains the newest version, and its modification time is the last check.
- Each run prints one line while that version is newer. The check stays off in CI, without a terminal, with `DRUPACK_NO_UPDATE_CHECK=1`, on a local build and on a Composer copy.

## Reason

A per-site build would still need a build. Writing an include line into the folder's `settings.php` changes a folder that the reader asked to serve unchanged.

Two readers of `composer.json`, one in Go and one in PHP, drift apart. An absolute web root, a subdomain with a newline and invalid JSON are the inputs on which they disagree. One reader with a mode removes the drift. The placement rule rests on three facts. The engine never reads `drupack.yml`. A plain Composer project has none. A site behaves the same served or packed.

A fresh clone has no `vendor/`, and its host often has no PHP. The engine contains the PHP that Composer needs, so it contains Composer too. A `composer.phar` beside the engine would age apart from it, and self-update moves the engine with its phar. The lock check limits the command to Drupal projects. The type check excludes core's and each module's own `composer.json`. A check of the project package would fail each distribution when its package requires core through its profile.

A package cannot contain five 90 MB builds, so the install script downloads one. `release.json` is host-neutral, and its checksum and asset come from one origin over TLS.
