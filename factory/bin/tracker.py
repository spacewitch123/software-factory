"""Where the factory's issues live: GitHub issues or Linear.

`factory/bin/job` talks to issues only through `tracker(config)`. Code, branches
and pull requests stay on GitHub either way; only the queue, the issue's
comments and its labels move.

Every tracker returns issues in one shape:

    {"key": "12" | "ENG-123", "ref": "#12" | "ENG-123", "title", "url", "body",
     "open": bool, "labels": {names},
     "author": {"id", "name"} | None,
     "comments": [{"author": {"id", "name"} | None, "body", "created"}]}

Linear needs LINEAR_API_KEY (a personal API key) in the environment and
`linear.team` (the team key, e.g. ENG) in config.json. When the team holds
several products, set `linear.project` to this repo's Linear project name, so
the factory only takes that project's issues.
"""

import json
import os
import re
import subprocess
import urllib.error
import urllib.request

MARKER = "<!-- factory -->"
# Factory comments start with one of these headings (see factory/bin/job).
HEADING = "### Factory"


class TrackerError(Exception):
    pass


def tracker(config):
    kind = config.get("tracker", "github")
    if kind == "github":
        return GitHub(config)
    if kind == "linear":
        return Linear(config)
    raise TrackerError(f"config.json tracker is {kind!r}: use github or linear")


# ---- GitHub issues ----------------------------------------------------------


class GitHub:
    name = "GitHub"
    closes_issue_on_merge = True  # "Closes #n" in the PR body does it

    def __init__(self, config):
        self.labels = config["labels"]
        self._operator = None

    def _gh(self, *args):
        res = subprocess.run(["gh", *args], capture_output=True, text=True)
        if res.returncode != 0:
            raise TrackerError(f"`gh {' '.join(args)}` failed: {(res.stderr or res.stdout).strip()}")
        return res.stdout

    def valid_key(self, key):
        return str(key).isdigit()

    def ref(self, key):
        return f"#{key}"

    def operator(self):
        if self._operator is None:
            login = self._gh("api", "user", "--jq", ".login").strip()
            self._operator = {"id": login, "name": login}
        return self._operator

    def is_factory(self, c):
        return c["body"].startswith(MARKER)

    def strip_marker(self, body):
        return body.removeprefix(MARKER).lstrip("\n")

    def fetch(self, key):
        i = json.loads(self._gh("issue", "view", str(key), "--json",
                                "number,title,body,author,labels,state,url,comments"))
        person = lambda a: {"id": a["login"], "name": a["login"]} if a else None
        return {
            "key": str(i["number"]), "ref": f"#{i['number']}", "title": i["title"], "url": i["url"],
            "body": i["body"] or "", "open": i["state"] == "OPEN",
            "labels": {l["name"] for l in i["labels"]},
            "author": person(i["author"]),
            "comments": [{"author": person(c["author"]), "body": c["body"], "created": c["createdAt"]}
                         for c in i["comments"]],
        }

    def list_queue(self):
        issues = json.loads(self._gh("issue", "list", "--label", self.labels["queue"], "--state", "open",
                                     "--limit", "200", "--json", "number,title"))
        return [{"key": str(i["number"]), "title": i["title"]} for i in issues]

    def comment(self, key, body, as_factory=True):
        self._gh("issue", "comment", str(key), "--body", f"{MARKER}\n{body}" if as_factory else body)

    def label(self, key, add=(), remove=()):
        args = ["issue", "edit", str(key)]
        if add:
            args += ["--add-label", ",".join(add)]
        if remove:
            args += ["--remove-label", ",".join(remove)]
        self._gh(*args)

    def close(self, key):
        pass

    def create(self, title, body):
        url = self._gh("issue", "create", "--label", self.labels["queue"], "--title", title, "--body", body).strip()
        return url.rsplit("/", 1)[-1]

    def setup_labels(self):
        specs = [(self.labels["queue"], "5319E7", "Build this with the software factory"),
                 (self.labels["needs_info"], "FBCA04", "The factory asked the author a question"),
                 (self.labels["needs_human"], "D93F0B", "The factory needs a human decision on the PR"),
                 (self.labels.get("ready_to_merge", "factory:ready-to-merge"), "0E8A16",
                  "The factory approved the PR: merge it")]
        for name, color, desc in specs:
            self._gh("label", "create", name, "--color", color, "--description", desc, "--force")
            print(f"label {name}")


# ---- Linear -----------------------------------------------------------------


ISSUE_FIELDS = """
  id identifier title description url
  state { type }
  team { id key }
  project { name }
  creator { id displayName name }
  labels { nodes { id name } }
  comments(first: 250) { nodes { body createdAt user { id displayName name } } }
"""


class Linear:
    name = "Linear"
    closes_issue_on_merge = False  # the factory moves it to Done itself

    def __init__(self, config):
        self.labels = config["labels"]
        self.team = (config.get("linear") or {}).get("team")
        if not self.team:
            raise TrackerError('config.json needs "linear": {"team": "<team key, e.g. ENG>"}')
        self.key_env = (config.get("linear") or {}).get("api_key_env", "LINEAR_API_KEY")
        self.project = (config.get("linear") or {}).get("project")
        self._project_id = None
        self._operator = None
        self._team = None
        self._label_ids = {}

    def _api(self, query, **variables):
        token = os.environ.get(self.key_env)
        if not token:
            raise TrackerError(f"{self.key_env} isn't set: create a personal API key in Linear "
                               f"(Settings → Security & access) and export it")
        req = urllib.request.Request(
            "https://api.linear.app/graphql",
            data=json.dumps({"query": query, "variables": variables}).encode(),
            headers={"Content-Type": "application/json", "Authorization": token,
                     "User-Agent": "software-factory"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                out = json.loads(res.read())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            raise TrackerError(f"Linear API {e.code}: {detail}") from None
        except urllib.error.URLError as e:
            raise TrackerError(f"Linear API unreachable: {e.reason}") from None
        if out.get("errors"):
            raise TrackerError("Linear API: " + "; ".join(e.get("message", "?") for e in out["errors"]))
        return out["data"]

    def valid_key(self, key):
        return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9]*-\d+", str(key)))

    def ref(self, key):
        return str(key)

    def operator(self):
        if self._operator is None:
            v = self._api("query { viewer { id displayName name } }")["viewer"]
            self._operator = {"id": v["id"], "name": v["displayName"] or v["name"]}
        return self._operator

    def is_factory(self, c):
        # Linear may drop the HTML marker, so a factory comment is one the
        # operator posted that opens with a factory heading.
        return (c["author"] or {}).get("id") == self.operator()["id"] and \
            self.strip_marker(c["body"]).startswith(HEADING)

    def strip_marker(self, body):
        return body.removeprefix(MARKER).lstrip("\n")

    def team_info(self):
        if self._team is None:
            data = self._api("""query($key: String!) {
              teams(filter: { key: { eq: $key } }) { nodes { id key states { nodes { id name type position } } } }
            }""", key=self.team)
            nodes = data["teams"]["nodes"]
            if not nodes:
                raise TrackerError(f"no Linear team with key {self.team}")
            self._team = nodes[0]
        return self._team

    def _raw(self, key):
        issue = self._api(f"query($id: String!) {{ issue(id: $id) {{ {ISSUE_FIELDS} }} }}", id=str(key))["issue"]
        if not issue:
            raise TrackerError(f"no Linear issue {key}")
        return issue

    def fetch(self, key):
        i = self._raw(key)
        person = lambda u: {"id": u["id"], "name": u["displayName"] or u["name"]} if u else None
        comments = sorted(i["comments"]["nodes"], key=lambda c: c["createdAt"])
        return {
            "key": i["identifier"], "ref": i["identifier"], "title": i["title"], "url": i["url"],
            "body": i["description"] or "", "open": i["state"]["type"] not in {"completed", "canceled"},
            "labels": {l["name"] for l in i["labels"]["nodes"]},
            "author": person(i["creator"]),
            "comments": [{"author": person(c["user"]), "body": c["body"], "created": c["createdAt"]}
                         for c in comments],
            "_id": i["id"],
            "in_scope": i["team"]["key"] == self.team and
                        (not self.project or (i["project"] or {}).get("name") == self.project),
        }

    def list_queue(self):
        data = self._api("""query($team: String!, $label: String!) {
          issues(first: 200, filter: {
            team: { key: { eq: $team } },
            labels: { some: { name: { eq: $label } } },
            state: { type: { nin: ["completed", "canceled"] } }
          }) { nodes { identifier title number project { name } } }
        }""", team=self.team, label=self.labels["queue"])
        nodes = [i for i in data["issues"]["nodes"]
                 if not self.project or (i["project"] or {}).get("name") == self.project]
        nodes.sort(key=lambda i: i["number"])
        return [{"key": i["identifier"], "title": i["title"]} for i in nodes]

    def _label_id(self, name, create=False):
        if name in self._label_ids:
            return self._label_ids[name]
        team_id = self.team_info()["id"]
        data = self._api("""query($name: String!) {
          issueLabels(first: 50, filter: { name: { eq: $name } }) { nodes { id name team { id } } }
        }""", name=name)
        usable = [l for l in data["issueLabels"]["nodes"] if not l["team"] or l["team"]["id"] == team_id]
        if usable:
            # Prefer the team's own label over a workspace one of the same name.
            usable.sort(key=lambda l: l["team"] is None)
            self._label_ids[name] = usable[0]["id"]
        elif create:
            return None
        else:
            raise TrackerError(f"no Linear label {name!r} for team {self.team}: run `factory/bin/job setup-labels`")
        return self._label_ids[name]

    def comment(self, key, body, as_factory=True):
        # A factory comment is recognised by its heading, so nothing to add.
        issue_id = self._raw(key)["id"]
        self._api("""mutation($id: String!, $body: String!) {
          commentCreate(input: { issueId: $id, body: $body }) { success }
        }""", id=issue_id, body=body)

    def label(self, key, add=(), remove=()):
        issue = self._raw(key)
        have = {l["name"] for l in issue["labels"]["nodes"]}
        for name in add:
            if name not in have:
                self._api("mutation($id: String!, $l: String!) { issueAddLabel(id: $id, labelId: $l) { success } }",
                          id=issue["id"], l=self._label_id(name))
        for name in remove:
            if name in have:
                self._api("mutation($id: String!, $l: String!) { issueRemoveLabel(id: $id, labelId: $l) { success } }",
                          id=issue["id"], l=self._label_id(name))

    def close(self, key):
        states = [s for s in self.team_info()["states"]["nodes"] if s["type"] == "completed"]
        if not states:
            raise TrackerError(f"team {self.team} has no completed state")
        done = min(states, key=lambda s: s["position"])
        issue = self._raw(key)
        if issue["state"]["type"] in {"completed", "canceled"}:
            return
        self._api("mutation($id: String!, $s: String!) { issueUpdate(id: $id, input: { stateId: $s }) { success } }",
                  id=issue["id"], s=done["id"])

    def project_id(self):
        if self._project_id is None and self.project:
            data = self._api("""query($name: String!) {
              projects(first: 10, filter: { name: { eq: $name } }) { nodes { id name teams { nodes { key } } } }
            }""", name=self.project)
            ours = [p for p in data["projects"]["nodes"] if self.team in {t["key"] for t in p["teams"]["nodes"]}]
            if not ours:
                raise TrackerError(f"no Linear project {self.project!r} in team {self.team}")
            self._project_id = ours[0]["id"]
        return self._project_id

    def create(self, title, body):
        data = self._api("""mutation($team: String!, $title: String!, $body: String!, $labels: [String!], $project: String) {
          issueCreate(input: { teamId: $team, title: $title, description: $body, labelIds: $labels, projectId: $project }) {
            issue { identifier }
          }
        }""", team=self.team_info()["id"], title=title, body=body,
            labels=[self._label_id(self.labels["queue"])], project=self.project_id())
        return data["issueCreate"]["issue"]["identifier"]

    def setup_labels(self):
        specs = [(self.labels["queue"], "#5319E7", "Build this with the software factory"),
                 (self.labels["needs_info"], "#FBCA04", "The factory asked the author a question"),
                 (self.labels["needs_human"], "#D93F0B", "The factory needs a human decision on the PR"),
                 (self.labels.get("ready_to_merge", "factory:ready-to-merge"), "#0E8A16",
                  "The factory approved the PR: merge it")]
        team_id = self.team_info()["id"]
        for name, color, desc in specs:
            if self._label_id(name, create=True):
                print(f"label {name} (exists)")
                continue
            self._api("""mutation($name: String!, $color: String!, $desc: String!, $team: String!) {
              issueLabelCreate(input: { name: $name, color: $color, description: $desc, teamId: $team }) { success }
            }""", name=name, color=color, desc=desc, team=team_id)
            print(f"label {name}")
