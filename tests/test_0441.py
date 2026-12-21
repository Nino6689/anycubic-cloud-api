"""0.4.41: which ACE unit is feeding, and a printer the cloud has no data for.

#51, a Kobra 4 with two ACE 2 Pro: an ACE 2 Pro marks every slot holding a
reel with status 5, so the "slot marked loaded" fallback (from a Kobra S1,
where only the feeding slot carries it) read the idle first unit as feeding
from its first reel. While the second unit fed, both units seemed loaded and
nothing was charged; between colour changes the first unit's reel was.

#59, a Kobra S1 on a web token: the printer's record came back with nothing
in it, and reading it raised "'NoneType' object has no attribute 'get'".
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from test_filament_change_0435 import KOBRA_S1, box, make_printer
from test_printer_slot_0436 import cloud_info

from anycubic_cloud_api.api.functions import AnycubicAPIFunctions

KOBRA_4 = 20028


def ace(box_id, loaded_slot=-1, statuses=(5, 5, 5, 5)):
    b = box(box_id, slots=len(statuses))
    b["loaded_slot"] = loaded_slot
    for slot, status in zip(b["slots"], statuses, strict=True):
        slot["status"] = status
    return b


class TestWhichUnitIsFeeding:
    def test_the_second_unit_feeding_is_not_hidden_by_the_first_units_reels(self):
        """The #51 mid-print case with the units the other way round."""
        printer = make_printer([ace(0), ace(1, loaded_slot=1)], machine_type=KOBRA_4)

        assert printer.primary_multi_color_box_loaded_slot is None
        assert printer.secondary_multi_color_box_loaded_slot == 1

    def test_the_first_unit_feeding_reads_as_before(self):
        """As the #51 mid-print file had it: the first unit on slot 1."""
        printer = make_printer([ace(0, loaded_slot=1), ace(1)], machine_type=KOBRA_4)

        assert printer.primary_multi_color_box_loaded_slot == 1
        assert printer.secondary_multi_color_box_loaded_slot is None

    def test_every_reel_marked_loaded_says_nothing_about_which_feeds(self):
        printer = make_printer([ace(0)], machine_type=KOBRA_4)

        assert printer.primary_multi_color_box_loaded_slot is None

    def test_the_kobra_s1_case_still_falls_back_on_its_one_loaded_slot(self):
        printer = make_printer([ace(0, statuses=(4, 4, 5, 4))], machine_type=KOBRA_S1)

        assert printer.primary_multi_color_box_loaded_slot == 2

    def test_no_fallback_while_another_unit_names_its_own_slot(self):
        printer = make_printer(
            [ace(0, statuses=(4, 5, 4, 4)), ace(1, loaded_slot=3)],
            machine_type=KOBRA_4,
        )

        assert printer.primary_multi_color_box_loaded_slot is None
        assert printer.secondary_multi_color_box_loaded_slot == 3


class TestAPrinterRecordWithoutBase:
    def test_a_null_base_reads_as_no_extra_data(self):
        from anycubic_cloud_api.data_models.printer import AnycubicPrinter

        info = cloud_info([ace(0)], machine_type=KOBRA_S1)
        info["base"] = None

        printer = AnycubicPrinter.from_info_json(MagicMock(), info)

        assert printer.id == 1
        assert printer.machine_mac is None

    def test_a_refresh_with_a_null_base_still_applies(self):
        printer = make_printer([ace(0)], machine_type=KOBRA_S1)
        info = cloud_info([ace(0, loaded_slot=2)], machine_type=KOBRA_S1)
        info["base"] = None
        info["name"] = "Renamed"

        printer.update_from_info_json(info)

        assert printer.name == "Renamed"


class TestTheCloudAnswersWithNoPrinter:
    @staticmethod
    def api(resp):
        api = MagicMock()
        api._fetch_api_resp = AsyncMock(return_value=resp)
        return api

    @pytest.mark.parametrize(
        "resp",
        [
            {"code": 1, "msg": "success", "data": None},
            {"code": 1, "msg": "success"},
            {"code": 1, "msg": "success", "data": []},
        ],
    )
    async def test_no_printer_is_none_not_a_crash(self, resp):
        api = self.api(resp)

        assert await AnycubicAPIFunctions.printer_info_for_id(api, 1) is None
        api._log_to_warn.assert_called_once()

    async def test_a_refresh_with_no_printer_leaves_the_printer_alone(self):
        printer = make_printer([ace(0)], machine_type=KOBRA_S1)
        api = self.api({"code": 1, "msg": "success", "data": None})

        result = await AnycubicAPIFunctions.printer_info_for_id(api, 1, printer)

        assert result is None
        assert printer.connected_ace_units == 1
