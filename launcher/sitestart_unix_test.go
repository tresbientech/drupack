//go:build unix

package main

import (
	"cmp"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"git.tresbien.tech/tresbientech/drupack/launcher/internal/cache"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/fsguard"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/localtls"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/payload"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/siteconfig"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/state"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/state/statetest"
)

// The stub stands in for the runtime: it answers Drush's user:login with stdout,
// and with stderr on standard error.
func TestMint(t *testing.T) {
	for _, row := range []struct {
		name, stdout, stderr string
		link, failure        string
	}{
		{"the link Drush mints at the URL", "http://localhost:3787/user/reset/1/abc\n", "", "http://localhost:3787/user/reset/1/abc", ""},
		{"the reason Drush gave when it mints no link", "", "Account is\nblocked", "", "Account is blocked"},
		{"a link that does not start with the URL", "http://elsewhere/user/reset/1/abc", "", "", ""},
		{"a link on a longer port", "http://localhost:37870/user/reset/1/abc", "", "", ""},
		{"a link naming the URL as its user", "http://localhost:3787@elsewhere/user/reset/1/abc", "", "", ""},
	} {
		stub := filepath.Join(t.TempDir(), "runtime")
		script := "#!/bin/sh\nprintf '%s' '" + row.stdout + "'\nprintf '%s' '" + row.stderr + "' >&2\n"
		if err := os.WriteFile(stub, []byte(script), 0o700); err != nil {
			t.Fatal(err)
		}
		link, failure, err := mint(Facts{Launch: Launch{Args: []string{"SITE"}, Entry: stub}, URL: "http://localhost:3787"}, t.TempDir())
		if link != row.link || failure != row.failure || err != nil {
			t.Errorf("%s: mint = %q, %q, %v", row.name, link, failure, err)
		}
	}
}

// The stub answers Drush's user:login with link, or fails with the text in refused. folder and
// site are the Login row that each prints.
func TestEnter(t *testing.T) {
	const url, link = "http://localhost:3787", "http://localhost:3787/user/reset/1/x"
	const folder, site = "run ./demo drush user:login --uri=" + url, "run ./demo drush --data-dir '/srv/my site' user:login /admin/dashboard"
	const lan = "No browser opens: 0.0.0.0:3787 accepts other computers over plain HTTP. Sign in from another computer only through a TLS proxy.\n"
	for _, row := range []struct {
		name                       string
		alone, noBrowser           bool
		bind, link, refused        string
		install, refusal           string
		folder, site, page, reason string
		noPage                     string
	}{
		{name: "a link", link: link, folder: link, site: link, page: link},
		{name: "a link on every interface", bind: "0.0.0.0", link: link, folder: link, site: link, noPage: lan},
		{name: "a link with --no-browser", noBrowser: true, link: link, folder: link, site: link},
		{name: "nobody watches", alone: true, link: link, folder: folder, site: site},
		{name: "nobody watches every interface", alone: true, bind: "0.0.0.0", link: link, folder: folder, site: site},
		{name: "no database", refused: "Unable to bootstrap Drupal.", folder: folder, site: site, page: url, reason: "No login link: Unable to bootstrap Drupal.\n"},
		{name: "a silent refusal on every interface", bind: "0.0.0.0", folder: folder, site: site, reason: "No login link.\n", noPage: lan},
		{name: "a blocked uid 1", refused: "Account admin is blocked and thus cannot login. The user:unblock command may be helpful.",
			folder: "run ./demo drush user:login --name=NAME --uri=" + url, site: "run ./demo drush --data-dir '/srv/my site' user:login --name=NAME /admin/dashboard", page: url},
		{name: "no Drush", refusal: "it has no Drush", page: url, reason: "No login link: it has no Drush.\n"},
		{name: "not installed", install: url + "/core/install.php", page: url + "/core/install.php"},
		{name: "not installed on every interface", bind: "0.0.0.0", install: url + "/core/install.php", noPage: lan},
	} {
		if row.alone && payload.Terminal(os.Stdin) {
			continue
		}
		for engine, login := range map[bool]string{true: row.folder, false: row.site} {
			bind := cmp.Or(row.bind, "127.0.0.1")
			l := Launch{Args: []string{"./demo"}, Invoked: "./demo", Engine: engine, ConsoleOwned: !row.alone,
				Entry: fakeRuntime(t, "printf '%s' '"+row.link+"'\nprintf '%s' '"+row.refused+"' >&2\n[ -n '"+row.link+"' ]")}
			f := Facts{Launch: l, Data: "/srv/my site", URL: url}
			var in entrance
			var err error
			reason := printed(t, &os.Stderr, func() {
				in, err = enter(f, command{options: options{NoBrowser: row.noBrowser}}, startPlan{Bind: bind, Port: 3787}.address(), t.TempDir(), row.install, row.refusal)
			})
			want := rowText([][2]string{{"URL:", url}, {"Login:", login}, {"Install:", row.install}}) + row.noPage
			if got := in.summary(); got != want || in.page != row.page || reason != row.reason || err != nil {
				t.Errorf("%s, engine %t: summary %q, page %q, printed %q, %v; want %q, %q, %q", row.name, engine, got, in.page, reason, err, want, row.page, row.reason)
			}
		}
	}
}

// A buffered operation that fails always gives the reader a line: the child's
// refusal, or the run's error when the child printed none or never ran.
func TestOperateNamesTheCauseOfASilentFailure(t *testing.T) {
	folder := t.TempDir()
	for _, row := range []struct {
		name, script, want string
	}{
		{"refusal", "#!/bin/sh\necho 'No Drupal here.' >&2\nexit 1\n", "No Drupal here."},
		{"silent", "#!/bin/sh\nexit 3\n", "operate.php check: exit status 3"},
		{"absent", "", "operate.php check: fork/exec " + filepath.Join(folder, "absent") + ": no such file or directory"},
	} {
		stub := filepath.Join(folder, row.name)
		if row.script != "" {
			if err := os.WriteFile(stub, []byte(row.script), 0o700); err != nil {
				t.Fatal(err)
			}
		}
		var record struct{}
		if err := operate(Launch{Entry: stub}, nil, &record, false, "check", "site"); err == nil || err.Error() != row.want {
			t.Errorf("%s: operate = %v, want %q", row.name, err, row.want)
		}
	}
}

func overlapError(files, data string) string {
	return "The Files directory " + files + " overlaps private Site data in " + data + ". Point " + filepath.Join(data, "files") + " at another folder."
}

func linkFolder(t *testing.T, target, path string) {
	t.Helper()
	if err := os.MkdirAll(target, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, path); err != nil {
		t.Fatal(err)
	}
}

func siteDataIn(t *testing.T, root string) string {
	t.Helper()
	data := filepath.Join(root, "data")
	if err := os.Mkdir(data, 0o700); err != nil {
		t.Fatal(err)
	}
	return data
}

// A default macOS volume ignores letter case, and a Linux one does not.
func TestSiteDirsRefuseAnotherCaseOfAPrivateFolder(t *testing.T) {
	for _, target := range []string{"DATA", "data/PRIVATE", "data/APP/web"} {
		root := realDir(t)
		data := siteDataIn(t, root)
		if _, err := os.Stat(filepath.Join(root, "DATA")); err != nil {
			t.Skip("this volume tells letter case apart")
		}
		linkFolder(t, filepath.Join(root, filepath.FromSlash(target)), filepath.Join(data, "files"))
		if _, _, err := siteDirs(data, "", false); err == nil || !strings.Contains(err.Error(), "overlaps private Site data") {
			t.Errorf("%s: error = %v", target, err)
		}
	}
}

func TestSiteDirsKeepPrivateDataOutOfPublicFiles(t *testing.T) {
	below := func(names ...string) func(*testing.T, string, string) string {
		return func(_ *testing.T, _, data string) string {
			return filepath.Join(append([]string{data}, names...)...)
		}
	}
	for _, row := range []struct {
		name    string
		target  func(t *testing.T, root, data string) string
		refused string // the resolved files folder a refusal names, relative to root
	}{
		{"Site data itself", below(), "data"},
		{"the folder above Site data", func(_ *testing.T, root, _ string) string { return root }, "."},
		{"the runtime folder", below("runtime"), "data/runtime"},
		{"the private folder", below("private"), "data/private"},
		{"below the private folder", below("private", "public"), "data/private/public"},
		{"the tmp folder", below("tmp"), "data/tmp"},
		{"the config folder", below("config"), "data/config"},
		{"the logs folder", below("logs"), "data/logs"},
		{"the static folder of a site without one", below("static"), "data/static"},
		{"below the application", below("app", "web"), "data/app/web"},
		{"the previous application", below(".previous-app"), "data/.previous-app"},
		{"the staged application", below(".staging-app"), "data/.staging-app"},
		{"a chain of links to the private folder", func(t *testing.T, root, data string) string {
			path := filepath.Join(root, "public")
			linkFolder(t, filepath.Join(data, "private"), path)
			return path
		}, "data/private"},
		{"a folder holding the target of a private link", func(t *testing.T, root, data string) string {
			linkFolder(t, filepath.Join(root, "public", "secret"), filepath.Join(data, "private"))
			return filepath.Join(root, "public")
		}, "public"},
		{"another folder in Site data", below("public"), ""},
		{"a folder whose name starts with a private one", below("private-public"), ""},
		{"a folder outside Site data", func(_ *testing.T, root, _ string) string { return filepath.Join(root, "public") }, ""},
	} {
		t.Run(row.name, func(t *testing.T) {
			root := realDir(t)
			data := siteDataIn(t, root)
			target := row.target(t, root, data)
			linkFolder(t, target, filepath.Join(data, "files"))
			files, _, err := siteDirs(data, "", false)
			if row.refused == "" {
				if err != nil {
					t.Fatalf("siteDirs refused a public folder: %v", err)
				}
				if files != target {
					t.Errorf("files = %s, want %s", files, target)
				}
				if _, err := os.Stat(filepath.Join(target, "translations")); err != nil {
					t.Error(err)
				}
				return
			}
			refused := filepath.Join(root, filepath.FromSlash(row.refused))
			if want := overlapError(refused, data); err == nil || err.Error() != want {
				t.Errorf("error = %v, want %q", err, want)
			}
			if _, err := os.Stat(filepath.Join(refused, "translations")); !os.IsNotExist(err) {
				t.Errorf("the refusal wrote through the link: %v", err)
			}
		})
	}
}

func TestSiteDirsCreateTheirOwnFilesFolder(t *testing.T) {
	data := siteDataIn(t, realDir(t))
	files, _, err := siteDirs(data, "", false)
	if want := filepath.Join(data, "files"); err != nil || files != want {
		t.Errorf("siteDirs = %s, %v, want %s", files, err, want)
	}
}

func TestSiteDirsRefuseADanglingFilesLink(t *testing.T) {
	root := realDir(t)
	data := siteDataIn(t, root)
	gone := filepath.Join(root, "gone")
	if err := os.Symlink(gone, filepath.Join(data, "files")); err != nil {
		t.Fatal(err)
	}
	if _, _, err := siteDirs(data, "", false); err == nil {
		t.Error("siteDirs accepted a dangling link")
	}
	if _, err := os.Stat(gone); !os.IsNotExist(err) {
		t.Errorf("the refusal created the link's target: %v", err)
	}
}

func overlappingRecord(recorded, files string) string {
	return "This Site data keeps its public files in " + recorded + ", which overlaps private Site data. Move the uploads into " + files +
		", then delete " + filepath.Join(filepath.Dir(files), "listener") + "."
}

func TestSiteDirsFollowARecordedFilesFolder(t *testing.T) {
	folder := func(t *testing.T, path string) {
		t.Helper()
		if err := os.Mkdir(path, 0o700); err != nil {
			t.Fatal(err)
		}
	}
	for _, row := range []struct {
		name    string
		prepare func(t *testing.T, files, outside string) (recorded string)
		want    func(files, outside string) string
	}{
		{"a link to the recorded folder", func(t *testing.T, files, outside string) string {
			linkFolder(t, outside, files)
			return outside
		}, nil},
		{"a record naming the files folder", func(t *testing.T, files, _ string) string {
			folder(t, files)
			return files
		}, nil},
		{"a recorded folder moved into the files folder", func(t *testing.T, files, outside string) string {
			folder(t, files)
			return outside
		}, nil},
		{"a recorded folder with no link", func(t *testing.T, _, outside string) string {
			folder(t, outside)
			return outside
		}, func(files, outside string) string {
			return "This Site data keeps its public files in " + outside + ". Link them, then run this again: " + linkCommand(outside, files, false)
		}},
		{"another folder in place of the link", func(t *testing.T, files, outside string) string {
			folder(t, files)
			folder(t, outside)
			return outside
		}, func(files, outside string) string {
			return "This Site data keeps its public files in " + outside + ", and " + files + " is another folder. Move that folder aside, then run: " + linkCommand(outside, files, false)
		}},
		{"a record naming Site data", func(_ *testing.T, files, _ string) string { return filepath.Dir(files) }, func(files, _ string) string {
			return overlappingRecord(filepath.Dir(files), files)
		}},
		{"a record naming a private folder", func(_ *testing.T, files, _ string) string {
			return filepath.Join(filepath.Dir(files), "private")
		}, func(files, _ string) string {
			return overlappingRecord(filepath.Join(filepath.Dir(files), "private"), files)
		}},
		{"neither folder", func(_ *testing.T, _, outside string) string { return outside }, func(files, outside string) string {
			return "This Site data keeps its public files in " + outside + ", which is gone. Restore that folder, or create " + files + "."
		}},
	} {
		t.Run(row.name, func(t *testing.T) {
			root := realDir(t)
			data := siteDataIn(t, root)
			files, outside := filepath.Join(data, "files"), filepath.Join(root, "public")
			recorded := row.prepare(t, files, outside)
			_, before := os.Lstat(files)
			_, _, err := siteDirs(data, recorded, false)
			if row.want == nil {
				if err != nil {
					t.Errorf("siteDirs refused: %v", err)
				}
				return
			}
			if want := row.want(files, outside); err == nil || err.Error() != want {
				t.Errorf("error = %v, want %q", err, want)
			}
			if _, after := os.Lstat(files); os.IsNotExist(before) != os.IsNotExist(after) {
				t.Error("the refusal changed the files folder")
			}
		})
	}
}

func TestLinkCommandQuotesEachPath(t *testing.T) {
	if got, want := linkCommand("/srv/my files", "/data/files", false), `ln -s '/srv/my files' /data/files`; got != want {
		t.Errorf("Unix = %s, want %s", got, want)
	}
	if got, want := linkCommand(`D:\my files`, `C:\data\files`, true), `mklink /J "C:\data\files" "D:\my files"`; got != want {
		t.Errorf("Windows = %s, want %s", got, want)
	}
}

func TestSiteStartRefusesFilesOverSiteDataBeforeRecordingThem(t *testing.T) {
	f := newSite(t, siteconfig.Site{Port: 7225})
	stub := filepath.Join(t.TempDir(), "runtime")
	if err := os.WriteFile(stub, []byte("#!/bin/sh\necho '[]'\n"), 0o700); err != nil {
		t.Fatal(err)
	}
	l := f.launch()
	l.Entry = stub
	t.Chdir(f.cwd)
	linkFolder(t, f.data, filepath.Join(f.data, "files"))
	c := parseLine(t, false, "--foreground", "--host", "localhost", "--data-dir", f.data)
	if err := start(l, c); err == nil || err.Error() != overlapError(f.data, f.data) {
		t.Fatalf("start = %v", err)
	}
	if _, err := os.Stat(filepath.Join(f.data, "listener")); !os.IsNotExist(err) {
		t.Errorf("the refused start recorded a listener: %v", err)
	}
}

func TestSiteDrushRefusesARecordedFilesFolderWithoutItsLink(t *testing.T) {
	f := newSite(t, siteconfig.Site{Port: 7225})
	outside := realDir(t)
	f.record(t, `{"listen":"127.0.0.1:9000","host":"localhost","files-dir":"`+outside+`","scheme":"http"}`)
	_, err := drushPlan(f.launch(), parseDrush(t, false, "--data-dir", f.data, "status"), f.cwd)
	want := "This Site data keeps its public files in " + outside + ". Link them, then run this again: " + linkCommand(outside, filepath.Join(f.data, "files"), false)
	if err == nil || err.Error() != want {
		t.Errorf("error = %v, want %q", err, want)
	}
}

// watched makes l a start that a person watches, over a runtime that stands in for an
// installed site. The runtime answers operate.php, and a mint with a link on port 9000.
// minted is the mint's environment, with its Drush entry as ENTRY, or nil.
func watched(t *testing.T, l *Launch) (minted func() map[string]string) {
	t.Helper()
	seen := filepath.Join(t.TempDir(), "seen")
	l.ConsoleOwned, l.Entry = true, fakeRuntime(t, `case "$2" in *operate.php) echo '{"installed": true}'; exit ;; esac
{ env; echo "ENTRY=$2"; } > '`+seen+`'
echo https://localhost:9000/user/reset/1/x`)
	return func() map[string]string {
		content, err := os.ReadFile(seen)
		if err != nil {
			return nil
		}
		got := environmentOf(Command{Env: strings.Split(strings.TrimSpace(string(content)), "\n")})
		for _, name := range []string{"_", "PWD", "OLDPWD", "SHLVL", "COLUMNS"} {
			delete(got, name)
		}
		return got
	}
}

// mintsAsDrush fails unless minted ran as the reader's own drush command in cwd runs.
func mintsAsDrush(t *testing.T, minted map[string]string, l Launch, c command, cwd string) {
	t.Helper()
	call, err := drushPlan(l, c, cwd)
	if err != nil {
		t.Fatal(err)
	}
	want := environmentOf(call)
	want["ENTRY"] = call.Args[2]
	for name, value := range want {
		if minted[name] != value {
			t.Errorf("the mint ran with %s = %q, want %q", name, minted[name], value)
		}
		delete(minted, name)
	}
	if len(minted) > 0 {
		t.Errorf("the mint also ran with %v", minted)
	}
}

// printed returns what run writes to stream, os.Stdout or os.Stderr.
func printed(t *testing.T, stream **os.File, run func()) string {
	t.Helper()
	read, write, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	before := *stream
	*stream = write
	run()
	*stream = before
	write.Close()
	out, _ := io.ReadAll(read)
	return string(out)
}

// servedSite is a Site data with a writable list, whose server of release holds the lease.
func servedSite(t *testing.T, release string) (siteFixture, Launch, func() map[string]string) {
	t.Helper()
	f := newSite(t, siteconfig.Site{Port: 7225, Mercure: true, Writable: []string{"web/themes/custom"}})
	f.record(t, `{"listen":"127.0.0.1:9000","host":"localhost","scheme":"https"}`)
	put(t, filepath.Join(f.data, "runtime", "ca-bundle.pem"), "roots")
	put(t, filepath.Join(f.data, "mercure_publisher_secret"), "pub")
	put(t, filepath.Join(f.data, "mercure_subscriber_secret"), "sub")
	put(t, filepath.Join(f.data, "app", ".release"), release)
	statetest.HoldLease(t, f.data)
	put(t, state.At(f.data).StopRecordPath(), `{"port":1,"token":"x"}`)
	l := f.launch()
	t.Chdir(f.cwd)
	return f, l, watched(t, &l)
}

// The running server answers at the recorded address, whatever the second start asks for.
func TestASiteHandoverMintsAsDrushDoes(t *testing.T) {
	f, l, minted := servedSite(t, "release-1")
	if err := start(l, parseLine(t, false, "--no-browser", "--host", "planned.test", "--data-dir", f.data)); err != nil {
		t.Fatal(err)
	}
	mintsAsDrush(t, minted(), l, parseDrush(t, false, "--data-dir", f.data, "status"), f.cwd)
}

func TestAHandoverToAnotherReleaseMintsNoLink(t *testing.T) {
	f, l, minted := servedSite(t, "release-0")
	var out string
	failure := printed(t, &os.Stderr, func() {
		out = printed(t, &os.Stdout, func() {
			if err := start(l, parseLine(t, false, "--no-browser", "--data-dir", f.data)); err != nil {
				t.Error(err)
			}
		})
	})
	if want := "fixture-site is already serving this Site data.\n\n  URL:     https://localhost:9000/\n"; out != want {
		t.Errorf("printed %q, want %q", out, want)
	}
	if want := "No login link: the running server is from another release. To start this one, first run ./fixture-site stop --data-dir '" + f.data + "'.\n"; failure != want {
		t.Errorf("printed %q on standard error, want %q", failure, want)
	}
	if got := minted(); got != nil {
		t.Errorf("a mint ran with %v", got)
	}
	if release, err := os.ReadFile(filepath.Join(f.data, "app", ".release")); string(release) != "release-0" {
		t.Errorf(".release = %q, %v", release, err)
	}
}

// drupalProject is a project a start serves, with a hub and Drush.
func drupalProject(t *testing.T) engineFixture {
	t.Helper()
	f := newProject(t, `{"extra": {"drupack": {"mercure": true}}}`)
	for _, file := range []string{"web/index.php", "web/core/lib/Drupal.php", cache.DrushScript} {
		put(t, filepath.Join(f.project, filepath.FromSlash(file)), "<?php")
	}
	return f
}

func TestAFolderHandoverMintsAsDrushDoes(t *testing.T) {
	f := drupalProject(t)
	entry := state.FolderEntry(f.root, fsguard.Canonical(f.project), false)
	put(t, filepath.Join(entry.Path(), "ca-bundle.pem"), "roots")
	put(t, filepath.Join(entry.Path(), "mercure_publisher_secret"), "pub")
	put(t, filepath.Join(entry.Path(), "mercure_subscriber_secret"), "sub")
	if err := entry.WriteListener(state.Listener{Listen: "127.0.0.1:9000", Host: "localhost", Scheme: "https"}); err != nil {
		t.Fatal(err)
	}
	statetest.HoldLease(t, entry.Path())
	put(t, entry.StopRecordPath(), `{"port":1,"token":"x"}`)
	l := f.launch()
	minted := watched(t, &l)
	c := parseLine(t, true, "start", f.project)
	c.options.NoBrowser = true
	if err := start(l, c); err != nil {
		t.Fatal(err)
	}
	mintsAsDrush(t, minted(), l, parseDrush(t, true, "status"), f.project)
}

// The start writes its bundle and its hub secrets before it mints.
func TestAnEngineStartMintsAsDrushDoes(t *testing.T) {
	f := drupalProject(t)
	roots := filepath.Join(realDir(t), "roots.pem")
	put(t, roots, "roots")
	l := f.launch()
	l.Parent = append(l.Parent, "DRUPACK_CA_FILE="+roots)
	minted := watched(t, &l)
	e := &engineStart{Facts: Facts{Launch: l}, c: parseLine(t, true, "start", f.project)}
	if _, err := e.check(); err != nil {
		t.Fatal(err)
	}
	plan := startPlan{Bind: "127.0.0.1", Port: 9000, Host: "localhost", Scheme: "https", URL: "https://localhost:9000/"}
	staged, err := e.stage(plan)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(staged.dir.Path(), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := staged.dir.WriteListener(plan.record()); err != nil {
		t.Fatal(err)
	}
	ready, err := e.prepare(plan, localtls.Choice{Source: "test", Root: roots}, "", "", nil)
	if err != nil {
		t.Fatal(err)
	}
	mintsAsDrush(t, minted(), l, parseDrush(t, true, "status"), f.project)
	if want := fsguard.Canonical(staged.dir.Path()) + "/mercure.db"; ready.config.Mercure == nil || ready.config.Mercure.DB != want {
		t.Errorf("the hub = %+v, want the database %s", ready.config.Mercure, want)
	}
}

func TestSiteCheckRefusesACachePathCaddyReadsAsAGlob(t *testing.T) {
	stub := filepath.Join(t.TempDir(), "runtime")
	if err := os.WriteFile(stub, []byte("#!/bin/sh\necho '[]'\n"), 0o700); err != nil {
		t.Fatal(err)
	}
	for _, writable := range [][]string{nil, {"web/themes/custom"}} {
		site := siteconfig.Site{Port: 7225, Writable: writable}
		f := newSite(t, site)
		l := f.launch()
		l.Entry, l.Application = stub, filepath.Join(realDir(t), "site[1]")
		if err := os.Mkdir(l.Application, 0o700); err != nil {
			t.Fatal(err)
		}
		if err := siteconfig.Write(site, l.Application); err != nil {
			t.Fatal(err)
		}
		s := packagedStart{Facts: Facts{Launch: l}, c: parseLine(t, false, "--foreground"), cwd: f.cwd}
		_, err := s.check()
		want := "The cache directory must not contain {, }, [, ], * or ?: " + l.Application
		if writable == nil && (err == nil || err.Error() != want) || writable != nil && err != nil {
			t.Errorf("writable %q: check = %v", writable, err)
		}
	}
}

// The stub answers the check operation, so the site start reaches its brace
// refusals. Each Site data or files path holds a brace typed or behind a link.
func TestSiteStartRefusesBraces(t *testing.T) {
	f := newSite(t, siteconfig.Site{Port: 7225})
	stub := filepath.Join(t.TempDir(), "runtime")
	if err := os.WriteFile(stub, []byte("#!/bin/sh\necho '[]'\n"), 0o700); err != nil {
		t.Fatal(err)
	}
	l := f.launch()
	l.Entry = stub
	braced := filepath.Join(realDir(t), "{client}")
	if err := os.MkdirAll(braced, 0o700); err != nil {
		t.Fatal(err)
	}
	linked := filepath.Join(f.cwd, "linked")
	if err := os.Symlink(braced, linked); err != nil {
		t.Fatal(err)
	}
	linkedFiles := siteDataIn(t, realDir(t))
	linkFolder(t, braced, filepath.Join(linkedFiles, "files"))
	t.Chdir(f.cwd)
	for _, row := range []struct {
		name string
		data string
		want string
	}{
		{"a typed --data-dir", braced, "--data-dir must not contain {, }, [, ], * or ?: " + braced},
		{"a --data-dir link", "linked", "--data-dir must not contain {, }, [, ], * or ?: " + braced},
		{"a files link", linkedFiles, "The Files directory must not contain {, }, [, ], * or ?: " + braced},
	} {
		c := parseLine(t, false, "--foreground", "--host", "localhost", "--data-dir", row.data)
		if err := start(l, c); err == nil || err.Error() != row.want {
			t.Errorf("%s: start = %v, want %q", row.name, err, row.want)
		}
	}
	// A refused start writes no Site data.
	absent := filepath.Join(realDir(t), "open{dir")
	c := parseLine(t, false, "--foreground", "--host", "localhost", "--data-dir", absent)
	if err := start(l, c); err == nil {
		t.Error("start accepted the brace")
	}
	if _, err := os.Stat(absent); !os.IsNotExist(err) {
		t.Errorf("the refused start created %s: %v", absent, err)
	}
}
