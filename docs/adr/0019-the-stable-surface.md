# The engine's names and scripted behaviour stay the same across 1.x releases, and packaged sites stay experimental

## Context

No document listed what stays fixed in a stable release. A reader did not know which commands, options and keys stay fixed in a 1.x release, or which change must wait for 2.0.0. The engine serves Composer projects in production. A unit file and a deploy script call its commands there. Packaged sites still change shape with each release.

## Decision

### What stays the same across 1.x releases

The promise covers `drupack`, the engine executable, from 1.0.0.

Names:

- the commands and their options
- the environment variables `DRUPACK_CACHE_DIR`, `DRUPACK_CA_FILE`, `DRUPACK_TLS_DIR`, `DRUPACK_DNS_ANSWER` and `DRUPACK_NO_UPDATE_CHECK`
- `DRUPACK_LIBC`, which the install script reads
- the three `DRUPACK_MERCURE_` variables that a start with a Mercure hub exports
- `DRUPACK_RUNTIME_TRUSTED_PROXIES`, which a project's `settings.php` reads
- `DRUPACK_VERSION`, the engine's release, which a module reads to learn that Drupack runs it
- the `extra.drupack` keys of `composer.json`: `mercure`, `subdomain` and `static`
- the project's start files, `.drupack/route.caddy` and `.drupack/mercure.caddy`
- the Composer plugin `drupal/drupack`, which `allow-plugins` refers to, and its bin script, `vendor/bin/drupack-install`
- the names of the release files, `drupack-VERSION-TARGET`, with `checksums.txt`, `release.json`, `install-drupack.sh` and `install-drupack.ps1`
- the install addresses, `https://drupack.tresbien.tech/install.sh` and `install.ps1`

Behaviour that a script depends on:

- exit 0 for a success and another code for a failure
- `status`'s exit codes: 0 while a server answers, 3 with none, 4 while a start prepares
- the default listener, `127.0.0.1:3787`
- refusals on standard error
- the fields of `release.json`

### What any release may change

- the wording of a message
- the layout of the cache
- the format of a log line
- the versions of FrankenPHP, Caddy and Composer that a release contains
- the image optimizers `oxipng` and `jpegtran`, an internal interface: their versions, their options, their place on the `PATH` and the commands that run them

### The rule per release

- A patch release changes nothing in the kept list, and does not change the PHP minor that it contains. A bump release is a patch release built on the highest tag, so it contains pin moves alone.
- A minor release adds to the kept list. It may move PHP to the next minor, and its release notes describe the move.
- A removal, a rename and a changed default are deferred to 2.0.0.

### Experimental parts

- Packaged sites are experimental within 1.x: the build, `drupack.yml`, `build.yml`, a site's commands and options, and Site data.
- A minor release may break them, and its release notes list each break. A patch release never does.
- A release is not required to open Site data that an earlier release wrote.
- In `docs/cli.md`, the engine comes first and the page opens with the promise. In `README.md` and `docs/build-your-site.md`, packaged sites are marked experimental.

## Reason

The engine has the smaller surface, and a production server needs a promise first. A packaged site adds a build contract and a data folder that later releases must read. That promise needs the database update on a new release, which is not built.

A unit file reads an exit code and a deploy script reads a default port, so both are part of the promise. A frozen message would delay every clearer refusal until a major version.

PHP publishes a minor each year and ends its support after four. A 1.x tied to one PHP minor would force a major release a year. The start rejects by name a project with a `composer.json` that excludes the new PHP. That project stays on its release until it updates.
