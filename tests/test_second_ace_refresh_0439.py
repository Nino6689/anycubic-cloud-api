"""A second ACE unit that the cloud's printer record never mentions (0.4.39).

From a Kobra 4 with two ACE 2 Pro (hass-anycubic #51). The printer's own
record carries ``multi_color_box`` as one box, the first, while its firmware
list beside it names both units. The row for the same printer in the
account's printer list carries both boxes as they are now: taken mid-print,
the first read ``loaded_slot`` -1 and the second 1.

So the second unit was known only from an MQTT report, and nothing refreshed
it afterwards. A print fed from it was charged to no reel.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from test_filament_change_0435 import (
    KOBRA_S1,
    KOBRA_X,
    box,
    feed,
    loaded,
    make_printer,
    message,
    topic,
)
from test_printer_slot_0436 import cloud_info, extfilbox

from anycubic_cloud_api.api.functions import AnycubicAPIFunctions

KOBRA_4 = 20028


def fw(box_id):
    return {
        "box_id": box_id, "box_name": "ACE 2 Pro", "firmware_version": "1.1.37",
        "need_update": 0, "target_version": "1.1.37", "update_progress": 0,
        "force_update": 0, "time_cost": 0, "update_date": 0, "update_desc": "",
        "update_status": "",
    }


def live_box(box_id, loaded_slot=-1, humidity=30):
    b = box(box_id)
    b["loaded_slot"] = loaded_slot
    b["humidity"] = humidity
    return b


def list_row(boxes, printer_id=1):
    """This printer's row in the printer list, as far as the boxes go."""
    return {"id": printer_id, "multi_color_box": boxes}


def own_record(first_box, units=2):
    """The printer's own record: the first box only, every unit's firmware."""
    info = cloud_info(first_box, machine_type=KOBRA_4)
    info["multi_color_box_version"] = [fw(i) for i in range(units)]
    return info


def auto_update(printer, box_id, loaded_slot, machine_type=KOBRA_4):
    printer.process_mqtt_update(
        topic(machine_type, "multiColorBox"),
        message("multiColorBox", "autoUpdateInfo", "done", {"id": box_id, "loaded_slot": loaded_slot}),
    )


class TestThePrintersOwnRecordNamesOneBox:
    def test_the_firmware_list_gives_the_second_unit_away(self):
        printer = make_printer([box(0)], machine_type=KOBRA_4)
        assert not printer.declares_several_ace_units

        printer.update_from_info_json(own_record(live_box(0)))

        assert printer.connected_ace_units == 1
        assert printer.declares_several_ace_units

    def test_one_unit_is_not_several(self):
        printer = make_printer([box(0)], machine_type=KOBRA_4)

        printer.update_from_info_json(own_record(live_box(0), units=1))

        assert not printer.declares_several_ace_units

    def test_no_ace_at_all_is_not_several(self):
        assert not make_printer(None, machine_type=KOBRA_4).declares_several_ace_units

    def test_two_known_boxes_are_several_whatever_the_firmware_list_says(self):
        assert make_printer([box(0), box(1)], machine_type=KOBRA_4).declares_several_ace_units


class TestThePrinterListNamesEveryBox:
    def test_the_second_unit_appears_without_mqtt(self):
        printer = make_printer([box(0)], machine_type=KOBRA_4)

        took = printer.update_from_printer_list_json(
            list_row([live_box(0), live_box(1, loaded_slot=1, humidity=38)])
        )

        assert took is True
        assert printer.connected_ace_units == 2
        assert loaded(printer) == [-1, 1]
        assert printer.secondary_multi_color_box_loaded_slot == 1

    def test_the_second_unit_is_refreshed_not_only_found(self):
        """What it was first seen as is not what it stays."""
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)

        printer.update_from_printer_list_json(list_row([live_box(0), live_box(1, loaded_slot=2)]))
        assert loaded(printer) == [-1, 2]

        printer.update_from_printer_list_json(list_row([live_box(0, loaded_slot=3), live_box(1)]))
        assert loaded(printer) == [3, -1]

    def test_a_poll_of_the_printers_own_record_does_not_take_it_away_again(self):
        printer = make_printer([box(0)], machine_type=KOBRA_4)
        printer.update_from_printer_list_json(list_row([live_box(0), live_box(1, loaded_slot=1)]))

        printer.update_from_info_json(own_record(live_box(0)))

        assert printer.connected_ace_units == 2
        assert loaded(printer) == [-1, 1]

    def test_a_row_for_another_printer_changes_nothing(self):
        printer = make_printer([box(0)], machine_type=KOBRA_4)

        took = printer.update_from_printer_list_json(
            list_row([live_box(0), live_box(1)], printer_id=2)
        )

        assert took is False
        assert printer.connected_ace_units == 1

    @pytest.mark.parametrize("boxes", [None, [], {}, "x", live_box(0)])
    def test_a_row_without_a_list_of_boxes_changes_nothing(self, boxes):
        """Offline, the list may say nothing. That is not the units going."""
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        printer.multi_color_box[1].set_slot_loaded(2)

        took = printer.update_from_printer_list_json(list_row(boxes))

        assert took is False
        assert loaded(printer) == [-1, 2]

    @pytest.mark.parametrize("row", [None, "x", [], {}])
    def test_no_row_changes_nothing(self, row):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)

        assert printer.update_from_printer_list_json(row) is False
        assert printer.connected_ace_units == 2

    def test_boxes_that_cannot_be_read_leave_the_known_ones(self):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        printer.multi_color_box[1].set_slot_loaded(2)

        took = printer.update_from_printer_list_json(list_row([live_box(0), "not a box"]))

        assert took is False
        assert printer.connected_ace_units == 2
        assert loaded(printer) == [-1, 2]
        assert not printer.initialisation_error

    def test_a_strict_printer_does_not_raise_on_a_bad_row_either(self):
        """A refresh that adds to the printer's record must never fail it."""
        from anycubic_cloud_api.data_models.printer import AnycubicPrinter

        printer = AnycubicPrinter(
            api_parent=MagicMock(), machine_type=KOBRA_4, machine_name="Printer", id=1,
            multi_color_box=[box(0), box(1)],
        )

        assert printer.update_from_printer_list_json(list_row(["not a box"])) is False
        assert printer.connected_ace_units == 2

    def test_a_slot_the_printer_reported_still_wins_over_the_list(self):
        """As for the printer's own record (#34): the cloud's copy goes stale."""
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        auto_update(printer, 1, 3)

        printer.update_from_printer_list_json(list_row([live_box(0), live_box(1, loaded_slot=0)]))

        assert loaded(printer) == [-1, 3]


class TestOneRequestRefreshesEveryPrinter:
    @staticmethod
    def api(rows):
        api = MagicMock()
        api._fetch_api_resp = AsyncMock(return_value={"code": 1, "data": rows})
        return api

    async def test_each_printer_takes_its_own_row(self):
        first = make_printer([box(0)], machine_type=KOBRA_4)
        second = make_printer([box(0)], machine_type=KOBRA_4)
        second._id = 2
        api = self.api([
            list_row([live_box(0), live_box(1, loaded_slot=1)], printer_id=1),
            list_row([live_box(0, loaded_slot=2), live_box(1)], printer_id=2),
            "not a row",
        ])

        count = await AnycubicAPIFunctions.refresh_multi_color_boxes(api, [first, second])

        assert count == 2
        assert loaded(first) == [-1, 1]
        assert loaded(second) == [2, -1]
        api._fetch_api_resp.assert_awaited_once()

    async def test_a_printer_missing_from_the_list_is_left_alone(self):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        api = self.api([list_row([live_box(0), live_box(1)], printer_id=7)])

        assert await AnycubicAPIFunctions.refresh_multi_color_boxes(api, [printer]) == 0
        assert printer.connected_ace_units == 2

    async def test_no_printers_asks_nothing(self):
        api = self.api([])

        assert await AnycubicAPIFunctions.refresh_multi_color_boxes(api, []) == 0
        api._fetch_api_resp.assert_not_awaited()

    @pytest.mark.parametrize("resp", [None, {}, {"data": None}, {"data": "x"}, "x"])
    async def test_an_answer_without_rows_changes_nothing(self, resp):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        api = MagicMock()
        api._fetch_api_resp = AsyncMock(return_value=resp)

        assert await AnycubicAPIFunctions.refresh_multi_color_boxes(api, [printer]) == 0
        assert printer.connected_ace_units == 2


class TestOneNozzleOneLoadedSlot:
    """Every ACE feeds the same nozzle, so one loading says the rest are not."""

    def test_the_second_unit_loading_clears_the_first(self):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        auto_update(printer, 0, 2)
        assert loaded(printer) == [2, -1]

        auto_update(printer, 1, 1)

        assert loaded(printer) == [-1, 1]

    def test_and_back_again(self):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        auto_update(printer, 1, 1)

        auto_update(printer, 0, 3)

        assert loaded(printer) == [3, -1]

    def test_a_unit_unloading_says_nothing_about_the_other(self):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        auto_update(printer, 1, 1)

        auto_update(printer, 0, -1)

        assert loaded(printer) == [-1, 1]

    def test_the_cleared_unit_stays_cleared_through_a_cloud_poll(self):
        """Cleared is something the printer said, so a stale record doesn't undo it."""
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        auto_update(printer, 0, 2)
        auto_update(printer, 1, 1)

        printer.update_from_printer_list_json(
            list_row([live_box(0, loaded_slot=2), live_box(1, loaded_slot=1)])
        )

        assert loaded(printer) == [-1, 1]

    def test_a_filament_change_step_clears_the_other_unit_too(self):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_S1)
        feed(printer, "ace_filament_feeding", 2, 1, machine_type=KOBRA_S1)
        assert loaded(printer) == [1, -1]

        feed(printer, "ace_filament_feeding", 3, 2, machine_type=KOBRA_S1)

        assert loaded(printer) == [-1, 2]

    def test_a_finished_feed_clears_the_other_unit_too(self):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        auto_update(printer, 0, 2)

        printer.process_mqtt_update(
            topic(KOBRA_4, "multiColorBox"),
            message("multiColorBox", "feedFilament", "done", {
                "multi_color_box": [{
                    "id": 1, "loaded_slot": 0,
                    "feed_status": {"code": 200, "current_status": 0, "slot_index": 0, "type": 1},
                }],
            }),
        )

        assert loaded(printer) == [-1, 0]

    def test_a_cleared_unit_reads_as_the_printers_word(self):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        assert [b.loaded_slot_from_printer for b in printer.multi_color_box] == [False, False]

        auto_update(printer, 1, 1)

        assert [b.loaded_slot_from_printer for b in printer.multi_color_box] == [False, True]

        auto_update(printer, 0, 2)

        assert [b.loaded_slot_from_printer for b in printer.multi_color_box] == [True, True]

    def test_a_single_unit_is_untouched(self):
        printer = make_printer([box(0)], machine_type=KOBRA_4)

        auto_update(printer, 0, 2)

        assert loaded(printer) == [2]

    def test_a_printer_with_its_own_feeder_is_left_as_it_was(self):
        """A Kobra X beside an ACE: not known well enough to say (#33)."""
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_X)
        auto_update(printer, 0, 2, machine_type=KOBRA_X)

        auto_update(printer, 1, 1, machine_type=KOBRA_X)

        assert loaded(printer) == [2, 1]


class TestThePrintersOwnBoxAndSlotReading:
    """ "<box>-<slot>", both from 0, sent as a filament change completes."""

    @pytest.mark.parametrize(("reading", "expected"), [
        ("0-3", [3, -1]),
        ("1-1", [-1, 1]),
    ])
    def test_on_a_printer_of_aces_the_box_is_the_unit(self, reading, expected):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)

        extfilbox(printer, reading, machine_type=KOBRA_4)

        assert loaded(printer) == expected

    def test_it_moves_between_units(self):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        extfilbox(printer, "0-3", machine_type=KOBRA_4)

        extfilbox(printer, "1-1", machine_type=KOBRA_4)

        assert loaded(printer) == [-1, 1]

    @pytest.mark.parametrize("reading", ["2-0", "1-4", "", "-1--1", "x"])
    def test_a_box_or_slot_that_is_not_there_changes_nothing(self, reading):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_4)
        extfilbox(printer, "1-1", machine_type=KOBRA_4)

        extfilbox(printer, reading, machine_type=KOBRA_4)

        assert loaded(printer) == [-1, 1]

    def test_beside_a_feeder_of_its_own_nothing_is_guessed(self):
        printer = make_printer([box(0), box(1)], machine_type=KOBRA_X)

        extfilbox(printer, "1-1")

        assert loaded(printer) == [-1, -1]
