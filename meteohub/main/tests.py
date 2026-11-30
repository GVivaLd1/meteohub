from datetime import date, timedelta
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from main.models import City, WeatherReport


class ChartDataTests(TestCase):
    today = date(2026, 1, 15)

    @classmethod
    def setUpTestData(cls):
        cls.city = City.objects.create(name="Kyiv")

    def setUp(self):
        self.url = reverse("chart_data")
        view_date = self.enterContext(patch("main.views.date", wraps=date))
        view_date.today.return_value = self.today

    def create_report(
        self,
        source,
        target,
        *,
        horizon=0,
        min_temp=-4,
        max_temp=8,
        city=None,
    ):
        forecast_date = None if horizon is None else target - timedelta(days=horizon)
        WeatherReport.objects.create(
            city=self.city if city is None else city,
            source=source,
            target_date=target,
            forecast_date=forecast_date,
            min_temp=min_temp,
            max_temp=max_temp,
        )

    def get_city_series(self):
        response = self.client.get(self.url, {"city": self.city.name})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_requires_city(self):
        for params in ({}, {"city": ""}):
            with self.subTest(params=params):
                response = self.client.get(self.url, params)
                self.assertEqual(response.status_code, 400)

    def test_returns_not_found_for_unknown_city(self):
        response = self.client.get(self.url, {"city": "Unknown city"})

        self.assertEqual(response.status_code, 404)

    def test_city_lookup_ignores_case(self):
        target = self.today - timedelta(days=1)
        self.create_report("Open-Meteo", target)
        self.create_report("Sinoptik", target, horizon=1)

        response = self.client.get(self.url, {"city": "kYiV"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([series["name"] for series in response.json()], ["Sinoptik"])

    def test_averages_absolute_errors_across_matching_dates(self):
        first = self.today - timedelta(days=1)
        second = self.today - timedelta(days=2)
        self.create_report("Open-Meteo", first)
        self.create_report("Open-Meteo", second)
        self.create_report("Sinoptik", first, horizon=1, max_temp=14)
        self.create_report("Sinoptik", second, horizon=1, min_temp=0, max_temp=6)

        self.assertEqual(self.get_city_series(), [{
            "name": "Sinoptik",
            "data": [3.0, None, None, None, None, None],
            "max": [4.0, None, None, None, None, None],
            "min": [2.0, None, None, None, None, None],
            "counts": [2, 0, 0, 0, 0, 0],
        }])

    def test_rounds_all_three_metrics_to_one_decimal(self):
        for offset, (minimum, maximum) in enumerate([(-4, 9), (-5, 10), (-3, 6)], 1):
            target = self.today - timedelta(days=offset)
            self.create_report("Open-Meteo", target)
            self.create_report(
                "Sinoptik", target, horizon=2, min_temp=minimum, max_temp=maximum
            )

        series, = self.get_city_series()

        self.assertEqual(series["data"][1], 1.2)
        self.assertEqual(series["max"][1], 1.7)
        self.assertEqual(series["min"][1], 0.7)
        self.assertEqual(series["counts"][1], 3)

    def test_distinguishes_zero_error_from_missing_data(self):
        target = self.today - timedelta(days=1)
        self.create_report("Open-Meteo", target, min_temp=0, max_temp=8)
        self.create_report("Sinoptik", target, horizon=4, min_temp=0, max_temp=8)

        series, = self.get_city_series()

        expected = [None, None, None, 0.0, None, None]
        for metric in ("data", "max", "min"):
            with self.subTest(metric=metric):
                self.assertEqual(series[metric], expected)
        self.assertEqual(series["counts"], [0, 0, 0, 1, 0, 0])

    def test_groups_by_city_source_and_horizon(self):
        target = self.today - timedelta(days=1)
        second_city = City.objects.create(name="Lviv")
        self.create_report("Open-Meteo", target)
        self.create_report("Open-Meteo", target, city=second_city, max_temp=29)
        self.create_report("Sinoptik", target, horizon=1, max_temp=14)
        self.create_report("Sinoptik", target, horizon=6, max_temp=10)
        self.create_report("Meteofor", target, horizon=1, min_temp=0)
        self.create_report("Sinoptik", target, horizon=1, city=second_city, max_temp=39)

        result = self.get_city_series()

        self.assertCountEqual([item["name"] for item in result], ["Sinoptik", "Meteofor"])
        by_source = {item["name"]: item for item in result}
        self.assertEqual(by_source["Sinoptik"]["data"], [3.0, None, None, None, None, 1.0])
        self.assertEqual(by_source["Sinoptik"]["counts"], [1, 0, 0, 0, 0, 1])
        self.assertEqual(by_source["Meteofor"]["data"], [2.0, None, None, None, None, None])
        self.assertEqual(by_source["Meteofor"]["counts"], [1, 0, 0, 0, 0, 0])

    def test_excludes_forecasts_outside_horizons_one_through_six(self):
        target = self.today - timedelta(days=1)
        self.create_report("Open-Meteo", target)
        for source, horizon in (("Sinoptik", 0), ("Meteofor", 7), ("Foreca", -1)):
            self.create_report(source, target, horizon=horizon)

        self.assertEqual(self.get_city_series(), [])

    def test_limits_target_dates_to_inclusive_window(self):
        for offset, maximum in ((31, 28), (30, 12), (0, 10), (-1, 28)):
            target = self.today - timedelta(days=offset)
            self.create_report("Open-Meteo", target)
            self.create_report("Sinoptik", target, horizon=1, max_temp=maximum)

        series, = self.get_city_series()

        self.assertEqual(series["max"][0], 3.0)
        self.assertEqual(series["counts"][0], 2)

    def test_uses_only_same_day_open_meteo_records_as_reference(self):
        target = self.today - timedelta(days=1)
        without_reference = target - timedelta(days=1)
        self.create_report("Open-Meteo", target)
        self.create_report("Open-Meteo", target, horizon=2, min_temp=0, max_temp=16)
        self.create_report("Sinoptik", target, horizon=1, max_temp=14)
        self.create_report("Open-Meteo", without_reference, horizon=2)
        self.create_report("Sinoptik", without_reference, horizon=1, max_temp=20)

        series, = self.get_city_series()

        self.assertEqual(series["name"], "Sinoptik")
        self.assertEqual(series["max"][0], 6.0)
        self.assertEqual(series["min"][0], 0.0)
        self.assertEqual(series["counts"], [1, 0, 0, 0, 0, 0])

    def test_skips_incomplete_forecasts_and_references(self):
        target = self.today - timedelta(days=1)
        self.create_report("Open-Meteo", target)
        self.create_report("Sinoptik", target, horizon=1, max_temp=10)
        self.create_report("Sinoptik", target, horizon=None, max_temp=30)

        for offset, field in enumerate(("min_temp", "max_temp"), start=2):
            incomplete_forecast = self.today - timedelta(days=offset)
            incomplete_reference = self.today - timedelta(days=offset + 2)
            self.create_report("Open-Meteo", incomplete_forecast)
            self.create_report("Sinoptik", incomplete_forecast, horizon=1, **{field: None})
            self.create_report("Open-Meteo", incomplete_reference, **{field: None})
            self.create_report("Sinoptik", incomplete_reference, horizon=1, max_temp=18)

        series, = self.get_city_series()

        self.assertEqual(series["data"][0], 1.0)
        self.assertEqual(series["counts"], [1, 0, 0, 0, 0, 0])

    def test_returns_empty_series_when_there_are_no_reference_records(self):
        self.create_report("Sinoptik", self.today - timedelta(days=1), horizon=1)

        self.assertEqual(self.get_city_series(), [])

    def test_returns_empty_series_when_no_forecast_matches_a_reference_date(self):
        reference_date = self.today - timedelta(days=1)
        self.create_report("Open-Meteo", reference_date)
        self.create_report("Sinoptik", reference_date - timedelta(days=1), horizon=1)

        self.assertEqual(self.get_city_series(), [])
