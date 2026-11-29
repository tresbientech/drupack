# Paths take one canonical form, and folders another account can change are refused or flagged

## Context

Windows produces backslashes in rendered URLs, drive letters in icon paths and cache keys that change with the path spelling. A start also runs code and reads secrets from folders that other accounts on the machine may change.

## Decision

### Canonical paths

- The canonical form is absolute, with forward slashes, no trailing separator and no `.` or `..` segment.
- Every path that Drupack computes, exports or prints takes that form.
- Inside the launcher, the code uses the native form. It converts the path at the variables that the launcher exports to PHP, Caddy and the terminal.
- The overrides of Drupal services produce canonical rendered addresses. They run on every platform, so a Linux run exercises the shipped path.

### One rule for a folder

The rule applies to a resolved path. An error counts as exposed.

- Unix: the current user owns the folder, and no group or other write bit is set. A check with readers also rejects a folder with a group or other read bit set.
- Windows: the current user, SYSTEM or Administrators owns the folder. The check reads no ACL.

### Which folders refuse and which warn

| Folder | Check | Result |
|---|---|---|
| `DRUPACK_CACHE_DIR` | the rule, with readers | refused |
| A candidate for the default cache root | the rule with readers, then the rule on its folder | refused with a notice; the next candidate is tried |
| Site data, the folder that a linked `files` leads to | the rule | a warning; the command goes on |
| The first `vendor/autoload.php` above the working directory | owner of the file, `vendor/` and the project; no link | refused |

- On Unix the `vendor/` check also accepts a path owned by one of the reader's groups. On Windows, the owner rule applies unchanged.
- A candidate for the default cache root is in a per-account folder that the launcher selects. That folder passes the rule without readers.
- Site data only warns, because refusing would stop sites that serve from a shared folder.

### What a start creates

- A new cache root and new Site data get an owner-only mode on Unix. On Windows they get a protected ACL granting the current user, SYSTEM and Administrators.
- A site start restricts the umask to the owner. The engine start leaves the umask of the caller unchanged and sets explicit owner-only modes on its own state.
- For `server.log`, the Serving lease and the Mercure secrets, the launcher rejects a link and any file that is not regular.

## Reason

One canonical form removes the defect class. Without a stated form, each path defect on Windows is a separate fix. With a stated form, a test catches the next defect.

The rule reads the folder alone. A check of every parent up to the root needs an ACL reader on Windows. FrankenPHP, Caddy and mkcert read no parent, and hostile local accounts are out of scope for Caddy and mkcert. An account that can write a parent can rename the folder and put its own in place, and no check reports it.

The `vendor/` search climbs to the drive root, so an autoloader that another account planted in `C:\vendor` would run on `drupack drush`. The owner check stops it. Stopping the search at the home folder would break a project in `/srv/site`.

The engine leaves the umask of the caller unchanged because a server account and a deploy account share a checkout through a group.
