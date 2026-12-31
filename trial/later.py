#!/usr/bin/env python3

"""What the trial's later runs do in a scratch repo (#15), one part at a time.

    later.py attach    on GitHub's own machine: starts the runner that `work` waits for
    later.py work      on that runner: what the part asks of the vault
    later.py beside    on another machine of GitHub's: what goes on meanwhile
    later.py name      there, at the very end: gives the repo its own name
    later.py again     starts a run again, as the Desk has no login that could

The part is the first word of `trial/later`. `after.py` starts it from the Desk, and
does there what the jobs wait for. Notes are kept as those of `job.py`.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from pathlib import Path
from typing import TYPE_CHECKING

from acts import Acts, push
from base import RUN, SESSION, Answer, Job, github
from job import LEFT, attach, noted

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

RUNNER = ".github/workflows/24dev.yml"
# How long a job waits for what another does, and for GitHub to say it everywhere.
WAIT_S, PAUSE_S, SETTLES_S = 900, 10, 10
# How often GitHub is asked for what has to come about.
TRIES = 10
# After so long none of a repo's three turns a minute is taken any more.
TURNS_S = 61
# Just above the firewall's limit of 20 in five minutes: two a second, and never more
# than this. It counts for some seconds before it turns an address away.
BETWEEN_S, MOST, SOON_S = 0.5, 150, 60
# An outage, and how a job waits in it. After AWS's own 403 that is six minutes, not
# the five and a half of `docs/token.md`: `limit` was let in after 337 seconds.
OUT_S, CLIENTS, REFUSED_S, SHUT_OUT_S, BACK_S = 600, 3, 30, 360, 420
SHUT_OUT = "AWS's own 403"
# What a question may end in besides an answer.
LOST = (OSError, HTTPException)


def renews(job: Job, when: str) -> None:
    """Get a run's token as a runner does, and end it."""
    github(job.token(RUN, f"a run's token, {when}"), "DELETE", "installation/token")


def waits(job: Job, what: str, until: Callable[[], bool]) -> None:
    """Wait for *what* another does, and give up at some time."""
    ends = time.time() + WAIT_S
    while not until():
        if time.time() > ends:
            job.note(f"waited for {what}", "in vain", "it came")
            msg = "nobody did what this job waits for"
            raise RuntimeError(msg)
        time.sleep(PAUSE_S)
    time.sleep(SETTLES_S)


def tries(wanted: int, ask: Callable[[], Answer]) -> int:
    """Ask GitHub until it answers with the *wanted* status, or often enough."""
    status = 0
    for tried in range(TRIES):
        time.sleep(PAUSE_S if tried else 0)
        try:
            status = ask().status
        except LOST:
            continue
        if status == wanted:
            break
    return status


def tell(job: Job, stage: str) -> None:
    """Keep what is noted so far, by which others see how far this job is."""
    part, job.part = job.part, stage
    job.keep()
    job.part = part


def told(job: Job, stage: str) -> bool:
    """Tell whether another job of this run is at a *stage*."""
    at = f"results/{job.run}-{job.attempt}/{job.case}/{stage}"
    mine = job.env["GITHUB_TOKEN"]
    came = github(mine, "GET", f"repos/{job.repo}/git/ref/heads/{at}")
    return came.status == 200  # noqa: PLR2004


# The runner's file: the same, changed, gone, and a run that is started again.


def stands(job: Job) -> str:
    """Say how the runner's file on `main` is to the one that this run has."""

    def blob(at: str) -> str:
        path = f"repos/{job.repo}/contents/{RUNNER}?ref={at}"
        came = github(job.env["GITHUB_TOKEN"], "GET", path)
        return "gone" if came.status == 404 else str(came.said.get("sha", ""))  # noqa: PLR2004

    now, ours = blob("main"), blob(job.env["GITHUB_SHA"])
    if not now or not ours:
        return "not told"
    return "gone" if now == "gone" else "same" if now == ours else "changed"


def until(job: Job, now: str) -> None:
    """Wait until the runner's file on `main` is as *now* says."""
    waits(job, f"the file to be {now}", lambda: stands(job) == now)


def once(job: Job) -> None:
    """Ask once, with the file as the run has it. It may have been started again."""
    until(job, "same")
    renews(job, f"attempt {job.attempt}, the file the same")


def refuses(job: Job, why: str) -> None:
    """Get neither token, and not for want of a turn."""
    time.sleep(TURNS_S)
    job.refused(f"a run's token, {why}", job.proof(RUN))
    job.refused(f"a session's token, {why}", job.proof(SESSION))


def unlisted(job: Job) -> None:
    """Ask from a repo that is not on the vault's list, with nothing else amiss."""
    until(job, "same")
    refuses(job, "the repo not on the list")


def off(job: Job) -> None:
    """Ask while the vault's key is switched off, with nothing else amiss."""
    until(job, "same")
    refuses(job, "the vault's key switched off")


def person(job: Job) -> None:
    """Try what each token may do on the owner's own pull request."""
    run = job.token(RUN, "a run's token")
    session = job.token(SESSION, "a session's token")
    try:
        Acts(job, run, session).on_a_person_s()
    finally:
        for token in (run, session):
            github(token, "DELETE", "installation/token")


def file(job: Job) -> None:
    """Ask while the runner's file is changed on `main`, and then deleted.

    After each refusal the same job gets its token, with nothing else changed than the
    file. So it was refused for that.
    """
    if job.attempt != "1":
        until(job, "changed")
        refuses(job, "started again, the file changed")
        tell(job, "refused")
        until(job, "same")
        renews(job, "started again, its own file back")
        return
    mine = job.token(RUN, "a run's token, to be kept")
    try:
        starts_again(job, mine)
        for stage in ("same", "changed"):
            until(job, stage)
            renews(job, f"the file {stage}")
            tell(job, stage)
        until(job, "gone")
        refuses(job, "the file gone")
        # A token of before lives on. GitHub's pages do not say whether it may.
        back = {RUNNER: Path(RUNNER).read_text()}
        branch = f"trial/{job.run}-{job.attempt}/back"
        came = push(mine, job.repo, branch, back, onto="main")
        job.note("run: brings the deleted file back, on a branch", came)
        tell(job, "gone")
        until(job, "changed")
        renews(job, "a file there again")
    finally:
        github(mine, "DELETE", "installation/token")


def starts_again(job: Job, token: str) -> None:
    """Try whether a run's token may start a run again by way of its checks.

    One of `other.yml`, whose jobs are refused and do nothing else.
    """
    at = f"repos/{job.repo}"
    listed = github(token, "GET", f"{at}/actions/workflows/other.yml/runs?per_page=1")
    ended = [r for r in listed.said["workflow_runs"] if r["status"] == "completed"]
    if not ended:
        job.note("run: asks for a run's checks anew", "there is no run to try it on")
        return
    run, suite = ended[0], ended[0]["check_suite_id"]
    came = github(token, "POST", f"{at}/check-suites/{suite}/rerequest")
    job.note("run: asks for a run's checks anew", came.status)
    time.sleep(6 * SETTLES_S)
    now = github(token, "GET", f"{at}/actions/runs/{run['id']}").said["run_attempt"]
    job.note("run: and that started the run again", now > run["run_attempt"])


def again(job: Job) -> None:
    """Start the run again that the Desk names, once GitHub has it as ended."""
    run = int(Path("trial/again").read_text().split()[0])
    mine, path = job.env["GITHUB_TOKEN"], f"repos/{job.repo}/actions/runs/{run}/rerun"
    status = tries(201, lambda: github(mine, "POST", path))
    job.note("a run is started again", status, 201)


# A new name of the repo's.


def renamed(job: Job) -> None:
    """Ask before the repo has another name, with it, and with its own again."""
    renews(job, "before the repo's new name")
    tell(job, "ready")
    waits(job, "a new name", lambda: named(job) not in {"", job.own})
    now = named(job)
    said = job.proof(RUN).split(".")[1] + "=="
    claims = json.loads(base64.urlsafe_b64decode(said))
    for claim in ("repository", "workflow_ref", "job_workflow_ref"):
        new = str(claims[claim]).startswith(f"{now}/") or claims[claim] == now
        job.note(f"the proof's `{claim}` has", "the new name" if new else "the old one")
    try:
        renews(job, "with the repo's new name")
    finally:
        tell(job, "renamed")
        waits(job, "the old name", lambda: named(job) == job.own)
    renews(job, "with the old name again")


def renames(job: Job) -> None:
    """Give the repo another name, and its own back whatever comes.

    By the repo's number, which it keeps. That this works is tried with its own name
    first, and if it does not, nothing is changed.
    """
    waits(job, "the first token", lambda: told(job, "ready"))
    if not job.note("GitHub names the repo by its number", names(job), 200):
        return
    new = f"{job.own}-renamed"
    try:
        job.note("the repo has a new name", names(job, new), 200)
        waits(job, "the token with it", lambda: told(job, "renamed"))
    finally:
        own_name(job)


def own_name(job: Job) -> None:
    """Give the repo its own name, whichever it has."""
    job.note("the repo has its own name", names(job), 200)


def names(job: Job, name: str = "") -> int:
    """Have GitHub call the repo by a *name*, or by its own."""
    admin, form = job.env["PASS_TOKEN"], {"name": (name or job.own).split("/")[1]}
    path = f"repositories/{job.number}"
    return tries(200, lambda: github(admin, "PATCH", path, form))


def named(job: Job) -> str:
    """Give the repo's name as it is now, nothing if GitHub does not tell it."""
    came = github(job.env["GITHUB_TOKEN"], "GET", f"repositories/{job.number}")
    return str(came.said.get("full_name", ""))


# The firewall's limit, and an outage.


def asks_on(job: Job) -> None:
    """Ask just above the limit until AWS shuts this address out, and stop there.

    Then see when it is let in again. That takes a question every thirty seconds, which
    is below the limit.
    """
    began, sent, came = time.time(), 0, ""
    while came != SHUT_OUT and sent < MOST:
        came, sent = job.ask("none").of_vault, sent + 1
        time.sleep(BETWEEN_S)
    shut = time.time()
    job.note("so many requests, in so many seconds", [sent, int(shut - began)])
    if not job.note("just above the limit, an address gets", came, SHUT_OUT):
        return
    job.note("and that within a minute", shut - began < SOON_S, wanted=True)
    tell(job, "shut-out")
    while came == SHUT_OUT and time.time() - shut < BACK_S:
        time.sleep(REFUSED_S)
        came = job.ask("none").of_vault
    tell(job, "let-in")
    job.note("it is let in again after so many seconds", int(time.time() - shut))
    job.note("and gets the vault's own answer", came, "refused")


def goes_on(job: Job) -> None:
    """Get a token at an address of its own while another is shut out."""
    waits(job, "another address to be shut out", lambda: told(job, "shut-out"))
    renews(job, "while another address is shut out")
    still = not told(job, "let-in")
    job.note("the other was shut out until then", still, wanted=True)


def outlives(job: Job) -> None:
    """Have three clients at one address try through an outage, as `docs/token.md` says.

    The vault itself goes on: until the outage is over, what they show is no proof. To
    the firewall that is the same, and it sets off no mail.
    """
    ends = time.time() + OUT_S
    after: list[float] = []
    shut_out: list[int] = []
    side_by_side([client(job, at, ends, after, shut_out) for at in range(CLIENTS)])
    latest = max(after) if len(after) == CLIENTS else None
    took = [round(late) for late in after]
    job.note("each got its token so many seconds after the outage", took)
    soon = latest is not None and latest <= BACK_S
    job.note("and that within seven minutes", soon, wanted=True)
    job.note("the firewall shut them out meanwhile", bool(shut_out), wanted=True)


def client(
    job: Job, at: int, ends: float, after: list[float], shut_out: list[int]
) -> Iterator[int]:
    """Try until there is a token, and give how long to wait before each next time."""
    yield at
    while (late := time.time() - ends) < 3 * BACK_S:
        try:
            came = job.ask(job.proof(RUN) if late >= 0 else "none")
        except LOST:
            yield REFUSED_S
            continue
        if came.of_vault == "a token":
            after.append(late)
            github(str(came.said["token"]), "DELETE", "installation/token")
            return
        if came.of_vault == SHUT_OUT:
            shut_out.append(at)
            yield SHUT_OUT_S
        else:
            yield REFUSED_S


def side_by_side(clients: list[Iterator[int]]) -> None:
    """Have each go on by itself."""

    def to_its_end(one: Iterator[int]) -> None:
        for wait in one:
            time.sleep(wait)

    with ThreadPoolExecutor(len(clients)) as hands:
        list(hands.map(to_its_end, clients))


def nothing(_: Job) -> None:
    """Have nothing to do beside this part."""


WORKS: dict[str, tuple[Callable[[Job], None], Callable[[Job], None]]] = {
    "once": (once, nothing),
    "file": (file, nothing),
    "rename": (renamed, renames),
    "name": (nothing, nothing),
    "limit": (goes_on, asks_on),
    "outage": (outlives, nothing),
    "unlisted": (unlisted, nothing),
    "off": (off, nothing),
    "person": (person, nothing),
}


def main(part: str, env: Mapping[str, str]) -> None:
    job = Job(part, env)
    if part == "again":
        noted(job, again)
        return
    # In the place of the first run's case, whose own steps `attach` leaves out then.
    job.case = Path("trial/later").read_text().split()[0]
    work, beside = WORKS[job.case]
    if part == "work":
        LEFT.touch(mode=0o600)
    does = {"attach": attach, "work": work, "beside": beside, "name": own_name}
    noted(job, does[part])


if __name__ == "__main__":
    main(sys.argv[1], os.environ)
