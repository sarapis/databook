"""The scheduler's cycle skips a table a manual single check is processing.

The manual route (routers/data_pipeline.start_single_check) refused while a cycle
ran, but the cycle never checked the other way, and the daily check starts about a
minute after every api start. On 2026-10-19 a manual check of `provisionals` at
20:43:23 and the cycle at 20:43:31 ingested it at once; one run failed on
"_staging_provisionals already exists".
"""
import os
import re

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(API, "data_scheduler.py"), encoding="utf-8").read()


def test_the_cycle_reads_the_routers_set_of_running_single_checks():
    body = SRC[SRC.index("def single_checks_running() -> set:"):]
    body = body[:body.index("\n\n\n")]
    assert "from routers import data_pipeline" in body and "return data_pipeline._SINGLE_RUNNING" in body
    assert "return set()" in body, "a batch container without the router runs every table"


def test_both_passes_skip_a_table_being_checked():
    cycle = SRC[SRC.index("async def _run_data_check("):]
    skips = re.findall(r"for ds in (non_norm|norm):\n(?:.*\n){1,5}?\s+if table_name in single_checks_running\(\):\n\s+print\(.*skipped this cycle.*\)\n\s+continue", cycle)
    assert sorted(skips) == ["non_norm", "norm"], skips
