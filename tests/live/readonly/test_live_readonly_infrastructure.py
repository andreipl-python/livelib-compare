"""Structural smoke test for the explicit live-readonly suite.

This file intentionally performs no network access. Real LiveLib checks are added
by later backlog tasks.
"""

import pytest

pytestmark = pytest.mark.live_readonly


def test_live_readonly_suite_can_be_selected_explicitly():
    assert True
