# A first start runs typed steps, reads a typed Site contract and signs the reader in with a one-time link

## Context

A first start turns an empty directory of the Site data into an installed site. It must work with no terminal, in a container, a CI job or a systemd unit. It must stop cleanly at an unknown step, and PHP must read the same `site.json` that the Go build writes.

## Decision

### Steps

- A SQLite first start needs `seed`, `settings` and `administrator`. A MySQL or PostgreSQL one needs `settings`, `install` and `modules`. A Site data that already contains `settings.php` needs `adopt`.
- The error messages for a missing recipe, connection or credentials mention the options of the command line. The administrator's credentials are generated instead of requested.
- `SiteData::steps()` fails on a progress file that lists an unknown step, before any step runs.

### The recorded connection

- `settings.php` in Site data contains the connection. A later start takes each `--db-*` option that it is given in place of the recorded value.
- `prepare` connects to a MySQL or PostgreSQL server before it rewrites `settings.php`. A refused connection fails the start before the ready line and records nothing.
- A later start exits with an error on a `--database` other than the recorded backend.
- A SQLite database is a file in Site data, and no start opens it before it serves.

### The Site contract

- A typed contract has the `site.json` fields that PHP reads: the recipe, the settings file and the site name. A missing or mistyped key fails at read time.
- `application/tests/site.json` is a reference file. A Go test compares it with what `siteconfig.Write` produces for a fixed site, and the PHP tests build their contract from it.

### The Site template

- A SQLite first start copies the Seed site that the build installed from the Site template.
- A MySQL or PostgreSQL first start runs `drush site:install` on the template's recipe.
- A site that is built without a recipe fails a SQLite first start. It adopts a database that already contains its site.
- Both paths uninstall `automatic_updates` and `package_manager`, which a read-only application cannot run. A resumed step skips modules already removed.
- A site takes the name that its contract has unless `--site-name` or `DRUPACK_SITE_NAME` sets another name. A later start never renames it.

### The login link

- A first start creates `admin`, or the `--admin-user` name, with a password from `random_bytes` that nobody sees. `--admin-password` sets it explicitly.
- A start that a person watches gets a login link for uid 1 from Drush, and prints it. The link works once. A site's link lands on `/admin/dashboard`. A project folder's link comes from the folder's own Drush, with no destination.
- The server opens a browser once the site answers. The browser opens the login link, else `/core/install.php` for a project folder with no installed site, else the site URL.
- A person watches when the start has a terminal, a file manager's console, or a detaching parent that had a terminal.

These rules cover the other starts, the browser, a failed mint and an adopted site:

- Any other start mints no link. It prints the command that mints one: `NAME drush --data-dir DIR user:login /admin/dashboard` for a site, `NAME drush user:login --uri=URL` for a project folder. `NAME` is the path that the reader ran, such as `./drupack`.
- `--no-browser`, a bind address outside loopback, or a start that nobody watches opens no browser. For the bind address, a start that a person watches prints the reason.
- A failed mint prints Drush's reason and the command, then serves. It fails the start when the start generated the password and adopted no site.
- When uid 1 is blocked and Drush fails on it, the start prints no reason, and the printed command includes `--name=NAME`. The reader chooses the account; Drupack picks none.
- An adopted site has its own accounts and needs no link.

## Reason

A prompt for a name and password, twice and hidden, fails without a terminal. The account is never passwordless, because a password is generated that nobody sees. The link signs the reader in on the dashboard. There the reader sets their own password.

The link is a working credential for uid 1. A start under systemd or in a container writes its output to a log. It prints the command instead, and an operator mints the link on the host.

A database server's address, port and password change under a running site. A start that used the recorded values served 500 to every request after its ready line. A start takes the named value once the server accepts it, so that a reader can correct the record with a start.

With bare step names, each function derives its own precondition, and a progress file from another release fails after earlier steps have run. Typed steps put each rule in one case. A reference `site.json` ties the PHP reader to the Go writer, so a change to the file fails a test on both sides.
