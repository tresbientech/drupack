# One cache has each release's runtime and application, extracted once

## Context

A release contains its runtime and application files in compressed form. Extracting them for every site, or on every process start, costs minutes on Windows and fills the disk. Several sites and releases share one machine.

## Decision

### Layout

- The cache root is `DRUPACK_CACHE_DIR` when set. Otherwise it is a per-user cache folder, with a temporary-directory candidate on Unix.
- A runtime entry is named from the version and a digest of the payload. Two builds with one version string get separate entries.
- The root also has `app/` (applications), `node/` (Node releases) and `folders/` (the engine's per-folder state).
- FrankenPHP is built without its embedded `app.tar`, so it extracts nothing. The launcher extracts the application once per release into `app/`, and each Site data of that release is served from it.
- `app_checksum.txt` is the key of an application entry. It is the SHA-256 of two digests: the input tree's and the finished `app-payload.tar`'s. A changed packing rule gets a new entry.
- The application directory is read-only. Nothing writes into it. The public files of a site are in Site data, under the root-relative address `sites/default/files`.
- `deployment_identifier` is a hash of the application path, so each release gets its own cache key in Drupal.

### Stores

- Each kind has one store type in `launcher/internal/cache`. A kind has its directory, its readiness test and its retention rule.
- A fill writes a staging directory, writes the completion marker last, then moves the result into place. A directory without its marker is never used.
- A warm entry is reused after a size check. A start never runs another release's runtime.
- A start locks a usage marker inside the entry that it runs, until the server exits. A removal moves the entry to a staging name and tests the marker again before it deletes.
- A lock serialises staging across processes. A wait over 5 seconds prints a message that states the reason, and a wait over 10 minutes fails.

### Retention

- A runtime stays while it is the active one. Activation removes the runtimes of other versions that no running site uses.
- An application stays for 30 days after the last start that ran it. Each start marks its entry and sweeps the others.
- A Node release and a folder entry stay until `clean`.
- `drupack clean` removes every runtime, application, Node release and folder entry. `--dry-run` lists them instead.
- `clean` skips an entry that a running site uses. It detects such an entry through the usage marker for the first three kinds and through the Serving lease for a folder entry.
- After `clean`, the next start unpacks its runtime again, and the state of the Mercure hub of a stopped folder is gone.

### Windows root

- PHP resolves its `PHPRC`-derived path through the ANSI code page, so the cache root on Windows must be ASCII.
- The root is tried in order: the named or default root, its 8.3 short name, then the temporary directory and its short name.
- A root with no ASCII form stops the start with a message naming `DRUPACK_CACHE_DIR`.

### Interrupted installs

- A first start on MySQL or PostgreSQL checks whether the database is empty. If it is, the start writes `install-started` in Site data before `site:install` writes to the database.
- A resumed install with that record never adopts a site. A database that has tables stops the start with a message naming the database and the directory of the Site data. An empty one installs.
- The resume exits with an error when `settings.php` is gone, because the command line could then select any database.
- Nothing drops a table. A person empties the database once.

## Reason

A new site starts in seconds because each release is extracted once. FrankenPHP's own extraction runs in `init` on every process start and leaves its directory behind on a killed run. A shared, read-only application removes the per-site copy.

With a 30-day window, both releases stay warm on a machine that alternates between them.

An interrupted `site:install` can leave a database that boots as a site while a recipe stopped halfway. Adopting it serves an incomplete site. Dropping its tables is unsafe. The record contains an address, and a tunnel, an alias or a restored dump can put another database behind it.
