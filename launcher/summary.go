package main

import (
	"cmp"
	"fmt"
	"os"
	"strings"

	"git.tresbien.tech/tresbientech/drupack/launcher/internal/fsguard"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/localtls"
	"git.tresbien.tech/tresbientech/drupack/launcher/internal/state"
)

// logsDir is the folder that holds server.log and caddy.log of dir's background
// server: the folder's cache entry itself, or logs in Site data.
func logsDir(engine bool, dir state.Dir) string {
	if engine {
		return fsguard.Canonical(dir.Path()) + "/"
	}
	return fsguard.Canonical(dir.Path()) + "/logs/"
}

// rowText is an indented line per row that has a value, with the values aligned.
func rowText(rows [][2]string) string {
	width, text := 0, ""
	for _, row := range rows {
		width = max(width, len(row[0]))
	}
	for _, row := range rows {
		if row[1] != "" {
			text += fmt.Sprintf("  %-*s %s\n", width, row[0], row[1])
		}
	}
	return text
}

// entrance is how the reader of a start gets into the site.
type entrance struct {
	// link is the one-time login link, page what the browser opens, and noBrowser why the
	// listener gets none. Each may be "".
	link, page, noBrowser string
	rows                  [][2]string
}

// summary ends with the reason for no browser, which has no label and so stays out of the rows.
func (e entrance) summary(rows ...[2]string) string {
	return rowText(append(e.rows, rows...)) + e.noBrowser
}

// enter returns the entrance of the site that f serves at a. Its Drush runs in directory.
// install is the install address of a site not installed yet, and refusal the reason that
// no link can be minted. The link is a credential: a start nobody watches prints the
// command for one, so no log holds a link.
func enter(f Facts, c command, a Address, directory, install, refusal string) (e entrance, err error) {
	person, login := personPresent(f.Launch), ""
	switch {
	case install != "":
	case refusal != "":
		fmt.Fprintf(os.Stderr, "No login link: %s.\n", refusal)
	default:
		data, name, target, path := "", "", "--uri="+f.URL, []string(nil)
		if !f.Engine {
			data, target, path = dataDirWords(f.Data), dashboard, []string{dashboard}
		}
		if person {
			var failure string
			switch e.link, failure, err = mint(f, directory, path...); {
			case err != nil:
				return e, err
			// Drush's refusal for a blocked uid 1. The reader names the account, and the start
			// prints no account state.
			case strings.Contains(failure, "is blocked and thus cannot login"):
				name = " --name=NAME"
			case e.link == "":
				fmt.Fprintln(os.Stderr, strings.TrimRight("No login link: "+failure, ":. ")+".")
			}
		}
		login = cmp.Or(e.link, fmt.Sprintf("run %s drush%s user:login%s %s", f.Invoked, data, name, target))
	}
	e.rows = [][2]string{{"URL:", f.URL}, {"Login:", login}, {"Install:", install}}
	switch {
	case !person:
	case !localtls.Loopback(a.Bind):
		e.noBrowser = fmt.Sprintf("No browser opens: %s accepts other computers over plain HTTP. Sign in from another computer only through a TLS proxy.\n", a.Listen)
	case !c.options.NoBrowser:
		e.page = cmp.Or(e.link, install, f.URL)
	}
	return e, nil
}

// shown is path as a summary prints it, with the home directory written as ~.
func (l Launch) shown(path string) string {
	// A process started with no HOME, such as a systemd unit, has no home to shorten.
	home, _ := os.UserHomeDir()
	return shownPath(home, path, l.FoldCase)
}

// shownPath writes home as ~ when path is home or sits under it. A home at the
// filesystem root shortens nothing. fold compares whatever the case, as Windows does.
func shownPath(home, path string, fold bool) string {
	home = strings.TrimSuffix(fsguard.Canonical(home), "/")
	canonical := fsguard.Canonical(path)
	if home == "" || len(canonical) < len(home) {
		return path
	}
	head, rest := canonical[:len(home)], canonical[len(home):]
	same := head == home || fold && strings.EqualFold(head, home)
	if !same || rest != "" && rest[0] != '/' {
		return path
	}
	return "~" + rest
}
