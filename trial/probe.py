#!/usr/bin/env python3

"""How long the firewall keeps an address shut out that is silent (#15).

    probe.py 330    is shut out, asks nothing for 330 seconds, and then asks once

The run `limit` asked every thirty seconds meanwhile, which counts as well, so it could
only say when the address was let in by. Here each wait has a machine of its own.

This address fills up in the seconds before it is shut out. Jobs fill one up after the
first of them was shut out, as each asks once and then waits. So they are let in later
than this one, by the seconds that its last 20 requests took: some 14, at `limit`'s
rate. What 315 seconds of silence get here is what a job gets that waits 330, and 345
stands for 360.
"""

from __future__ import annotations

import os
import sys
import time
from typing import TYPE_CHECKING

from base import Job
from job import noted

if TYPE_CHECKING:
    from collections.abc import Mapping

WAITS_S = (315, 330, 345, 360)
# From here on it has to be let in, for a job to do with six minutes.
IN_S = 345
# The firewall's limit, in five minutes.
LIMIT = 20
# As `limit` asked, which AWS turned away at the 44th. Never more than this.
BETWEEN_S, MOST = 0.5, 80
# One address after another, so that the vault gets no more at once than from one.
APART_S = 60
OF_VAULT, SHUT_OUT = "refused", "AWS's own 403"


def shut_out(job: Job) -> bool:
    """Ask just above the limit until AWS turns this address away, and stop there.

    Stop as well at any answer that `limit` did not get.
    """
    at = [time.time()]
    # Another one, and AWS counts what somebody else asked from this address too.
    if not job.note("the vault answers first", job.ask("none").of_vault, OF_VAULT):
        return False
    came = OF_VAULT
    while came == OF_VAULT and len(at) < MOST:
        time.sleep(BETWEEN_S)
        at.append(time.time())
        came = job.ask("none").of_vault
    took = [round(time.time() - began, 1) for began in (at[0], at[-LIMIT:][0])]
    job.note("so many requests, in so many seconds, the last 20", [len(at), *took])
    return job.note("just above the limit, an address gets", came, SHUT_OUT)


def probe(job: Job, silent_s: int) -> None:
    """Be shut out once, and see who answers after so many seconds of silence."""
    if job.attempt != "1":
        msg = "this is done once"
        raise RuntimeError(msg)
    time.sleep(WAITS_S.index(silent_s) * APART_S)
    if not shut_out(job):
        return
    time.sleep(silent_s)
    came = job.ask("none").of_vault
    wanted = OF_VAULT if silent_s >= IN_S else (OF_VAULT, SHUT_OUT)
    job.note(f"after {silent_s} seconds of silence, one ask gets", came, wanted)


def main(silent: str, env: Mapping[str, str]) -> None:
    noted(Job(silent, env), lambda job: probe(job, int(silent)))


if __name__ == "__main__":
    main(sys.argv[1], os.environ)
