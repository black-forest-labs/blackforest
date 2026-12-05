"""Polling progress goes through logging; the billing fields reach the caller.

BFLClient._request is replaced with canned API responses: no API key, no network.
"""

import logging

import pytest

from blackforest import BFLClient
from blackforest.client import BFLError
from blackforest.types.general.client_config import ClientConfig

SUBMIT = {
    "id": "task-1",
    "polling_url": "https://api.bfl.ai/v1/get_result?id=task-1",
    "cost": 4.0,
    "input_mp": 0.0,
    "output_mp": 0.26,
}
PENDING = {"id": "task-1", "status": "Pending", "result": None}
READY = {
    "id": "task-1",
    "status": "Ready",
    "result": {"sample": "https://delivery.example/sample.jpeg", "seed": 7},
}
INPUTS = {"prompt": "a lighthouse on a cliff at dusk", "width": 512, "height": 512}


def _client(*responses):
    client = BFLClient(api_key="test-key")
    replies = iter(responses)
    client._request = lambda method, endpoint, **kwargs: next(replies)
    return client


def _sync():
    return ClientConfig(sync=True, polling_interval=0.1, timeout=10)


def _async():
    return ClientConfig(sync=False)


def test_sync_generate_writes_nothing_to_stdout(capsys):
    _client(SUBMIT, PENDING, READY).generate("flux-pro-1.1", INPUTS, _sync())

    assert capsys.readouterr().out == ""


def test_polling_progress_is_logged_at_debug(caplog):
    with caplog.at_level(logging.DEBUG, logger="blackforest"):
        _client(SUBMIT, PENDING, READY).generate("flux-pro-1.1", INPUTS, _sync())

    attempts = [r for r in caplog.records if "Attempt" in r.getMessage()]
    assert [r.levelno for r in attempts] == [logging.DEBUG, logging.DEBUG]
    assert attempts[0].getMessage() == "Polling task task-1 for result. Attempt 1 of 60"


def test_tracking_usage_writes_nothing_to_stdout(capsys):
    _client({}).track_usage_via_api("flux-dev", 1)

    assert capsys.readouterr().out == ""


def test_async_response_carries_the_submit_cost():
    response = _client(SUBMIT).generate("flux-pro-1.1", INPUTS, _async())

    assert (response.cost, response.input_mp, response.output_mp) == (4.0, 0.0, 0.26)


def test_sync_response_carries_the_submit_cost():
    response = _client(SUBMIT, READY).generate("flux-pro-1.1", INPUTS, _sync())

    assert (response.cost, response.input_mp, response.output_mp) == (4.0, 0.0, 0.26)


def test_sync_response_prefers_the_settled_cost_from_the_final_poll():
    submit = {**SUBMIT, "cost": None}
    settled = {**READY, "cost": 75.0}

    response = _client(submit, settled).generate("flux-pro-1.1", INPUTS, _sync())

    assert response.cost == 75.0


def test_a_response_without_cost_fields_still_parses():
    submit = {"id": "task-1", "polling_url": SUBMIT["polling_url"]}

    response = _client(submit).generate("flux-pro-1.1", INPUTS, _async())

    assert (response.cost, response.input_mp, response.output_mp) == (None, None, None)


def test_a_failed_task_still_raises():
    failed = {"id": "task-1", "status": "failed", "error": "boom"}
    with pytest.raises(BFLError, match="boom"):
        _client(SUBMIT, failed).generate("flux-pro-1.1", INPUTS, _sync())
