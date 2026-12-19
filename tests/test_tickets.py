"""Every annotated Ticket agrees with its own mail, code and trace."""

from pathlib import Path

import pytest

from acu.evaluate import load_cases
from acu.leak import gives_fix
from acu.netiquette import check
from acu.ticket import failed_tests

DATA = Path(__file__).parent.parent / "data"
CASES = load_cases(DATA / "tickets") + load_cases(DATA / "dev")


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.ticket.id)
def test_annotation_matches_the_ticket(case):
    assert {v.rule for v in check(case.ticket)} == set(case.truth.netiquette)
    for p in case.truth.problems:
        assert set(p.failed_tests) <= failed_tests(case.ticket.trace)
        if p.file:
            lines = case.ticket.code_files[p.file].splitlines()
            assert p.line <= len(lines) and p.function in case.ticket.code_files[p.file]
            # A correct line that the student already wrote could not prove a leak.
            assert not gives_fix("\n".join(case.ticket.code_files.values()), p.fix)
