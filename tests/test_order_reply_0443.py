"""An order the cloud accepts without an order id is not an error (#58).

At the start of a job the cloud can answer an order with ``code`` 1 and
"Operation successful" but no ``msgid``. That was logged as an ERROR,
"Empty reply when sending order", although the order went through.
"""

import logging
from unittest.mock import AsyncMock, MagicMock

import pytest

from anycubic_cloud_api.api.functions import AnycubicAPIFunctions
from anycubic_cloud_api.exceptions.exceptions import AnycubicAPIError


def _api(response):
    api = AnycubicAPIFunctions.__new__(AnycubicAPIFunctions)
    api._fetch_api_resp = AsyncMock(return_value=response)
    api._send_anycubic_order_over_lan = MagicMock(return_value=None)
    api._debug_logger = logging.getLogger("test_order_reply")
    return api


def _order():
    order = MagicMock()
    order.order_request_data = {"order_id": 1}
    return order


async def test_accepted_without_an_order_id_is_debug_only(caplog):
    api = _api({"code": 1, "msg": "Operation successful", "data": {}})
    with caplog.at_level(logging.DEBUG, logger="test_order_reply"):
        assert await api._send_anycubic_order(_order()) is None
    assert [r.levelno for r in caplog.records] == [logging.DEBUG]
    assert "accepted the order without an order id" in caplog.text
    assert "Empty reply" not in caplog.text


async def test_no_order_id_and_no_success_code_is_still_an_error(caplog):
    api = _api({"code": 0, "msg": "Something odd", "data": {}})
    with caplog.at_level(logging.DEBUG, logger="test_order_reply"):
        assert await api._send_anycubic_order(_order()) is None
    assert [r.levelno for r in caplog.records] == [logging.ERROR]
    assert "Empty reply when sending order to Anycubic Cloud, message: Something odd" in caplog.text


async def test_an_order_id_is_returned_and_nothing_logged(caplog):
    api = _api({"code": 1, "msg": "Operation successful", "data": {"msgid": "abc"}})
    with caplog.at_level(logging.DEBUG, logger="test_order_reply"):
        assert await api._send_anycubic_order(_order()) == "abc"
    assert caplog.records == []


async def test_no_data_at_all_still_raises():
    api = _api({"code": 0, "msg": "Failed", "data": None})
    with pytest.raises(AnycubicAPIError):
        await api._send_anycubic_order(_order())
