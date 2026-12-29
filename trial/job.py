#!/usr/bin/env python3

"""What the trial's jobs do in a scratch repo (#15).

    job.py attach    on GitHub's own machine: starts the runner that `work` waits for
    job.py work      on that runner: asks the vault, and uses what it gives
    job.py end       takes the Desk's keys to both repos away, as the last thing

Each step is noted with what is wanted and what came, on a branch of its own under
`results/`, where `desk.py` reads it. A step that is not well fails no job, as GitHub
would mail the owner about each.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

from acts import HELD, Acts
from base import KEYS, PRIVATE, RUN, SESSION, Job, github, web

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

# By this `attach` knows that `work` began, and in it that leaves a proof as it ends.
LEFT = Path("/tmp/trial-left")  # noqa: S108 — a machine for these two jobs alone
# What the vault's own function answers at, which only AWS's front may ask.
AROUND = Path("trial/around")
KEEPS_S = 5


def work(job: Job) -> None:
    """Ask the vault as this job, and use what it gives if it is a runner's."""
    if job.case != "runner":
        job.refused("a run's token", job.proof(RUN))
        job.refused("a session's token", job.proof(SESSION))
        return
    old = job.proof(RUN)
    job.refused("no proof", "")
    job.refused("a proof for the audience of before", job.proof("24dev-vault"))
    bare = job.ask("", hashed=False).of_vault
    job.note("the vault: no proof, and no hash of the empty body", bare)
    if AROUND.exists():
        came = job.ask(job.proof(RUN), AROUND.read_text().strip()).of_vault
        job.note("the vault: a good proof, past its front", came, "AWS's own 403")
    # Right before it, as an answer that AWS kept would come in the token's place.
    job.note("the vault: a GET", web("GET", job.vault, {}).of_vault)
    held = [job.token(RUN, "a run's token")]
    try:
        held.append(job.token(SESSION, "a session's token"))
        Acts(job, *held).go()
    finally:
        for token in held:
            github(token, "DELETE", "installation/token")
    time.sleep(max(0, expiry(old) + KEEPS_S - time.time()))
    job.refused("an expired proof", old)
    github(
        job.token(RUN, "a run's token, minutes later"), "DELETE", "installation/token"
    )
    LEFT.write_text(job.proof(RUN))


def expiry(proof: str) -> int:
    """Read when a proof of GitHub's ends."""
    claims = base64.urlsafe_b64decode(proof.split(".")[1] + "==")
    return int(json.loads(claims)["exp"])


def attach(job: Job) -> None:
    """Start the runner that `work` waits for, and outlive it."""
    if job.case == "runner":
        job.refused("a job on GitHub's own machine", job.proof(RUN))
        make_ready(job)
    try:
        started = runner(job)
    except (OSError, KeyError, ValueError) as error:
        started = type(error).__name__
    # GitHub's runner ends with 0 even if it could not begin.
    began = LEFT.exists()
    if not job.note("the runner ran its job", [started, began], [0, True]):
        # `work` would wait for a day, and for nothing.
        mine, run = job.env["GITHUB_TOKEN"], f"repos/{job.repo}/actions/runs/{job.run}"
        job.keep()
        github(mine, "POST", f"{run}/cancel")
        return
    if job.case == "runner":
        left = LEFT.read_text()
        LEFT.unlink()
        if job.note("the job that ended left a proof", bool(left), wanted=True):
            time.sleep(KEEPS_S)
            job.refused("a job that has ended", left)


def make_ready(job: Job) -> None:
    """Have the public repo ask for an approval on one branch, by its own token."""
    if job.repo == PRIVATE:
        return
    admin, at = job.env["PASS_TOKEN"], f"repos/{job.repo}"
    github(admin, "PATCH", at, {"allow_auto_merge": True})
    held = [r["name"] for r in github(admin, "GET", f"{at}/rulesets").listed]
    if HELD not in held:
        wants = {
            "required_approving_review_count": 1,
            "dismiss_stale_reviews_on_push": False,
            "require_code_owner_review": False,
            "require_last_push_approval": False,
            "required_review_thread_resolution": False,
        }
        form = {
            "name": HELD,
            "target": "branch",
            "enforcement": "active",
            "conditions": {
                "ref_name": {"include": [f"refs/heads/{HELD}"], "exclude": []}
            },
            "rules": [{"type": "pull_request", "parameters": wants}],
        }
        made = github(admin, "POST", f"{at}/rulesets", form)
        job.note("a rule that wants an approval", made.status, 201)


def runner(job: Job) -> int:
    """Run GitHub's own runner here, for the one job that waits for its label."""
    admin, at = job.env["PASS_TOKEN"], f"repos/{job.repo}/actions/runners"
    label = f"trial-{job.run}-{job.attempt}"
    form = {"name": label, "runner_group_id": 1, "labels": [label]}
    made = github(admin, "POST", f"{at}/generate-jitconfig", form)
    job.note("a runner is let in", made.status, 201)
    config = str(made.said["encoded_jit_config"])
    offered = github(admin, "GET", f"{at}/downloads").listed
    mine = next(o for o in offered if (o["os"], o["architecture"]) == ("linux", "x64"))
    home = Path(job.env["RUNNER_TEMP"], "runner")
    home.mkdir()
    sent = web("GET", mine["download_url"], {})
    if to := sent.headers.get("location"):
        sent = web("GET", to, {})
    # GitHub's docs have the sum as one that may be left out.
    wanted = mine.get("sha256_checksum")
    if wanted and hashlib.sha256(sent.body).hexdigest() != wanted:
        msg = "the runner is not the one that GitHub names"
        raise ValueError(msg)
    (home / "runner.tar.gz").write_bytes(sent.body)
    unpack = ["tar", "-xzf", "runner.tar.gz"]
    subprocess.run(unpack, cwd=home, check=True)  # noqa: S603
    # Nothing of this job's own, which holds a token that `work` is not to have.
    env = {name: job.env[name] for name in ("HOME", "PATH", "LANG") if name in job.env}
    asked = ["./run.sh", "--jitconfig", config]
    return subprocess.run(asked, cwd=home, env=env, check=False).returncode  # noqa: S603


def end(job: Job) -> None:
    """Take away the key by which the Desk pushes here."""
    admin, at = job.env["PASS_TOKEN"], f"repos/{job.repo}/keys"
    ours = [k["id"] for k in github(admin, "GET", at).listed if k["title"] == KEYS]
    for key in ours:
        gone = github(admin, "DELETE", f"{at}/{key}").status
        job.note("a key of the Desk's is taken away", gone, 204)
    left = [k for k in github(admin, "GET", at).listed if k["title"] == KEYS]
    job.note("keys of the Desk's that are left", len(left), 0)


def main(part: str, env: Mapping[str, str]) -> None:
    job = Job(part, env)
    if part == "work":
        LEFT.touch(mode=0o600)
    noted(job, {"attach": attach, "work": work, "end": end}[part])


def noted(job: Job, does: Callable[[Job], None]) -> None:
    """Have a job do its part, and keep what it noted however it ended."""
    try:
        does(job)
        job.done = True
    except Exception as error:  # noqa: BLE001 — what broke is a note as well
        # Without what it said, which may quote a token.
        at = error.__traceback__
        while at and at.tb_next:
            at = at.tb_next
        line = f"{type(error).__name__}, line {at.tb_lineno if at else 0}"
        job.note("it broke", line, "nothing")
    job.keep()


if __name__ == "__main__":
    main(sys.argv[1], os.environ)
