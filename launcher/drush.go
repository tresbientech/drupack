package main

import (
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"git.tresbien.tech/tresbientech/drupack/launcher/internal/cache"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/caddyfile"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/fsguard"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/siteconfig"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/state"
)

// drush returns the call that runs words in the Drush of f.Script. Drush's children, and
// Tome's, run the php on PATH, which bin/ points back at the runtime.
func (f Facts) drush(k Kind, words ...string) Command {
	return runtimePHPCall(f, k, f.Bin, append([]string{filepath.Join(f.Bin, "drush")}, words...))
}

// runtimePHPCall runs arguments through the runtime's php-cli with application's
// bin/ first on PATH, so a child that runs php reaches the runtime again.
func runtimePHPCall(f Facts, k Kind, application string, arguments []string) Command {
	f.Bin = application
	return Command{Path: f.Entry, Args: append([]string{f.Args[0], "php-cli"}, arguments...), Env: f.Env(k)}
}

// planDrush plans the reader's drush in the site or the project that c and cwd name.
func planDrush(f Facts, c command, cwd string) (Command, error) {
	plan := siteDrush
	if f.Engine {
		plan = engineDrush
	}
	f, err := plan(f, c, cwd)
	if err != nil {
		return Command{}, err
	}
	return f.drush(Drush, c.words...), nil
}

func siteDrush(f Facts, c command, cwd string) (Facts, error) {
	site, err := siteconfig.Load(f.Application)
	if err != nil {
		return f, err
	}
	// Drush's own help and list read no site.
	if len(c.words) > 0 && slices.Contains([]string{"--help", "-h", "list"}, c.words[0]) {
		f.Bin, f.Script = f.Application, filepath.Join(f.Application, cache.DrushScript)
		return f, nil
	}
	f, _, err = openSite(f, site, c, cwd)
	return f, err
}

// openSite reads the Site data c names and gives Drush and settings.php the
// environment the last start served. It starts no server and takes no lease.
func openSite(f Facts, site siteconfig.Site, c command, cwd string) (Facts, startPlan, error) {
	data := c.options.DataDir
	if !filepath.IsAbs(data) {
		data = filepath.Join(cwd, data)
	}
	if _, err := os.Stat(filepath.Join(data, "settings.php")); err != nil {
		return f, startPlan{}, fmt.Errorf("This Site data has no site yet: %s. Start %s once to create one.", fsguard.Canonical(data), f.Name)
	}
	typed := state.Listener{Listen: c.options.Listen, StaticListen: c.options.StaticListen, Host: c.options.Host}
	served, err := Served(state.At(data), f.Name, siteTarget(site), typed)
	if err != nil {
		return f, startPlan{}, err
	}
	plan, err := served.Plan(site.Static != nil, "site")
	if err != nil {
		return f, startPlan{}, err
	}
	restrictUmask()
	if f, err = siteFolders(f, data, served.FilesDir, site.Static != nil); err != nil {
		return f, startPlan{}, err
	}
	if f, err = lastStartSite(f, site, served); err != nil {
		return f, startPlan{}, err
	}
	return f, plan, layTranslations(f.Bin, filepath.Join(f.Files, "translations"))
}

// siteFolders creates the folders of Site data and adds their resolved paths. recorded is
// the folder older Site data names for public files, or "".
func siteFolders(f Facts, data, recorded string, static bool) (Facts, error) {
	data, err := filepath.EvalSymlinks(data)
	if err != nil {
		return f, err
	}
	warnExposed(data)
	files, scratch, err := siteDirs(data, recorded, static)
	if err != nil {
		return f, err
	}
	f.Data, f.Files, f.Scratch = fsguard.Canonical(data), fsguard.Canonical(files), fsguard.Canonical(scratch)
	if static {
		f.StaticRoot = f.Data + "/" + staticDir
	}
	return f, nil
}

// errOtherRelease is lastStartSite's answer for a site whose own application another release laid.
var errOtherRelease = errors.New("This Site data holds another release's application")

// lastStartSite adds what the last start of a site left in the folders of f: its
// application, CA bundle and hub. a is the address the site serves on. A start writes them,
// then reads them here, so its Drush runs as the reader's does.
func lastStartSite(f Facts, site siteconfig.Site, a Address) (Facts, error) {
	f.Host, f.URL, f.Bin = a.Host, a.URL(), f.Application
	if len(site.Writable) > 0 {
		if !cache.SiteAppCurrent(f.Data, f.AppChecksum) {
			return f, fmt.Errorf("%w. Start %s once to lay this release's: %s", errOtherRelease, f.Name, f.Data)
		}
		f.Bin = cache.SiteApp(f.Data)
		f.SiteApp = f.Bin
	}
	f.Script = filepath.Join(f.Bin, cache.DrushScript)
	return lastBundleAndHub(f, state.At(f.Scratch), state.At(f.Data), site.Mercure, a)
}

// lastBundleAndHub adds the CA bundle in bundles and the hub whose secrets are in dir. A
// state no start has served holds no secrets, and drush creates none: the hub is nil then.
func lastBundleAndHub(f Facts, bundles, dir state.Dir, mercure bool, a Address) (Facts, error) {
	if bundle, ok := bundles.Bundle(); ok {
		f.CAFile = bundle
	}
	if !mercure {
		return f, nil
	}
	publisher, subscriber, ok, err := dir.MercureSecrets()
	if ok {
		f.Hub = &caddyfile.Mercure{URL: a.Mercure(), Publisher: publisher, Subscriber: subscriber, DB: fsguard.Canonical(dir.Path()) + "/mercure.db"}
	}
	return f, err
}

// layTranslations copies the application's bundled translations into directory,
// keeping any file already there.
func layTranslations(application, directory string) error {
	bundled, err := filepath.Glob(filepath.Join(application, "translations", "*.po"))
	if err != nil {
		return err
	}
	for _, source := range bundled {
		destination := filepath.Join(directory, filepath.Base(source))
		if _, err := os.Stat(destination); err == nil {
			continue
		}
		content, err := os.ReadFile(source)
		if err != nil {
			return err
		}
		if err := os.WriteFile(destination, content, 0o666); err != nil { //nolint:gosec // G306: a translation file holds no secret, and the umask sets its mode.
			return fmt.Errorf("Cannot install translation resource: %s: %w", fsguard.Canonical(destination), err)
		}
	}
	return nil
}

// engineProject is the engine project a call addresses and the cache entry holding
// what its last start served.
type engineProject struct {
	project  string
	composer siteconfig.Composer
	entry    state.Dir
}

// openFolder finds the project holding cwd, the nearest directory at or above it
// with a vendor/autoload.php, and reads its composer.json.
func openFolder(l Launch, cwd string) (engineProject, error) {
	project, err := vendorRoot(cwd, l.Invoked)
	if err != nil {
		return engineProject{}, err
	}
	composer, err := siteconfig.ReadComposer(project, siteconfig.Folder)
	if err != nil {
		return engineProject{}, err
	}
	if err := siteconfig.CheckStatic(project, composer); err != nil {
		return engineProject{}, err
	}
	return engineProject{project, composer, state.FolderEntry(l.Root, fsguard.Canonical(project), l.FoldCase)}, nil
}

// lastStartFolder is lastStartSite for a project folder. Script is "" for a project without Drush.
func lastStartFolder(f Facts, p engineProject, a Address) (Facts, error) {
	f.URL, f.Bin = strings.TrimSuffix(a.URL(), "/"), f.Application
	script := filepath.Join(p.project, cache.DrushScript)
	if info, err := os.Stat(script); err == nil && info.Mode().IsRegular() {
		f.Script = script
	}
	return lastBundleAndHub(f, p.entry, p.entry, p.composer.Mercure && a.Recorded, a)
}

// folderDrush is lastStartFolder for a command that needs the project's Drush.
func folderDrush(f Facts, p engineProject, a Address) (Facts, error) {
	f, err := lastStartFolder(f, p, a)
	if err == nil && f.Script == "" {
		err = fmt.Errorf("%s has no Drush: %s does not exist. Run composer require drush/drush in it.", fsguard.Canonical(p.project), fsguard.Canonical(filepath.Join(p.project, cache.DrushScript)))
	}
	return f, err
}

func engineDrush(f Facts, _ command, cwd string) (Facts, error) {
	p, err := openFolder(f.Launch, cwd)
	if err != nil {
		return f, err
	}
	a, err := Served(p.entry, f.Name, engineTarget(), state.Listener{})
	if err != nil {
		return f, err
	}
	return folderDrush(f, p, a)
}

// vendorRoot finds the project holding cwd: the nearest directory at or above
// it with a vendor/autoload.php. Drupal core and many modules carry a
// composer.json and no vendor/. The autoloader runs as this user, so the first
// one found must belong, with its folders, to this user, the system or one of
// this user's groups on Unix. A link at
// vendor/ or the autoloader is refused: whoever owns the link can retarget it
// after the owner check.
func vendorRoot(cwd, invoked string) (string, error) {
	start, err := filepath.EvalSymlinks(cwd)
	if err != nil {
		return "", err
	}
	for dir := start; ; dir = filepath.Dir(dir) {
		autoload := filepath.Join(dir, "vendor", "autoload.php")
		if info, err := os.Stat(autoload); err == nil && info.Mode().IsRegular() {
			for _, path := range []string{autoload, filepath.Dir(autoload)} {
				info, err := os.Lstat(path)
				if err != nil {
					return "", err
				}
				if info.Mode()&(fs.ModeSymlink|fs.ModeIrregular) != 0 {
					return "", fmt.Errorf("Refusing the project at %s: %s is a link. Run drush from a project whose vendor/ is its own.", fsguard.Canonical(dir), fsguard.Canonical(path))
				}
			}
			for _, path := range []string{autoload, filepath.Dir(autoload), dir} {
				account, trusted, err := fsguard.Owner(path)
				if err != nil {
					return "", err
				}
				if !trusted {
					return "", fmt.Errorf("Refusing the project at %s: %s is owned by %s. Run drush from a project you own.", fsguard.Canonical(dir), fsguard.Canonical(path), account)
				}
			}
			return dir, nil
		}
		if filepath.Dir(dir) == dir {
			return "", fmt.Errorf("No vendor/autoload.php in %s or any directory above it. Run %s composer install in the project.", fsguard.Canonical(start), invoked)
		}
	}
}
