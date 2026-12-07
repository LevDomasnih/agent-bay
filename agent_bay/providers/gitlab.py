"""GitLab merge requests via the REST API. Token: env var (token_env), then the macOS Keychain."""
import json
import os
import sys
import threading
import time
import urllib.parse
import urllib.request

from agent_bay.providers import pick
from agent_bay.util import sh


def keychain_secret(service):
    if not (service and sys.platform == "darwin"):
        return ""
    for attempt in range(3):
        rc, out = sh(["security", "find-generic-password", "-s", service, "-w"], timeout=30)
        if rc == 0 and out.strip():
            return out.strip()
        if attempt < 2:
            time.sleep(1 + attempt)
    return ""


class GitLab:
    name = "gitlab"
    label = "MR"

    def __init__(self, conf):
        self.conf = conf
        self.host = conf.get("host") or (urllib.parse.urlparse(conf.get("api_url") or "").hostname or "")
        self.api = (conf.get("api_url") or f"https://{self.host}/api/v4").rstrip("/")
        self.hosts = {self.host, *conf.get("aliases", [])}
        self._token = None
        self._lock = threading.Lock()

    def matches(self, host):
        return host in self.hosts

    def token(self):
        with self._lock:  # lookups run in threads: one Keychain query, not one per thread
            if self._token is None:
                tok = os.environ.get(self.conf.get("token_env") or "GITLAB_TOKEN", "").strip()
                self._token = tok or keychain_secret(self.conf.get("keychain_service"))
        return self._token

    def lookup(self, project, branch):
        tok = self.token()
        if not tok:
            return {"state": "error", "error": "no GitLab token (env or Keychain)"}
        url = (f"{self.api}/projects/{urllib.parse.quote(project, safe='')}/merge_requests?"
               + urllib.parse.urlencode({"source_branch": branch, "state": "all", "per_page": 20,
                                         "order_by": "updated_at"}))
        req = urllib.request.Request(url, headers={"PRIVATE-TOKEN": tok})
        mrs = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    mrs = json.load(r)
                break
            except Exception as e:  # noqa: BLE001 - report the type only, never headers
                err = type(e).__name__ + (f" {getattr(e, 'code', '')}" if hasattr(e, "code") else "")
                if attempt == 2:
                    return {"state": "error", "error": err}
                time.sleep(1 + attempt)
        if not mrs:
            return {"state": "none"}

        def state(m):
            return "opened" if m.get("state") == "locked" else m.get("state")

        m = pick(mrs, state)
        return {"state": state(m), "iid": m.get("iid"), "ref": f"MR !{m.get('iid')}", "url": m.get("web_url"),
                "sha": m.get("sha"), "target": m.get("target_branch"), "count": len(mrs)}
