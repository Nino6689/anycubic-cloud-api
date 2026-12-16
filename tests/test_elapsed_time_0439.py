"""A job's elapsed time, and whose word to take for it (0.4.39).

From a Kobra S1 on cloud and MQTT (hass-anycubic #55). During a six-hour
print the elapsed time read 3, 3358, 4, 3358, 5 ... and ended on 3358. The
printer counted up over MQTT; every cloud refresh then wrote the job
record's own ``print_time`` over it, and that figure was stale. When the job
ended the printer went quiet, so the stale figure was the one left.

A job record carries two figures: the cloud's ``print_time``, and the
printer's last report whole, as ``settings``.
"""

from unittest.mock import MagicMock

import pytest
from test_project_null_status import project_json

from anycubic_cloud_api.data_models.project import AnycubicProject

STALE = 3358


def report(print_time, **more):
    """The printer's last report, as the job record keeps it."""
    return {
        "filename": "part.gcode", "progress": 10, "state": "printing",
        "curr_layer": 5, "total_layers": 100, "remain_time": 300,
        "supplies_usage": 120, "print_time": print_time, **more,
    }


def record(print_time=STALE, settings=None, job_id=7):
    return AnycubicProject.from_list_json(
        MagicMock(),
        project_json(id=job_id, taskid=job_id, print_time=print_time, settings=settings),
    )


def printer_says(project, print_time):
    project.update_with_mqtt_print_status_data(None, {"print_time": print_time})


class TestWhatAJobRecordSays:
    def test_the_printers_report_is_taken_over_the_clouds_figure(self):
        assert record(STALE, report(5)).print_time_elapsed_minutes == 5

    def test_a_report_kept_as_text_reads_the_same(self):
        import json

        assert record(STALE, json.dumps(report(5))).print_time_elapsed_minutes == 5

    def test_where_they_agree_nothing_changes(self):
        assert record(116, report(116)).print_time_elapsed_minutes == 116

    def test_no_report_leaves_the_clouds_figure(self):
        assert record(42, None).print_time_elapsed_minutes == 42

    def test_a_report_without_the_time_leaves_the_clouds_figure(self):
        settings = report(0)
        del settings["print_time"]

        assert record(42, settings).print_time_elapsed_minutes == 42

    def test_zero_minutes_is_a_reading(self):
        assert record(STALE, report(0)).print_time_elapsed_minutes == 0

    @pytest.mark.parametrize("value", [None, True, "", "soon", -1, [], {}])
    def test_a_time_that_is_not_one_leaves_the_clouds_figure(self, value):
        assert record(42, report(value)).print_time_elapsed_minutes == 42

    @pytest.mark.parametrize(("value", "minutes"), [("17", 17), (17.0, 17)])
    def test_a_time_in_another_form_is_still_read(self, value, minutes):
        assert record(42, report(value)).print_time_elapsed_minutes == minutes


class TestACloudRefreshAfterThePrinterHasSpoken:
    def test_the_stale_figure_no_longer_comes_back(self):
        """The whole report: 3, 3358, 4, 3358, 5 ..."""
        job = record(STALE)
        seen = []

        for minute in (3, 4, 5):
            printer_says(job, minute)
            seen.append(job.print_time_elapsed_minutes)
            assert job.update_with_project(record(STALE)) is True
            seen.append(job.print_time_elapsed_minutes)

        assert seen == [3, 3, 4, 4, 5, 5]

    def test_it_stays_right_once_the_printer_goes_quiet(self):
        job = record(STALE)
        printer_says(job, 369)

        for _ in range(3):
            job.update_with_project(record(STALE))

        assert job.print_time_elapsed_minutes == 369

    def test_an_older_copy_of_the_printers_report_does_not_wind_it_back(self):
        job = record(STALE)
        printer_says(job, 100)

        job.update_with_project(record(STALE, report(99)))

        assert job.print_time_elapsed_minutes == 100

    def test_a_newer_copy_of_the_printers_report_moves_it_on(self):
        """MQTT has dropped mid-print; the record still hears the printer."""
        job = record(STALE)
        printer_says(job, 100)

        job.update_with_project(record(STALE, report(104)))

        assert job.print_time_elapsed_minutes == 104

    def test_the_clouds_own_figure_never_moves_it_even_forwards(self):
        job = record(STALE)
        printer_says(job, 100)

        job.update_with_project(record(101))

        assert job.print_time_elapsed_minutes == 100

    def test_a_refresh_with_no_figure_keeps_the_printers(self):
        job = record(STALE)
        printer_says(job, 100)

        job.update_with_project(record(None))

        assert job.print_time_elapsed_minutes == 100

    def test_the_rest_of_the_refresh_still_applies(self):
        job = record(STALE)
        printer_says(job, 100)

        job.update_with_project(
            AnycubicProject.from_list_json(
                MagicMock(), project_json(id=7, taskid=7, print_time=STALE, progress=55)
            )
        )

        assert job.progress_percentage == 55


class TestACloudRefreshBeforeThePrinterHasSpoken:
    def test_the_refresh_is_the_only_word_there_is(self):
        job = record(10)

        job.update_with_project(record(12))

        assert job.print_time_elapsed_minutes == 12

    def test_and_may_go_down_as_well_as_up(self):
        """Nothing to protect: whatever the record says now is all there is."""
        job = record(STALE)

        job.update_with_project(record(STALE, report(6)))

        assert job.print_time_elapsed_minutes == 6

    def test_a_report_without_a_time_does_not_count_as_the_printer_speaking(self):
        job = record(10)
        job.update_with_mqtt_print_status_data(None, {"progress": 20})

        job.update_with_project(record(12))

        assert job.print_time_elapsed_minutes == 12


def test_another_job_is_not_held_to_the_last_ones_time():
    job = record(STALE, job_id=7)
    printer_says(job, 369)

    assert job.update_with_project(record(2, job_id=8)) is False
    assert record(2, job_id=8).print_time_elapsed_minutes == 2
