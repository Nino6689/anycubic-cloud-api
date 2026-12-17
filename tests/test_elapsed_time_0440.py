"""A cloud elapsed time longer than the job has existed (0.4.40).

From a Kobra S1 on cloud and MQTT (hass-anycubic #55), on 0.4.39. While the
printer heated, before its first report on the new job, the elapsed time
read 967: the job list's ``print_time`` for a job created minutes before.
The same list gave finished jobs 1571 and 3358 minutes against 378 and 369
from creation to end. No job prints for longer than it has existed.
"""

import time
from unittest.mock import MagicMock

from test_elapsed_time_0439 import printer_says, report
from test_project_null_status import project_json

from anycubic_cloud_api.data_models.project import AnycubicProject

MINUTE = 60


def job(print_time, created, end=0, settings=None, job_id=7):
    return AnycubicProject.from_list_json(
        MagicMock(),
        project_json(
            id=job_id, taskid=job_id, print_time=print_time, settings=settings,
            create_time=created, end_time=end, print_status=1 if not end else 2,
        ),
    )


class TestWhileItHeats:
    def test_the_figure_from_the_issue_is_unknown_not_shown(self):
        assert job(967, int(time.time()) - 4 * MINUTE).print_time_elapsed_minutes is None

    def test_a_figure_that_fits_the_clock_is_kept(self):
        assert job(30, int(time.time()) - 45 * MINUTE).print_time_elapsed_minutes == 30

    def test_a_minute_or_two_over_is_the_clocks_and_is_kept(self):
        assert job(6, int(time.time()) - 4 * MINUTE).print_time_elapsed_minutes == 6

    def test_the_printers_first_report_is_taken(self):
        heating = job(967, int(time.time()) - 4 * MINUTE)

        printer_says(heating, 2)

        assert heating.print_time_elapsed_minutes == 2

    def test_a_refresh_still_heating_shows_nothing_stale(self):
        created = int(time.time()) - 4 * MINUTE
        heating = job(967, created)

        heating.update_with_project(job(967, created))

        assert heating.print_time_elapsed_minutes is None


class TestAFinishedJob:
    def test_a_figure_past_its_end_is_unknown(self):
        created = 1797460483
        assert job(1571, created, end=created + 378 * MINUTE).print_time_elapsed_minutes is None

    def test_a_figure_within_its_run_is_kept(self):
        created = 1796997334
        assert job(369, created, end=created + 380 * MINUTE).print_time_elapsed_minutes == 369


class TestWhatIsLeftAlone:
    def test_the_printers_report_in_the_record_is_taken_as_it_comes(self):
        assert job(967, int(time.time()) - 4 * MINUTE, settings=report(4)).print_time_elapsed_minutes == 4

    def test_a_job_with_no_creation_time_keeps_its_figure(self):
        assert job(967, 0).print_time_elapsed_minutes == 967
