#!/usr/bin/env python3
"""The drupal.org release node of a version tag. Packagist takes each
drupal/drupack version from one, and drupal.org has no API that creates it.

    python3 build/release/release-node.py check            stops while Packagist lists no release for the highest tag
    python3 build/release/release-node.py notes TAG PHAR   prints the release notes of TAG, as HTML
    python3 build/release/release-node.py upgrades TAG     prints the pins TAG's upstream run moved and their security fixes, as Markdown
    python3 build/release/release-node.py gate SHA         prints auto=true when SHA's moves cross a security fix and the last release is a week old
    python3 build/release/release-node.py entry TAG        prints what the release form takes for TAG, as Markdown
    python3 build/release/release-node.py session          stops when the session no longer opens the release form
    python3 build/release/release-node.py form TAG         prints the fields of the form's second step for TAG
    python3 build/release/release-node.py post TAG         creates the release of TAG

entry and post read the notes from standard input. PHAR is drupalorg-cli, which writes the notes
from the commits since the tag before. notes puts the pins TAG's upstream run moved above them, then
the security releases those moves cross, and upgrades gives the GitHub Release the same two lists.

session, form and post act as nod_bot. DRUPAL_ORG_SESSION holds the Cookie request header of a
browser logged in on www.drupal.org, copied whole from the developer tools' Network tab. The form
has two steps: the first picks the tag and saves nothing, the second saves. form stops between them.
"""

import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from html import escape
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

from upstream import PACKAGIST_METADATA, PHP_RELEASES, bumped, fetch, go_requirements, release_key, version_key

PACKAGE = "drupal/drupack"
HOST = "www.drupal.org"
SITE = f"https://{HOST}/"
# 3624016 is the node of the drupal.org project.
FORM = f"{SITE}node/add/project-release/3624016"
PROJECT = f"{SITE}project/drupack"
RELEASES = f"{PROJECT}/releases/"
# The headings of drupalorg-cli's notes, with the release type each one stands for on the form
# and that type's term on drupal.org.
RELEASE_TYPES = {"Bug": ("Bug fixes", 99), "Feature": ("New features", 98)}
# The line drupalorg-cli leaves for a person to replace.
PLACEHOLDER = "<p><em>Add a summary here</em></p>\n"
# drupalorg-cli credits nod_bot, which files and comments on every issue for nod_.
BOT = '<a href="https://www.drupal.org/u/nod_bot">nod_bot</a>'
OWNER = '<a href="https://www.drupal.org/u/nod_">nod_</a>'
UPGRADES = "Upgraded packages"
FIXES = "Security fixes"
OSV_PACKAGES = Path(__file__).with_name("osv-packages.txt")
OSV_BATCH = "https://api.osv.dev/v1/querybatch"
OSV_RECORD = "https://api.osv.dev/v1/vulns/"
OSV_PAGE = "https://osv.dev/vulnerability/"
# The last release must be this old before a bump with a security fix skips the approval.
CAP = timedelta(days=7)
# An OSV.dev id, such as CVE-2025-0167 or GHSA-47f6-5gq3-vx9c. It ends a link's path.
OSV_ID = re.compile(r"[A-Z][A-Za-z0-9.:_-]*")
# The source of the PHP row, in osv-packages.txt and the unchecked item.
PHP_NET = "php.net"
CONTRIBUTORS = re.compile(r"<h3>Contributors \(\d+\)</h3>\n<p>(.+)</p>\n")
TAG_FIELD = "field_release_vcs_label[und][0][value]"
NOTES_FIELD = "body[und][0][value]"
# drupal.org staff place the requests in their logs by this name.
AGENT = f"drupack-release (+{PROJECT})"
# Drupal ties both to one session, so they are not printed.
HIDDEN = ("form_build_id", "form_token")
# Drupal names a host's session cookie after the host, so new.drupal.org's cookie has another name.
SESSION_NAME = "SSESS" + hashlib.sha256(HOST.encode()).hexdigest()[:32]


class SameSite(urllib.request.HTTPRedirectHandler):
    """Follows a redirect inside the site, such as the no_cache one a session gets. A redirect
    to another host, such as the login's, would carry the session cookie there, so it raises."""

    def redirect_request(self, request, response, code, message, headers, url):
        if not url.startswith(SITE):
            return None
        return super().redirect_request(request, response, code, message, headers, url)


def as_nod_bot(url, sent=None):
    """The body of URL, asked with the session cookie, and with SENT posted as a form when given.
    An expired session answers with a redirect to the login's host, which stops the run."""
    if not url.startswith(SITE):
        sys.exit(f"{url} is outside {SITE}, and the session cookie goes nowhere else.")
    session = os.environ["DRUPAL_ORG_SESSION"]
    # A person pastes this value, so its form is checked. The value itself is never printed.
    if not re.fullmatch(rf"[ -~]*\b{SESSION_NAME}=[\w-]+(;[ -~]*)?", session):
        sys.exit(f"DRUPAL_ORG_SESSION holds {len(session)} characters and no {HOST} session cookie, "
                 f"{SESSION_NAME}=<value>.")
    request = urllib.request.Request(url, data=sent and urllib.parse.urlencode(sent).encode(),
                                     headers={"Cookie": session, "User-Agent": AGENT})
    try:
        with urllib.request.build_opener(SameSite).open(request, timeout=60) as response:
            return response.read().decode()
    except urllib.error.HTTPError as error:
        sys.exit(f"{error.url} answered {error.code}, towards {error.headers.get('Location')}.")


class Forms(HTMLParser):
    """Every form of a page as {"id", "action", "controls"}, each control with its attributes and its options."""

    def __init__(self, page):
        super().__init__()
        self.forms = []
        self.textarea = False
        self.feed(page)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag == "form":
            self.forms.append({"id": attributes.get("id"), "action": attributes.get("action"), "controls": []})
        elif tag in ("input", "select", "textarea", "button") and self.forms:
            self.forms[-1]["controls"].append({"tag": tag, "options": [], **attributes})
            self.textarea = tag == "textarea"
        elif tag == "option" and self.forms:
            self.forms[-1]["controls"][-1]["options"].append(attributes)

    def handle_data(self, data):
        if self.textarea:
            control = self.forms[-1]["controls"][-1]
            control["value"] = control.get("value", "") + data

    def handle_endtag(self, tag):
        self.textarea = False


def accepted(page):
    """PAGE, unless it refuses a form. Drupal answers a refused form with a page that states why."""
    refusal = re.search(r'<div class="messages error">(.*?)</div>', page, re.DOTALL)
    if refusal:
        reason = re.sub(r"(<[^>]+>|\s)+", " ", refusal.group(1)).strip(" .")
        sys.exit(f"drupal.org refused the form: {reason}.")
    return page


def release_form(page):
    for form in Forms(accepted(page)).forms:
        if form["id"] == "project-release-node-form":
            return form
    sys.exit("drupal.org gave a page with no release form.")


def filled(form):
    """What a browser sends for FORM before a button is pressed."""
    sent = {}
    for control in form["controls"]:
        kind = control.get("type", control["tag"])
        if control["tag"] == "select":
            sent.update((control["name"], option.get("value", "")) for option in control["options"] if "selected" in option)
        elif kind in ("checkbox", "radio"):
            if "checked" in control:
                sent[control["name"]] = control.get("value", "on")
        elif kind not in ("submit", "image", "button", "file"):
            sent[control["name"]] = control.get("value", "")
    return sent


def second_step(tag):
    """The form's second step for TAG, or None when the first step does not offer TAG.
    The first step offers the tags that have no release."""
    first = release_form(as_nod_bot(FORM))
    offered = [option.get("value") for control in first["controls"] if control.get("name") == TAG_FIELD
               for option in control["options"]]
    if tag not in offered:
        return None
    return release_form(as_nod_bot(FORM, {**filled(first), TAG_FIELD: tag, "op": "Next"}))


def describe(form):
    lines = [f"form {form['id']} -> {form['action']}"]
    for control in form["controls"]:
        value = "(hidden)" if control.get("name") in HIDDEN else control.get("value")
        lines.append(f"  {control['tag']} {control.get('type', '')} name={control.get('name')} value={value!r}"
                     f"{' checked' if 'checked' in control else ''}")
        lines.extend(f"    option {option.get('value')!r}{' selected' if 'selected' in option else ''}"
                     for option in control["options"])
    return "\n".join(lines)


def unlisted(tags, listed):
    highest = max(tags, key=release_key)
    return None if highest in listed else highest


def previous(tags, tag):
    return max((other for other in tags if release_key(other) < release_key(tag)), key=release_key)


def credited(notes):
    def owner(match):
        names = list(dict.fromkeys(OWNER if name == BOT else name for name in match.group(1).split(", ")))
        return f"<h3>Contributors ({len(names)})</h3>\n<p>{', '.join(names)}</p>\n"
    return CONTRIBUTORS.sub(owner, notes, count=1)


def moved(tag):
    """The source, old value and new value of each pin the upstream run moved in TAG's commit,
    whose body holds the run's summary."""
    body = subprocess.run(["git", "log", "-1", "--format=%b", tag], check=True, capture_output=True, text=True).stdout
    return bumped(body)


def move(source, old, new):
    return f"{source} {old} to {new}"


def php_security(old, new):
    """The ChangeLog link of each PHP release after OLD, up to NEW, that php.net tags security."""
    line = ".".join(new.split(".")[:2])
    # php.net's answer is remote input. max=-1 lists every release of the line.
    releases = json.loads(fetch(f"{PHP_RELEASES}{line}&max=-1"))
    if not (isinstance(releases, dict) and new in releases and all(
            re.fullmatch(rf"{re.escape(line)}\.[0-9]+", version) and isinstance(release, dict)
            and isinstance(release.get("tags"), list) for version, release in releases.items())):
        raise ValueError(f"php.net gave no valid release list for PHP {line}")
    crossed = sorted((version for version, release in releases.items() if "security" in release["tags"]
                      and version_key(old) < version_key(version) <= version_key(new)), key=version_key)
    return [(version, f"https://www.php.net/ChangeLog-{line.split('.')[0]}.php#{version}") for version in crossed]


def php_fixes(rows):
    return [(move(*row), links) for row in rows if (links := php_security(row[1], row[2]))]


def osv_answer(url, body=None):
    """OSV.dev's answer at URL, as a dict. The answer is remote input."""
    answer = json.loads(fetch(url, body and json.dumps(body).encode()))
    if not isinstance(answer, dict):
        raise ValueError(f"{url} answered no object")
    return answer


def osv_list(value, key):
    """VALUE's KEY, a list of objects in each OSV.dev answer that holds it."""
    found = value.get(key, [])
    if not isinstance(found, list) or not all(isinstance(item, dict) for item in found):
        raise ValueError(f"OSV.dev gave a malformed {key} list")
    return found


def osv_ids(result):
    """The ids of one query's result. A result that holds a next page or an error is cut short."""
    vulns = osv_list(result, "vulns")
    if result.keys() - {"vulns"} or not all(isinstance(vuln.get("id"), str) and OSV_ID.fullmatch(vuln["id"]) for vuln in vulns):
        raise ValueError("OSV.dev gave a partial or malformed id list")
    return {vuln["id"] for vuln in vulns}


def osv_record(vuln):
    """VULN's id with its aliases, or None when OSV.dev has withdrawn it."""
    record = osv_answer(OSV_RECORD + vuln)
    aliases = record.get("aliases", [])
    if record.get("id") != vuln or not isinstance(aliases, list) or not all(
            isinstance(alias, str) and OSV_ID.fullmatch(alias) for alias in aliases):
        raise ValueError(f"OSV.dev gave no valid record for {vuln}")
    return None if "withdrawn" in record else {vuln, *aliases}


def tag(template, value):
    return re.sub(r"\{(_?)\}", lambda match: value.replace(".", match.group(1)) if match.group(1) else value, template)


def osv_row(row, candidates, new):
    """ROW's item: the advisories its old value matches and its new value leaves, one per alias group,
    by its CVE when it has one."""
    asked = sorted(candidates | new)
    # A GIT row can match a hundred advisories, at a quarter second per record read.
    with ThreadPoolExecutor(8) as pool:
        records = dict(zip(asked, pool.map(osv_record, asked)))
    # An advisory whose id or alias the new value still matches did not get fixed.
    still = set(new).union(*filter(None, (records[vuln] for vuln in new)))
    groups = []
    for vuln in sorted(candidates):
        ids = records[vuln]
        if ids is None or ids & still:
            continue
        joined = [group for group in groups if group[0] & ids]
        groups = [group for group in groups if group not in joined] + [
            (ids.union(*(group[0] for group in joined)), min([vuln, *(group[1] for group in joined)]))]
    links = sorted((min((i for i in ids if i.startswith("CVE-")), default=first), OSV_PAGE + first) for ids, first in groups)
    return (move(*row), links) if links else None


def osv_fixes(checks):
    """One item per row whose old value OSV.dev matches to an advisory its new value leaves."""
    queries = [{"package": {"ecosystem": ecosystem, "name": name}, "version": tag(template, value)}
               for (source, old, new), (ecosystem, name, template) in checks for value in (old, new)]
    results = osv_list(osv_answer(OSV_BATCH, {"queries": queries}), "results")
    if len(results) != len(queries):
        raise ValueError("OSV.dev answered another number of queries")
    pairs = ((row, osv_ids(results[2 * index]), osv_ids(results[2 * index + 1])) for index, (row, _) in enumerate(checks))
    return [item for row, old, new in pairs if old - new and (item := osv_row(row, old - new, new))]


def osv_packages():
    """Each summary row's map line, split into its source and the source's arguments."""
    lines = (line.split(": ", 1) for line in OSV_PACKAGES.read_text().splitlines() if line and not line.startswith("#"))
    return {row: source.split() for row, source in lines}


def package(packages, modules, source):
    """SOURCE's map line. A launcher Go module with no line is its own Go package."""
    return ["Go", source, "{}"] if source in modules and source not in packages else packages[source]


def security_fixes(rows):
    """Each move that crosses a security fix, with its links, then one item per source that did not answer."""
    packages, modules = osv_packages(), go_requirements()
    checks = [(row, package(packages, modules, row[0])) for row in rows]
    php = [row for row, line in checks if line == [PHP_NET]]
    # A row whose old value is none added its source, so it fixed nothing.
    osv = [(row, line) for row, line in checks if line[0] not in (PHP_NET, "none") and row[1] != "none"]
    items, silent = [], []
    for name, fixes, pending in ((PHP_NET, php_fixes, php), ("OSV.dev", osv_fixes, osv)):
        try:
            items += fixes(pending) if pending else []
        # A remote answer nested past Python's recursion limit raises RecursionError from json.
        except (OSError, ValueError, RecursionError, http.client.HTTPException):
            silent.append(name)
    return items + [(f"Security fixes unchecked: {name} did not answer", []) for name in silent]


def html_item(text, links):
    anchors = ", ".join(f'<a href="{escape(url)}">{escape(label)}</a>' for label, url in links)
    return f"<li>{escape(text)}{': ' + anchors if anchors else ''}</li>\n"


def markdown_text(text):
    # GitHub renders the HTML and the Markdown a release body holds.
    return re.sub(r"([\\`*_\[\]])", r"\\\1", escape(text))


def markdown_item(text, links):
    targets = ", ".join(f"[{markdown_text(label)}]({url})" for label, url in links)
    return f"- {markdown_text(text)}{': ' + targets if targets else ''}\n"


# Each item is a text and its links. The texts reached the commit body from php.net, the Go
# proxy and other remote sources.
def html_section(heading, items):
    return f"<h3>{heading}</h3>\n<ul>\n{''.join(html_item(*item) for item in items)}</ul>\n" if items else ""


def markdown_section(heading, items):
    return f"## {heading}\n\n{''.join(markdown_item(*item) for item in items)}\n" if items else ""


def sections(rows, section):
    return section(UPGRADES, [(move(*row), []) for row in rows]) + section(FIXES, security_fixes(rows))


def release_types(notes):
    return [release_type for heading, release_type in RELEASE_TYPES.items() if f"<h4>{heading}</h4>" in notes]


def form_entry(tag, notes):
    return "\n".join([
        f"### drupal.org release for {tag}",
        "",
        "The `node` job posts this release. When it fails, the same by hand:",
        "",
        f"1. Open the [release form]({FORM}) and pick the tag `{tag}`.",
        f"2. Release type: {', '.join(name for name, term in release_types(notes)) or 'none'}.",
        "3. Paste the notes.",
        "",
        "```html",
        notes.strip(),
        "```",
    ])


def git_tags():
    return subprocess.run(["git", "tag", "--list"], check=True, capture_output=True, text=True).stdout.split()


def check():
    entries = json.loads(fetch(f"{PACKAGIST_METADATA}{PACKAGE}.json"))["packages"][PACKAGE]
    tag = unlisted(git_tags(), [entry["version"] for entry in entries])
    if tag is not None:
        sys.exit(f"Packagist lists no {PACKAGE} {tag}. Create its release at {FORM}. "
                 f"The notes job of the Upstream run that tagged {tag} holds the text to paste.")


def notes(tag, phar):
    changes = subprocess.run(["php", phar, "mrn", previous(git_tags(), tag), tag, "--format=html"],
                             check=True, capture_output=True, text=True).stdout
    print(sections(moved(tag), html_section) + credited(changes), end="")


def upgrades(tag):
    print(sections(moved(tag), markdown_section), end="")


def gate(sha):
    """Prints auto=true when the moves in SHA's commit cross a security fix and the highest tag's
    GitHub release is CAP old, and the reason to standard error. A tag with no release raises."""
    items = security_fixes(moved(sha))
    tag = max(git_tags(), key=release_key)
    published = json.loads(fetch(f"{os.environ['GITHUB_API']}/releases/tags/{tag}"))["published_at"]
    age = datetime.now(timezone.utc) - datetime.fromisoformat(published.replace("Z", "+00:00"))
    auto = str(any(links for _, links in items) and age >= CAP).lower()
    for move, links in items:
        print(f"- {move}" + (f": {len(links)} advisories" if links else ""), file=sys.stderr)
    print(f"\n{tag} was released {age.days} days ago. auto={auto}", file=sys.stderr)
    print(f"auto={auto}")


def entry(tag):
    print(form_entry(tag, sys.stdin.read()))


def session():
    release_form(as_nod_bot(FORM))


def form(tag):
    second = second_step(tag)
    print(describe(second) if second else f"The form offers no {tag}.")


def post(tag):
    """Creates the release of TAG and reads it back. A tag the form no longer offers has its
    release, so nothing is posted for it and a second run of one release changes nothing."""
    text = sys.stdin.read().replace(PLACEHOLDER, "")
    second = second_step(tag)
    if second:
        ticked = {f"taxonomy_vocabulary_7[und][{term}]": term for name, term in release_types(text)}
        accepted(as_nod_bot(FORM, {**filled(second), **ticked, NOTES_FIELD: text, "op": "Save"}))
    as_nod_bot(f"{RELEASES}{tag}")
    print(f"{RELEASES}{tag}")


COMMANDS = {"check": check, "notes": notes, "upgrades": upgrades, "gate": gate, "entry": entry, "session": session, "form": form, "post": post}

if __name__ == "__main__":
    COMMANDS[sys.argv[1]](*sys.argv[2:])
