# Drupack

Drupack runs Drupal from one executable. It serves a Project folder, or packs a site whose data persists beside it.

## Language

### Packaged site

**Drupack**:
The name of this project and of its Engine executable.

**Drupacked Demo**:
The Packaged site that is Drupack's worked example, published from its own Site repository. Its Site template applies the recipe Mercury Demo from Drupal CMS and Agent Access, and enables WordPal.

**Fixture site**:
The Packaged site in `tests/fixture-site` that every release candidate builds and tests. Its Composer lock moves only by hand.

**Packaged site**:
A distributable Drupal application. One built from a Site template has a Seed site. One built without a Site template uses a database that already contains its site.

**Site template**:
The recipe for Drupal CMS that sets the starting configuration and content of a new site. A Packaged site has at most one, which is named in its Site contract. Drupacked Demo has its own.

**Site contract**:
The `drupack.yml` beside a site's `composer.json`, which sets how the site builds and starts. A build writes it out as `site.json`, with the values added from `composer.json`. Every other reader reads that file.

**Site repository**:
A repository that contains the Composer project and Site contract of one site. Its releases publish that Packaged site.

**Seed site**:
A preconfigured state of a Drupal site, included in a Packaged site and installed from the Site template.

**Bundled Node**:
The Node.js release that a Packaged site contains when its Site contract sets one. The release is the version or major line that the contract specifies, otherwise the newest LTS when the site is built. The site's Drush commands run it as `node`, `npm` and `npx`, with no Node installed on the host.
_Avoid_: embedded Node, Node runtime

**Mercure hub**:
The hub that a Packaged site or a Project folder serves at `/.well-known/mercure` when its `composer.json` sets `extra.drupack.mercure`. Its secrets and its history are in Site data, or, for the Engine executable, in the cache entry of the folder. The **`clean` command** removes that cache entry once no server runs the folder. A `mercure.caddy` in the **Start folder** adds the project's own hub directives.

### Engine executable

**Engine executable**:
The `drupack` executable. It contains the Runtime, Drupack's own files and its own Composer, with no application. It serves a Project folder.

**Project folder**:
A Composer project for Drupal on disk, with its dependencies installed. An Engine executable serves it unchanged, under its own settings.
_Avoid_: served folder, codebase

**Start folder**:
The `.drupack` directory beside a project's `composer.json`. It contains the files that a start reads from the project. `route.caddy` has the project's own Caddy rules. `mercure.caddy` has its hub directives.
_Avoid_: config folder

### Release

**Release file**:
A file that a release publishes. The name of an executable contains its version and target: `NAME-VERSION-TARGET`.

**Install script**:
`install-NAME.sh` or `install-NAME.ps1`. Unlike the name of an executable, its name contains no version. It contains the version and checksums of its release, and it installs the host's build into the current directory.
_Avoid_: installer

### Site data

**Site data**:
The persistent information of one installed site, including its content and its uploaded files.

**Files directory**:
The directory that contains the public files of a site, addressed as `sites/default/files`. It is `files` in Site data, which may be a link or a mount.

**First start**:
The start that turns an empty directory of Site data into an installed site.

**`drush` command**:
The public interface on the command line that provides the set of Drush commands for a Packaged site and its Site data. Global options precede the command. It uses `./data` unless the user selects another directory of Site data.
_Avoid_: `dr`, the name of Drupal core's own command line.

**`composer` command**:
The Engine executable's public command that runs the Composer that it contains, on the bundled PHP, in the project in the working directory. That project's lock has a `drupal/core` release, or, with no lock, its `composer.json` type is not a Drupal package type. Its `create-project` creates a project in a new directory, from any working directory. A Packaged site has no such command.
_Avoid_: the host's Composer, global Composer.

**`clean` command**:
The public command that removes unpacked releases, and the state of folders that no server runs, from the cache.

**`DRUPACK_DATA_DIR`**:
An environment variable that sets the default directory of the Site data for a Packaged site.

**Listener record**:
The listen address, the address of the static listener, the permitted host and the scheme that the last start served. They are stored in Site data. A record from an earlier release can also contain a Files directory.

**Served address**:
What the last start served: the reader's typed values first, then the Listener record, then the default.

**Site host**:
A site's own host name, `<label>.drupack.site`, whose public DNS record is `127.0.0.1`. The label comes from `composer.json` `extra.drupack.subdomain`, otherwise from the Site contract's name or the Project folder's name. A start's URL uses it when the resolver returns `127.0.0.1` for it.
_Avoid_: site name (the Drupal site's title)

**Database backend**:
SQLite, MySQL, or PostgreSQL, selected when a Packaged site first starts. It stores the structured part of Site data.

**Serving lease**:
The exclusive claim that one start has on the directory of Site data, or on a Project folder. The claim lasts from the moment that the start begins preparing until its server exits. A second start stops or hands over, whatever address it was given.

**Start plan**:
What the launcher sets before a server starts: the listener, TLS source, host, scheme and static listener. They come from the reader's words, the site's settings and the Listener record. No later step sets these values again.

### Paths

**Canonical path**:
The written form that Drupack uses for every path that it computes, exports or prints. The form is absolute, with forward slashes, no trailing separator and no `.` or `..` segment.

**Minted segment**:
A path element whose name Drupack chooses rather than inherits: lowercase ASCII, 32 characters at most. The build exits with an error on one that breaks that rule.

### Runtime

**Runtime**:
The PHP interpreter and web server that a Packaged site runs on, built against one C library.
_Avoid_: naming the Application root or the `runtime` directory in Site data a Runtime.

**Application root**:
The directory that contains the unpacked application of a site. It is one shared read-only copy per release, or the site's own copy in Site data when its Site contract declares a Writable directory.

**Writable directory**:
A directory of the application, which the Site contract declares, that the site writes into at runtime.
_Avoid_: owned directory, site directory

### Extensions

**Extension allowlist**:
The record of every PHP extension that a Packaged site ships, each with what it serves.

**Declared extension**:
A PHP extension that is a requirement of a package in the lock file of the application.

### Static export

**Markdown copy**:
A Markdown file of a Tome export that has the content of one page. It is at the page's path with `.md` appended, or it is `index.md` in the page's directory.
_Avoid_: Markdown export, Markdown page

## Relationships

### First start

- A **Packaged site** includes at most one **Site template**, chosen when it is built.
- A **Packaged site** without a **Site template** cannot do a SQLite first start. It adopts a database that contains its site.
- A SQLite first start creates **Site data** from the **Seed site**.
- A MySQL or PostgreSQL first start installs the **Site template** into new **Site data**.
- First start sets the name of the site from its **Site contract** unless the user chooses another name.
- A **Seed site** has one **Database backend**.
- SQLite is the default **Database backend** for the **Seed site**.
- First start sets the **Database backend** for a **Packaged site**.
- First start uninstalls `automatic_updates` and `package_manager`, which a read-only application cannot run.

### Site data

- **Site data** has the name that first start set for the site.
- **Site data** survives replacement of the **Packaged site** with an updated release.
- The **`drush` command** manages one **Packaged site** and its selected **Site data**.
- **`DRUPACK_DATA_DIR`** sets **Site data** when no `--data-dir` option is present.

### Runtime

- An executable of a **Packaged site** contains one **Runtime**.
- A Linux release of a **Packaged site** has an executable per C library, and its **Install script** installs the one for the host.
- `--version` prints the **Runtime** that ran, and the release of each component that the executable contains.
- A **Runtime** contains the image optimizers `oxipng` and `jpegtran` in its `tools/` directory. Drupack puts that directory on the `PATH` of every process that it starts.
- A **Runtime** and an **Application root** each unpack to their own cache. The **`clean` command** removes entries from both, except one that a running site uses.
- A **Packaged site** whose **Site contract** declares a **Writable directory** has its **Application root** in **Site data**, which the **`clean` command** never touches.
- An upgrade of such a **Packaged site** puts the new release into **Site data**. It copies over each entry of a **Writable directory** that the release does not ship.

### Engine executable

- An **Engine executable** has no **Site data**. A **Project folder**'s own settings define its database and files.
- An **Engine executable** exits with an error on a **Project folder** with a **Declared extension** that its **Runtime** lacks. It also exits with an error when its **Runtime** has a **Declared extension** at a version outside the declared constraint.
- An **Engine executable** runs a **Project folder**'s own Drush with `drush`, and Drupal core's command line with `dr`.
- An **Engine executable** runs the Composer that it contains in a **Project folder** with `composer`.
- An **Engine executable** reads the **Start folder** of the **Project folder** that it serves. A **Packaged site** reads the copy that its build packed.
- A Linux release has an **Engine executable** per C library, as it does for a **Packaged site**.

### Extensions

- The **Extension allowlist** has a verdict, kept or dropped, for every **Declared extension**. A build stops on a **Declared extension** that the allowlist has no verdict for.
- The **Extension allowlist** also has extensions that no package declares, among them the drivers for every **Database backend** that a first start can select.
- Each platform build takes the extensions that it compiles from the **Extension allowlist**.

## Example dialogue

> Developer: "Does the packaged site include an installed website?"
> User: "It copies the Seed site on a SQLite first start. MySQL and PostgreSQL install the Site template instead. Its site data then persists across launches."
> Developer: "Can I name the site myself?"
> User: "On a first start, with --site-name. After that the name belongs to the site, and Drupack never rewrites it."
