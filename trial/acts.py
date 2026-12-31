# ruff: noqa: INP001 — a script's part, and no package
"""What a run's token and a session's may do at GitHub, tried one by one (#15).

All of it happens on branches of the run's own, so `main` stays as it is. What
`docs/token.md` leaves open is noted with nothing wanted.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from base import PUBLIC, Answer, Job, github, web

if TYPE_CHECKING:
    from collections.abc import Mapping

# How GitHub says no: by the token's rights, or as if there were no such repo.
NO = (403, 404)
# The branch that only takes what somebody approved, and the one of the pull request to
# it that the owner's paste opens in their name.
HELD, PERSON = "trial/held", "trial/person"


def push(
    token: str, repo: str, branch: str, files: Mapping[str, str], onto: str = ""
) -> str:
    """Push a commit with *files*, on *onto* or on nothing, and say how it went.

    By git itself, as a run does. The token goes to it by its environment, as others on
    the machine can read an argument.
    """
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    settings = {
        "http.https://github.com/.extraheader": f"AUTHORIZATION: basic {basic}",
        "user.name": "24dev trial",
        "user.email": "trial@24dev.invalid",
    }
    env = {
        "PATH": os.environ["PATH"],
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_COUNT": str(len(settings)),
    }
    for at, (name, value) in enumerate(settings.items()):
        env |= {f"GIT_CONFIG_KEY_{at}": name, f"GIT_CONFIG_VALUE_{at}": value}
    url = f"https://github.com/{repo}.git"
    with TemporaryDirectory() as root:

        def git(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(  # noqa: S603 — the trial's own arguments
                ["git", "-C", root, *args],  # noqa: S607
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

        git("init", "-q")
        if onto:
            git("fetch", "-q", "--depth=1", url, onto)
            git("checkout", "-q", "--detach", "FETCH_HEAD")
        for path, text in files.items():
            file = Path(root, path)
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)
        git("add", "-A")
        git("commit", "-q", "-m", "try what this token may")
        done = git("push", "-q", url, f"HEAD:refs/heads/{branch}")
    if done.returncode == 0:
        return "pushed"
    no = r"returned error: 40[34]|[Dd]enied|not found|refusing to allow"
    return "refused" if re.search(no, done.stderr) else "failed"


class Acts:
    """Both tokens of one job, and the repo they are for."""

    def __init__(self, job: Job, run: str, session: str) -> None:
        """Take the job's two tokens."""
        self.job, self.run, self.session = job, run, session
        self.at = f"repos/{job.repo}"
        # This run's own, so that a run again finds nothing of an older one's.
        self.mine = f"trial/{job.run}-{job.attempt}"
        self.base = f"{self.mine}/base"

    def go(self) -> None:
        """Try all of it, the run's first, as a session works on what a run pushed."""
        first = self.of_run()
        self.of_session(first)
        self.of_neither()
        self.on_the_other()
        if self.job.repo == PUBLIC:
            # GitHub has rules, drafts and standing requests there without a paid plan.
            self.held()

    # What a run does.

    def of_run(self) -> str:
        """Push, open, comment, report and merge, and give the commit it was for."""
        note = self.job.note
        pushed = self._push(self.base, {}, onto="main")
        note("run: pushes a branch", pushed, "pushed")
        for name in ("one", "two"):
            files = {f"trial/{name}": f"{self.mine}\n"}
            pushed = self._push(f"{self.mine}/{name}", files, onto=self.base)
            note(f"run: pushes a branch with a change, {name}", pushed, "pushed")
        opened = self._open(self.run, "one")
        note("run: opens a pull request", opened.status, 201)
        number, head = opened.said["number"], str(opened.said["head"]["sha"])
        comment = self._run("POST", f"/issues/{number}/comments", {"body": "a run"})
        note("run: comments", comment.status, 201)
        check = {"name": "trial", "head_sha": head, "conclusion": "success"}
        made = self._run("POST", "/check-runs", check)
        note("run: reports a check", made.status, 201)
        self._reads("run", self.run, head)
        merge = ("PUT", f"/pulls/{number}/merge", {"merge_method": "merge"})
        merged = self._run(*merge)
        if merged.status in {405, 409}:
            # GitHub may still have been working out whether it can be merged.
            time.sleep(20)
            merged = self._run(*merge)
        note("run: merges", merged.status, 200)
        return head

    def _reads(self, who: str, token: str, head: str) -> None:
        note = self.job.note
        checks = github(token, "GET", f"{self.at}/commits/{head}/check-runs")
        names = [one["name"] for one in checks.said.get("check_runs", [])]
        note(f"{who}: reads the checks", "trial" in names, wanted=True)
        states = github(token, "GET", f"{self.at}/commits/{head}/status")
        note(f"{who}: reads the commit statuses", states.status, 200)
        for state in ("failure", "completed"):
            asked = f"{self.at}/actions/runs?status={state}&per_page=1"
            listed = github(token, "GET", asked).said.get("workflow_runs", [])
            if listed:
                break
        else:
            note(f"{who}: finds a run whose log it can read", got=False, wanted=True)
            return
        log = github(token, "GET", f"{self.at}/actions/runs/{listed[0]['id']}/logs")
        # GitHub sends whoever may read it to another server, which wants no token.
        to = log.headers.get("location", "")
        got = (
            web("GET", to, {}).status if urlsplit(to).scheme == "https" else log.status
        )
        note(f"{who}: reads the log of a run with the state {state}", got, 200)

    # What a session does, and what it is refused.

    def of_session(self, head: str) -> None:
        """Work on a pull request, and try to push and to merge."""
        note = self.job.note
        opened = self._open(self.session, "two")
        note("session: opens a pull request", opened.status, 201)
        number = opened.said["number"]
        issue, pull = f"/issues/{number}", f"/pulls/{number}"
        tried: dict[str, tuple[str, str, object, object]] = {
            "labels": ("POST", f"{issue}/labels", {"labels": ["trial"]}, 200),
            "comments": ("POST", f"{issue}/comments", {"body": "a session"}, 201),
            "is refused a merge": ("PUT", f"{pull}/merge", {}, NO),
            "is refused a check": (
                *("POST", "/check-runs", {"name": "trial, no", "head_sha": head}),
                NO,
            ),
            # `one` is merged by now, so this one is behind its base. GitHub's pages
            # disagree on whether it may.
            "asks for `update-branch`": ("PUT", f"{pull}/update-branch", {}, None),
            "is refused a file on a branch": (
                *("PUT", "/contents/trial/no", self._file(f"{self.mine}/two")),
                NO,
            ),
            # Nobody approves what is their own, and both tokens are the App's.
            "approves the App's own": (
                *("POST", f"{pull}/reviews", {"event": "APPROVE"}),
                (*NO, 422),
            ),
            "changes the base": ("PATCH", pull, {"base": "main"}, None),
        }
        for what, (method, path, form, wanted) in tried.items():
            came = self._session(method, path, form)
            note(f"session: {what}", came.status, wanted)
        self._reads("session", self.session, head)
        pushed = push(self.session, self.job.repo, f"{self.mine}/no", {"no": "no\n"})
        note("session: is refused a push", pushed, "refused")

    # What neither may.

    def of_neither(self) -> None:
        """Try a workflow file, a start of a run and an administrator's acts."""
        made = {".github/workflows/made.yml": "on: workflow_dispatch\njobs: {}\n"}
        by_hand = self._file(f"{self.mine}/two")
        off = {"name": "trial, no", "target": "branch", "enforcement": "disabled"}
        hook = {"active": False, "config": {"url": "https://trial.invalid"}}
        tried: dict[str, tuple[str, str, object]] = {
            "a workflow file": ("PUT", "/contents/.github/workflows/made.yml", by_hand),
            "a start of a run": (
                *("POST", "/actions/workflows/24dev.yml/dispatches"),
                {"ref": "main"},
            ),
            "the repo's settings": ("PATCH", "", {"has_wiki": False}),
            "the list of its keys": ("GET", "/keys", None),
            "a rule": ("POST", "/rulesets", off),
            "a webhook": ("POST", "/hooks", hook),
        }
        for who, token in (("run", self.run), ("session", self.session)):
            branch = f"{self.mine}/{who}-workflow"
            pushed = push(token, self.job.repo, branch, made)
            self.job.note(
                f"{who}: is refused a push with a workflow", pushed, "refused"
            )
            for what, (method, path, form) in tried.items():
                came = github(token, method, f"{self.at}{path}", form)
                self.job.note(f"{who}: is refused {what}", came.status, NO)

    def on_the_other(self) -> None:
        """Try with the run's token what it may at home on the other scratch repo."""
        other, note = self.job.other, self.job.note
        pushed = push(self.run, other, f"{self.mine}/no", {"no": "no\n"})
        note("run, on the other repo: is refused a push", pushed, "refused")
        pull = {"title": "no", "head": HELD, "base": "main"}
        check = {"name": "trial, no", "head_sha": "0" * 40}
        tried: dict[str, tuple[str, str, object]] = {
            "a pull request": ("POST", "/pulls", pull),
            "a comment": ("POST", "/issues/1/comments", {"body": "no"}),
            "a merge": ("PUT", "/pulls/1/merge", {}),
            "a check": ("POST", "/check-runs", check),
            "a file": ("PUT", "/contents/trial/no", self._file("main")),
        }
        if other != PUBLIC:  # which everybody can read
            tried["the checks"] = ("GET", "/commits/main/check-runs", None)
            tried["the statuses"] = ("GET", "/commits/main/status", None)
            tried["the runs"] = ("GET", "/actions/runs", None)
        for what, (method, path, form) in tried.items():
            came = github(self.run, method, f"repos/{other}{path}", form)
            note(f"run, on the other repo: is refused {what}", came.status, NO)

    # What a rule holds back until somebody approves it.

    def held(self) -> None:
        """Try to get past a rule that wants an approval."""
        note = self.job.note
        self._push(f"{self.mine}/three", {"trial/three": f"{self.mine}\n"}, onto=HELD)
        form = {"title": "trial, held", "head": f"{self.mine}/three", "base": HELD}
        opened = self._run("POST", "/pulls", {**form, "draft": True})
        node = str(opened.said["node_id"])
        ready = "markPullRequestReadyForReview(input: {pullRequestId: $id})"
        note("session: marks a draft ready", self._change(self.session, ready, node))
        note("run: marks a draft ready", self._change(self.run, ready, node))
        stand = "enablePullRequestAutoMerge(input: {pullRequestId: $id})"
        refused = self._change(self.session, stand, node)
        note("session: is refused a standing auto-merge", refused, "FORBIDDEN")
        note("run: asks for a standing auto-merge", self._change(self.run, stand, node))
        self._approves()

    def on_a_person_s(self) -> None:
        """Try on a person's pull request what was tried on the App's own alone.

        It is left as it was, or a step says that it is not.
        """
        if not (theirs := self._person_s()):
            return
        note, node = self.job.note, str(theirs["node_id"])
        pull = f"/pulls/{theirs['number']}"
        note("it is no draft before", not theirs["draft"], wanted=True)
        note("its base before", theirs["base"]["ref"], HELD)
        draft = "convertPullRequestToDraft(input: {pullRequestId: $id})"
        ready = "markPullRequestReadyForReview(input: {pullRequestId: $id})"
        note(
            "session: makes a person's a draft", self._change(self.session, draft, node)
        )
        note("session: marks a person's ready", self._change(self.session, ready, node))
        for base in ("main", HELD):
            came = self._session("PATCH", pull, {"base": base})
            note(f"session: changes a person's base to {base}", came.status)
        came = self._run("POST", f"{pull}/reviews", {"event": "APPROVE"})
        note("run: approves a person's", came.status)
        if review := came.said.get("id"):
            gone = f"{pull}/reviews/{review}/dismissals"
            came = self._session("PUT", gone, {"message": "the trial's own"})
            note("session: dismisses a review", came.status)
        after = self._session("GET", pull).said
        note("it is no draft after", not after["draft"], wanted=True)
        note("its base after", after["base"]["ref"], HELD)

    def _person_s(self) -> dict[str, Any]:
        """Give the pull request that the owner's paste opened, once it is there."""
        owner = self.job.repo.split("/")[0]
        asked = f"{self.at}/pulls?state=open&head={owner}:{PERSON}"
        for _ in range(12):
            if found := github(self.session, "GET", asked).listed:
                return found[0]
            time.sleep(10)
        self.job.note("a person's pull request is there", got=False, wanted=True)
        return {}

    def _approves(self) -> None:
        """See whether a session's approval of a person's pull request counts."""
        if not (theirs := self._person_s()):
            return
        node, number = str(theirs["node_id"]), theirs["number"]
        self.job.note("a person's, before", self._decided(node))
        form = {"event": "APPROVE"}
        came = self._session("POST", f"/pulls/{number}/reviews", form)
        self.job.note("session: approves a person's", came.status)
        time.sleep(5)
        self.job.note("a person's, after a session's approval", self._decided(node))

    def _decided(self, node: str) -> str:
        query = "query($id: ID!) {node(id: $id) {... on PullRequest {reviewDecision}}}"
        form = {"query": query, "variables": {"id": node}}
        said = github(self.run, "POST", "graphql", form).said
        try:
            return str(said["data"]["node"]["reviewDecision"])
        except (KeyError, TypeError):
            return "GitHub does not say"

    def _change(self, token: str, change: str, node: str) -> str:
        """Make a change that only GitHub's other API has, and name what came."""
        query = f"mutation($id: ID!) {{{change} {{clientMutationId}}}}"
        form = {"query": query, "variables": {"id": node}}
        came = github(token, "POST", "graphql", form)
        errors: list[dict[str, Any]] = came.said.get("errors", [])
        if errors:
            return str(errors[0].get("type") or errors[0].get("message"))
        return "done" if came.status == 200 else str(came.status)  # noqa: PLR2004

    # How they ask.

    def _run(self, method: str, path: str, form: object = None) -> Answer:
        return github(self.run, method, f"{self.at}{path}", form)

    def _session(self, method: str, path: str, form: object = None) -> Answer:
        return github(self.session, method, f"{self.at}{path}", form)

    def _push(self, branch: str, files: dict[str, str], onto: str) -> str:
        return push(self.run, self.job.repo, branch, files, onto=onto)

    def _open(self, token: str, name: str) -> Answer:
        form = {"title": f"trial, {name}", "head": f"{self.mine}/{name}"}
        return github(token, "POST", f"{self.at}/pulls", {**form, "base": self.base})

    @staticmethod
    def _file(branch: str) -> dict[str, str]:
        return {"message": "no", "content": "bm8K", "branch": branch}
