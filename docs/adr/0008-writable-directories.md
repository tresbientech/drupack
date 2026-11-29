# A site with writable directories gets its own Application root

## Context

A converter site, such as WordPal, runs a Drush command. The command writes a Drupal theme under the docroot's `themes/custom` and a recipe beside the docroot. Drupal finds a theme only under its root. Under [the cache](0003-the-cache.md), every site of a release shares one Application root, and no site writes to that root.

## Decision

### The own root

- `drupack.yml` has a `writable` field: a list of directories, relative to the project root, that the site writes at runtime.
- Each entry is a clean relative path inside the project. Two entries must not overlap.
- A site with a non-empty list gets its own Application root, `app` in Site data. The launcher extracts it from the executable on the first start.
- `DRUPACK_RUNTIME_APP_DIR` and the Caddy docroot point at that copy. Drupal and Caddy read one root, and Caddy serves a written theme with no extra route.
- A site without the field uses the shared root.
- `.release` in the copy has the application checksum and is written last. A start uses the copy as it stands when the checksum matches.

### Upgrade

- A start by a newer release extracts the new application into a staging directory. It copies in every entry of a writable directory that the release does not ship.
- An entry that the release ships takes the version of the release. The staging directory then swaps with the old copy.
- `clean` leaves Site data alone.
- `deployment_identifier` is a hash of the application path and, for the own copy of a site, its `.release` marker. The path stays the same across releases and the marker changes on upgrade.
- A converter site that needs Node contains it as [Bundled Node](0010-packaging-a-site.md), so the host needs none.

## Reason

Drupal resolves its root from the kernel file's own location, and `DRUPAL_ROOT` resolves symlinks. A link farm in Site data, with real directories for the writable paths, would send `index.php` and Drush's kernel back to the shared copy. Windows would also need junctions or a privilege.

A write into the shared root shows in every Site data of that release. `clean` deletes it, and the next release no longer has it. With a boolean in place of a list, the upgrade cannot distinguish the writes of the site from the files of the release.

The cost is one extraction per Site data: about 200 MB. Two sets of Site data for such a site share no application files.
