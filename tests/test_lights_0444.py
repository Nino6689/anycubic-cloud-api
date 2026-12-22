"""A printer with two lights: each one read and switched by its own type (#63).

A Kobra X reports two lights in its light query: type 1, the head light,
and type 3, the camera light. Only the lowest type was ever read or
switched, so the camera light, the one LED the owner can see, could not be
controlled. The lowest type stays the printer light.
"""

import logging
from unittest.mock import AsyncMock, MagicMock

from test_filament_change_0435 import KOBRA_X, make_printer, message, topic

from anycubic_cloud_api.api.functions import AnycubicAPIFunctions


def query(*lights):
    return message("light", "query", "done", {"lights": list(lights)})


def light(light_type, status, brightness=100):
    return {"type": light_type, "status": status, "brightness": brightness}


def apply(printer, payload):
    printer.process_mqtt_update(topic(KOBRA_X, "light"), payload)


def kobra_x():
    printer = make_printer([])
    apply(printer, query(light(3, 0, 0), light(1, 1)))
    return printer


def test_both_lights_are_known_lowest_first():
    printer = kobra_x()

    assert printer.light_types == [1, 3]
    assert printer.light_type == 1


def test_each_light_reads_its_own_state():
    printer = kobra_x()

    assert printer.light_is_on_for_type(1) is True
    assert printer.light_is_on_for_type(3) is False
    assert printer.light_is_on is True  # the printer light, type 1


def test_a_light_not_reported_reads_none():
    printer = make_printer([])

    assert printer.light_types == []
    assert printer.light_is_on_for_type(3) is None


def test_a_control_report_changes_only_its_own_light():
    printer = kobra_x()

    apply(printer, message("light", "control", "done", light(3, 1)))

    assert printer.light_is_on_for_type(3) is True
    assert printer.light_is_on_for_type(1) is True

    apply(printer, message("light", "control", "done", light(1, 0, 0)))

    assert printer.light_is_on_for_type(1) is False
    assert printer.light_is_on_for_type(3) is True


def _api():
    api = AnycubicAPIFunctions.__new__(AnycubicAPIFunctions)
    api._send_anycubic_order = AsyncMock(return_value="msg")
    api._debug_logger = logging.getLogger("test_lights")
    return api


def _sent_light(api):
    (call,) = api._send_anycubic_order.await_args_list
    return call.kwargs["order_request"].order_data


async def test_the_camera_light_is_switched_by_its_type():
    api = _api()
    printer = kobra_x()

    await api.set_printer_light(printer, light_on=True, brightness=100, project=MagicMock(id=7), light_type=3)

    assert _sent_light(api) == {"type": 3, "status": 1, "brightness": 100}


async def test_no_type_still_switches_the_printer_light():
    api = _api()
    printer = kobra_x()

    await api.set_printer_light(printer, light_on=False, project=MagicMock(id=7))

    assert _sent_light(api) == {"type": 1, "status": 0, "brightness": 0}


async def test_the_printer_passes_the_type_through():
    printer = kobra_x()
    printer._api_parent.set_printer_light = AsyncMock()

    await printer.set_light(light_on=True, brightness=100, light_type=3)

    assert printer._api_parent.set_printer_light.await_args.kwargs["light_type"] == 3
