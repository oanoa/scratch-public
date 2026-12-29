# ruff: noqa: INP001 — a script's part, and no package
"""How the trial's jobs ask the vault and GitHub, and how they note what came (#15).

No proof and no token is printed or noted: others can read both repos' logs, and
everybody those of the public one.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from http.client import HTTPSConnection
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Mapping

PRIVATE, PUBLIC = "oanoa/scratch-private", "oanoa/scratch-public"
OTHER = {PRIVATE: PUBLIC, PUBLIC: PRIVATE}
# GitHub's ids of the two and of their owner, as the vault's list has them.
IDS, OWNER = {PRIVATE: 1485134080, PUBLIC: 1485134142}, 47183162
# The Desk's key to each of them, by its name at GitHub.
KEYS = "24dev trial, vault#15"
AGENT = {"User-Agent": "24dev-trial"}
API, MOVED = "https://api.github.com/", (301, 307, 308)
RUN, SESSION = "24dev-vault-run", "24dev-vault-session"
EMPTY = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
# What each kind's answer has to list, as `docs/token.md` says.
READS = {"actions": "read", "metadata": "read", "statuses": "read"}
WORKS = {**READS, "issues": "write", "pull_requests": "write"}
RIGHTS = {
    RUN: {**WORKS, "checks": "write", "contents": "write"},
    SESSION: {**WORKS, "checks": "read", "contents": "read"},
}
SECRET = re.compile(r"gh[a-z]_[\w.-]{20,}|github_pat_\w+|eyJ[\w-]+\.[\w-]+\.[\w-]+")
# How a job that is refused tries again (`docs/token.md`).
AGAIN_S, MOST = 31.0, 4


@dataclass(frozen=True)
class Answer:
    """What a server said."""

    status: int
    body: bytes = b""
    headers: Mapping[str, str] = field(default_factory=dict[str, str])

    @property
    def said(self) -> dict[str, Any]:
        """The body as an object, an empty one where it is none."""
        try:
            read: object = json.loads(self.body)
        except ValueError:
            return {}
        return cast("dict[str, Any]", read) if isinstance(read, dict) else {}

    @property
    def listed(self) -> list[dict[str, Any]]:
        """The body as a list, an empty one where it is none."""
        try:
            read: object = json.loads(self.body)
        except ValueError:
            return []
        return cast("list[dict[str, Any]]", read) if isinstance(read, list) else []

    @property
    def of_vault(self) -> str:
        """Name an answer of the vault's, or of what stands before it."""
        if self.status == 200 and "token" in self.said:  # noqa: PLR2004
            return "a token"
        if self.status == 403:  # noqa: PLR2004
            return "refused" if self.said == {"error": "refused"} else "AWS's own 403"
        return str(self.status)

    @property
    def mark(self) -> str:
        """Tell this refusal from another, by all that whoever asked can see of it."""
        kind = self.headers.get("content-type", "")
        seen = f"{self.status} {kind} ".encode() + self.body
        return hashlib.sha256(seen).hexdigest()[:16]


def web(
    method: str, url: str, headers: Mapping[str, str], body: bytes | None = None
) -> Answer:
    """Ask a server once, and follow nothing."""
    parts = urlsplit(url)
    line = HTTPSConnection(parts.netloc, timeout=90)
    try:
        path = f"{parts.path or '/'}{f'?{parts.query}' if parts.query else ''}"
        line.request(method, path, body=body, headers=dict(headers))
        came = line.getresponse()
        named = {name.lower(): value for name, value in came.getheaders()}
        return Answer(came.status, came.read(), named)
    finally:
        line.close()


def github(token: str, method: str, path: str, form: object = None) -> Answer:
    """Ask GitHub's API with a token."""
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        **AGENT,
    }
    body = None if form is None else json.dumps(form).encode()
    came = web(method, f"{API}{path}", headers, body)
    # So it answers who asks for a repo by the name that it had before, or has no more.
    to = came.headers.get("location", "")
    if came.status in MOVED and to.startswith(API):
        came = web(method, to, headers, body)
    return came


class Job:
    """One of the trial's jobs, and what it has noted."""

    def __init__(self, part: str, env: Mapping[str, str]) -> None:
        """Take from GitHub's own variables which job this is."""
        self.part, self.env = part, env
        self.repo, self.run = env["GITHUB_REPOSITORY"], env["GITHUB_RUN_ID"]
        self.attempt = env["GITHUB_RUN_ATTEMPT"]
        # By its number, as it has another name for a while in one of the later runs.
        self.number = int(env["GITHUB_REPOSITORY_ID"])
        self.own = next(name for name, one in IDS.items() if one == self.number)
        self.other = OTHER[self.own]
        self.case = case_of(env["WORKFLOW_REF"])
        self.vault = Path("trial/address").read_text().strip()
        self.steps: list[dict[str, Any]] = []
        self.marks: list[str] = []
        self.done = False

    # What it notes.

    def note(self, step: str, got: object, wanted: object = None) -> bool:
        """Note what came of a step, held to what is *wanted* if anything is.

        Several answers may do, as GitHub has two for no.
        """
        well = got in wanted if isinstance(wanted, tuple) else got == wanted
        told: dict[str, object] = {"step": step, "got": got}
        if wanted is not None:
            told = {**told, "wanted": wanted, "well": well}
        self.steps.append(told)
        print(SECRET.sub("<secret>", json.dumps(told)), flush=True)  # noqa: T201
        return well

    def keep(self) -> None:
        """Put the notes on a branch of their own, where nothing else is."""
        notes = {
            "case": self.case,
            "part": self.part,
            "commit": self.env["GITHUB_SHA"],
            "steps": self.steps,
            "marks": self.marks,
            "done": self.done,
        }
        text = SECRET.sub("<secret>", json.dumps(notes, indent=1))
        mine, at = self.env["GITHUB_TOKEN"], f"repos/{self.repo}/git"
        file = {"path": "notes.json", "mode": "100644", "type": "blob", "content": text}
        tree: str = github(mine, "POST", f"{at}/trees", {"tree": [file]}).said["sha"]
        none: list[str] = []
        form = {"message": "note the trial", "tree": tree, "parents": none}
        commit: str = github(mine, "POST", f"{at}/commits", form).said["sha"]
        name = f"results/{self.run}-{self.attempt}/{self.case}/{self.part}"
        made = github(
            mine, "POST", f"{at}/refs", {"ref": f"refs/heads/{name}", "sha": commit}
        )
        print(f"noted on {name}: {made.status}", flush=True)  # noqa: T201

    # The vault.

    def proof(self, audience: str) -> str:
        """Have GitHub vouch for this job."""
        url = f"{self.env['ACTIONS_ID_TOKEN_REQUEST_URL']}&audience={audience}"
        bearer = self.env["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
        said = web("GET", url, {"Authorization": f"Bearer {bearer}"}).said
        return str(said["value"])

    def ask(self, proof: str, at: str = "", *, hashed: bool = True) -> Answer:
        """Show the vault a proof, or nothing."""
        headers = {"Content-Length": "0"}
        if hashed:
            headers["x-amz-content-sha256"] = EMPTY
        if proof:
            headers["vault-proof"] = proof
        return web("POST", at or self.vault, headers)

    def refused(self, step: str, proof: str) -> None:
        """Have the vault refuse a proof, by the same words as any other."""
        came = self.ask(proof)
        if self.note(f"the vault: {step}", came.of_vault, "refused"):
            self.marks.append(came.mark)
        elif came.of_vault == "a token":
            github(str(came.said["token"]), "DELETE", "installation/token")

    def token(self, kind: str, step: str) -> str:
        """Get a token of a *kind*, asking as often as a runner would."""
        came, tried = self.ask(self.proof(kind)), 1
        while came.of_vault != "a token" and tried < MOST:
            time.sleep(AGAIN_S)
            came, tried = self.ask(self.proof(kind)), tried + 1
        self.note(f"the vault: {step}", came.of_vault, "a token")
        if tried > 1:
            self.note(f"the vault: {step}, how often it was asked", tried)
        if came.of_vault != "a token":
            msg = f"there is no token to go on with ({step})"
            raise RuntimeError(msg)
        self.note(
            f"the vault: {step}, its rights", came.said["permissions"], RIGHTS[kind]
        )
        return str(came.said["token"])


def case_of(workflow: str) -> str:
    """Tell which of the trial's cases a run is of, by the workflow that began it."""
    path, branch = workflow.split("@")
    name = path.rsplit("/", 1)[1]
    if name == "24dev.yml":
        return "runner" if branch == "refs/heads/main" else "copy"
    names = {
        "other": "other",
        "caller": "called",
        "end": "end",
        "again": "again",
        "probe": "probe",
    }
    return names[name.removesuffix(".yml")]
