"""GitHub pull requests: the `gh` CLI (its own login) or a token from the environment / Keychain."""
import json
import os
import shutil
import threading
import time
import urllib.parse
import urllib.request

from agent_bay.providers import pick
from agent_bay.providers.gitlab import keychain_secret
from agent_bay.util import sh


class GitHub:
    name = "github"
    label = "PR"

    def __init__(self, conf):
        self.conf = conf
        self.host = conf.get("host") or "github.com"
        default_api = "https://api.github.com" if self.host == "github.com" else f"https://{self.host}/api/v3"
        self.api = (conf.get("api_url") or default_api).rstrip("/")
        self.hosts = {self.host, *conf.get("aliases", [])}
        self._token = None
        self._lock = threading.Lock()

    def matches(self, host):
        return host in self.hosts

    def token(self):
        with self._lock:
            if self._token is None:
                env = self.conf.get("token_env") or "GITHUB_TOKEN"
                tok = os.environ.get(env, "").strip() or os.environ.get("GH_TOKEN", "").strip()
                self._token = tok or keychain_secret(self.conf.get("keychain_service"))
        return self._token

    def _query(self, project):
        return f"repos/{project}/pulls?" + urllib.parse.urlencode(
            {"state": "all", "per_page": 20, "sort": "updated", "direction": "desc"})

    def _fetch(self, project, branch):
        owner = project.split("/", 1)[0]
        path = self._query(project) + "&" + urllib.parse.urlencode({"head": f"{owner}:{branch}"})
        tok = self.token()
        if tok:
            req = urllib.request.Request(f"{self.api}/{path}", headers={
                "Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"})
            last = None
            for attempt in range(3):
                try:
                    with urllib.request.urlopen(req, timeout=20) as r:
                        return json.load(r), None
                except Exception as e:  # noqa: BLE001 - report the type only, never headers
                    last = type(e).__name__ + (f" {getattr(e, 'code', '')}" if hasattr(e, "code") else "")
                    if attempt < 2:
                        time.sleep(1 + attempt)
            return None, last
        if self.conf.get("use_gh", True) and shutil.which("gh"):
            cmd = ["gh", "api", path] + ([] if self.host == "github.com" else ["--hostname", self.host])
            rc, out = sh(cmd, timeout=60, env=dict(os.environ, GH_PROMPT_DISABLED="1"))
            if rc != 0:
                return None, "gh api failed (gh auth status?)"
            try:
                return json.loads(out), None
            except ValueError:
                return None, "gh api returned non-JSON"
        return None, "no GitHub token (env, Keychain) and no gh CLI"

    def lookup(self, project, branch):
        prs, err = self._fetch(project, branch)
        if err:
            return {"state": "error", "error": err}
        if not prs:
            return {"state": "none"}

        def state(p):
            if p.get("state") == "open":
                return "opened"
            return "merged" if p.get("merged_at") else "closed"

        p = pick(prs, state)
        return {"state": state(p), "iid": p.get("number"), "ref": f"PR #{p.get('number')}", "url": p.get("html_url"),
                "sha": (p.get("head") or {}).get("sha"), "target": (p.get("base") or {}).get("ref"),
                "count": len(prs)}
