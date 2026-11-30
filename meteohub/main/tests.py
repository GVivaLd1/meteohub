from datetime import UTC, date, datetime, timedelta
from re import findall
from unittest import expectedFailure
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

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
            "comparison": [None] * 6,
            "bias": {
                "max": [2.0, None, None, None, None, None],
                "min": [2.0, None, None, None, None, None],
            },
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

    def test_bias_keeps_direction_and_shows_gaps_by_horizon(self):
        first = self.today - timedelta(days=1)
        second = self.today - timedelta(days=2)
        third = self.today - timedelta(days=3)
        for target in (first, second, third):
            self.create_report("Open-Meteo", target)

        self.create_report("Sinoptik", first, horizon=1, max_temp=14, min_temp=-8)
        self.create_report("Sinoptik", second, horizon=1, max_temp=6, min_temp=-6)
        self.create_report("Sinoptik", third, horizon=6, min_temp=-2)
        self.create_report("Meteofor", first, horizon=1, max_temp=5, min_temp=-2)

        by_source = {series["name"]: series for series in self.get_city_series()}

        self.assertEqual(by_source["Sinoptik"]["bias"], {
            "max": [2.0, None, None, None, None, 0.0],
            "min": [-3.0, None, None, None, None, 2.0],
        })
        self.assertEqual(by_source["Meteofor"]["bias"]["max"][0], -3.0)
        self.assertEqual(by_source["Meteofor"]["bias"]["min"][0], 2.0)
        self.assertEqual(by_source["Sinoptik"]["max"][0], 4.0)

    def test_bias_can_be_zero_when_errors_in_opposite_directions_cancel(self):
        first = self.today - timedelta(days=1)
        second = self.today - timedelta(days=2)
        self.create_report("Open-Meteo", first)
        self.create_report("Open-Meteo", second)
        self.create_report("Sinoptik", first, horizon=2, max_temp=11, min_temp=-6)
        self.create_report("Sinoptik", second, horizon=2, max_temp=5, min_temp=-2)

        series, = self.get_city_series()

        self.assertEqual(series["bias"]["max"][1], 0.0)
        self.assertEqual(series["bias"]["min"][1], 0.0)
        self.assertEqual(series["max"][1], 3.0)
        self.assertEqual(series["min"][1], 2.0)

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

    def test_comparison_averages_only_dates_shared_at_the_same_horizon(self):
        first = self.today - timedelta(days=1)
        second = self.today - timedelta(days=2)
        third = self.today - timedelta(days=3)
        for target in (first, second, third):
            self.create_report("Open-Meteo", target)

        self.create_report("Sinoptik", first, horizon=1, max_temp=14)
        self.create_report("Sinoptik", second, horizon=1, min_temp=0, max_temp=6)
        self.create_report("Meteofor", first, horizon=1, max_temp=12)
        self.create_report("Meteofor", third, horizon=1, max_temp=20)
        self.create_report("Foreca", first, horizon=2)

        by_source = {series["name"]: series for series in self.get_city_series()}

        self.assertEqual(by_source["Sinoptik"]["max"][0], 4.0)
        self.assertEqual(by_source["Sinoptik"]["counts"][0], 2)
        self.assertEqual(by_source["Meteofor"]["max"][0], 8.0)
        self.assertEqual(by_source["Meteofor"]["counts"][0], 2)
        self.assertEqual(
            by_source["Sinoptik"]["comparison"][0],
            {"data": 3.0, "max": 6.0, "min": 0.0, "count": 1},
        )
        self.assertEqual(
            by_source["Meteofor"]["comparison"][0],
            {"data": 2.0, "max": 4.0, "min": 0.0, "count": 1},
        )
        self.assertEqual(by_source["Foreca"]["comparison"], [None] * 6)

    def test_comparison_is_empty_if_sources_have_no_dates_in_common(self):
        first = self.today - timedelta(days=1)
        second = self.today - timedelta(days=2)
        self.create_report("Open-Meteo", first)
        self.create_report("Open-Meteo", second)
        self.create_report("Sinoptik", first, horizon=1)
        self.create_report("Meteofor", second, horizon=1)

        series = self.get_city_series()

        self.assertEqual(len(series), 2)
        for source in series:
            with self.subTest(source=source["name"]):
                self.assertEqual(source["data"][0], 0.0)
                self.assertEqual(source["counts"][0], 1)
                self.assertEqual(source["comparison"], [None] * 6)

    def test_comparison_requires_a_date_shared_by_every_source_at_the_horizon(self):
        first = self.today - timedelta(days=1)
        second = self.today - timedelta(days=2)
        for target in (first, second):
            self.create_report("Open-Meteo", target)

        self.create_report("Sinoptik", first, horizon=3)
        self.create_report("Sinoptik", second, horizon=3)
        self.create_report("Meteofor", first, horizon=3)
        self.create_report("Foreca", second, horizon=3)

        series = self.get_city_series()

        self.assertEqual(len(series), 3)
        self.assertTrue(all(source["comparison"][2] is None for source in series))


class ForecastHistoryTests(TestCase):
    today = date(2026, 1, 15)

    @classmethod
    def setUpTestData(cls):
        cls.city = City.objects.create(name="Київ")

    def setUp(self):
        self.url = reverse("forecast_history")
        view_date = self.enterContext(patch("main.views.date", wraps=date))
        view_date.today.return_value = self.today

    def create_report(self, source, target, *, horizon=0, max_temp=3, min_temp=-5, city=None):
        forecast_date = None if horizon is None else target - timedelta(days=horizon)
        WeatherReport.objects.create(
            city=self.city if city is None else city,
            source=source,
            target_date=target,
            forecast_date=forecast_date,
            max_temp=max_temp,
            min_temp=min_temp,
        )

    def get_days(self):
        response = self.client.get(self.url, {"city": self.city.name})
        self.assertEqual(response.status_code, 200)
        return response.json()["days"]

    def test_requires_a_known_city(self):
        for params, status in (
            ({}, 400),
            ({"city": ""}, 400),
            ({"city": "Невідоме місто"}, 404),
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get(self.url, params).status_code, status)

    def test_returns_saved_temperatures_from_horizon_six_to_one_for_each_date(self):
        latest = self.today - timedelta(days=1)
        earlier = self.today - timedelta(days=3)
        self.create_report("Open-Meteo", latest)
        self.create_report("Open-Meteo", earlier, max_temp=5, min_temp=-6)
        self.create_report("Sinoptik", latest, horizon=6, max_temp=12, min_temp=-1)
        self.create_report("Sinoptik", latest, horizon=3, max_temp=7, min_temp=0)
        self.create_report("Sinoptik", latest, horizon=1, max_temp=4, min_temp=-3)
        self.create_report("Meteofor", latest, horizon=2, max_temp=5, min_temp=-4)
        self.create_report("Sinoptik", earlier, horizon=1, max_temp=6)

        self.assertEqual(self.get_days(), [
            {
                "date": "2026-01-14",
                "reference": {"max": 3, "min": -5},
                "series": [
                    {
                        "name": "Meteofor",
                        "max": [None, None, None, None, 5, None],
                        "min": [None, None, None, None, -4, None],
                    },
                    {
                        "name": "Sinoptik",
                        "max": [12, None, None, 7, None, 4],
                        "min": [-1, None, None, 0, None, -3],
                    },
                ],
            },
            {
                "date": "2026-01-12",
                "reference": {"max": 5, "min": -6},
                "series": [
                    {
                        "name": "Sinoptik",
                        "max": [None, None, None, None, None, 6],
                        "min": [None, None, None, None, None, -5],
                    },
                ],
            },
        ])

    def test_limits_history_to_past_thirty_days_and_the_requested_city(self):
        latest = self.today - timedelta(days=1)
        oldest = self.today - timedelta(days=30)
        past_window = oldest - timedelta(days=1)
        other_city = City.objects.create(name="Львів")
        for target in (latest, oldest, past_window, self.today):
            self.create_report("Open-Meteo", target)
            self.create_report("Sinoptik", target, horizon=1)
        self.create_report("Open-Meteo", latest, city=other_city, max_temp=20)
        self.create_report("Meteofor", latest, city=other_city, horizon=1, max_temp=25)

        days = self.get_days()

        self.assertEqual([day["date"] for day in days], [latest.isoformat(), oldest.isoformat()])
        self.assertEqual(days[0]["reference"]["max"], 3)
        self.assertEqual([item["name"] for item in days[0]["series"]], ["Sinoptik"])

    def test_requires_same_day_open_meteo_reference_and_valid_horizons(self):
        target = self.today - timedelta(days=1)
        without_reference = self.today - timedelta(days=2)
        self.create_report("Open-Meteo", target)
        self.create_report("Open-Meteo", target, horizon=2, max_temp=25)
        self.create_report("Open-Meteo", without_reference, horizon=2, max_temp=25)
        self.create_report("Sinoptik", without_reference, horizon=1)
        self.create_report("Sinoptik", target, horizon=1, max_temp=4)
        for horizon in (-1, 0, 7, None):
            self.create_report("Meteofor", target, horizon=horizon, max_temp=25)

        day, = self.get_days()

        self.assertEqual(day["date"], target.isoformat())
        self.assertEqual(day["reference"]["max"], 3)
        self.assertEqual([item["name"] for item in day["series"]], ["Sinoptik"])

    def test_preserves_available_temperature_when_other_metric_is_missing(self):
        target = self.today - timedelta(days=1)
        self.create_report("Open-Meteo", target, max_temp=0, min_temp=None)
        self.create_report("Sinoptik", target, horizon=3, max_temp=0)
        self.create_report("Sinoptik", target, horizon=1, max_temp=1, min_temp=None)
        self.create_report("Meteofor", target, horizon=1, max_temp=None)

        day, = self.get_days()

        self.assertEqual(day["reference"], {"max": 0, "min": None})
        self.assertEqual(day["series"], [{
            "name": "Sinoptik",
            "max": [None, None, None, 0, None, 1],
            "min": [None] * 6,
        }])

    def test_returns_empty_history_when_no_temperatures_can_be_compared(self):
        target = self.today - timedelta(days=1)
        self.create_report("Open-Meteo", target, max_temp=3, min_temp=None)
        self.create_report("Sinoptik", target, horizon=1, max_temp=None, min_temp=-5)

        self.assertEqual(self.get_days(), [])


class WeatherApiTests(TestCase):
    today = date(2026, 1, 29)

    @classmethod
    def setUpTestData(cls):
        cls.city = City.objects.create(name="Київ")

    def setUp(self):
        self.url = reverse("api_weather")
        view_date = self.enterContext(patch("main.views.date", wraps=date))
        view_date.today.return_value = self.today

    def create_report(
        self,
        source,
        *,
        min_temp,
        max_temp,
        condition="clear",
        day_offset=0,
        forecast_date=None,
        city=None,
    ):
        target = self.today + timedelta(days=day_offset)
        return WeatherReport.objects.create(
            city=self.city if city is None else city,
            source=source,
            target_date=target,
            forecast_date=min(self.today, target) if forecast_date is None else forecast_date,
            min_temp=min_temp,
            max_temp=max_temp,
            condition=condition,
        )

    def get_weather(self):
        response = self.client.get(self.url, {"city": self.city.name})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_requires_city(self):
        for params in ({}, {"city": ""}):
            with self.subTest(params=params):
                response = self.client.get(self.url, params)

                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {"error": "Не вказано місто"})

    def test_returns_not_found_for_unknown_city(self):
        response = self.client.get(self.url, {"city": "Невідоме місто"})

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"error": "Місто не знайдено"})

    def test_returns_seven_consecutive_days_across_month_boundary(self):
        weather = self.get_weather()
        expected_dates = ["29.01", "30.01", "31.01", "01.02", "02.02", "03.02", "04.02"]

        self.assertEqual(findall(r'\bdata-date="([^"]+)"', weather["days_html"]), expected_dates)
        self.assertCountEqual(weather["days_statistics"], expected_dates)

    def test_renders_one_row_per_source_with_placeholders_for_missing_days(self):
        self.create_report("Sinoptik", min_temp=-4, max_temp=8)
        self.create_report("Meteofor", min_temp=2, max_temp=14, day_offset=6)

        html = self.get_weather()["days_html"]

        self.assertInHTML('<h3 id="city-header">Прогнози для міста Київ</h3>', html)
        self.assertEqual(html.count('class="source-report"'), 2)
        self.assertInHTML('<div class="source-name source-left">Sinoptik</div>', html, count=1)
        self.assertInHTML('<div class="source-name source-left">Meteofor</div>', html, count=1)
        self.assertInHTML('<span class="temp-min">-4°</span>', html, count=1)
        self.assertInHTML('<span class="temp-max">14°</span>', html, count=1)
        self.assertInHTML('<div class="day-report-undefined">Немає даних</div>', html, count=12)

    def test_excludes_other_cities_and_dates_outside_forecast_week(self):
        lviv = City.objects.create(name="Львів")
        self.create_report("Sinoptik", min_temp=-3, max_temp=8)
        self.create_report("Meteofor", min_temp=1, max_temp=12, day_offset=6)
        self.create_report("Foreca", min_temp=-39, max_temp=40, day_offset=-1)
        self.create_report("Foreca", min_temp=-49, max_temp=50, day_offset=7)
        self.create_report("Pogoda & Radar", min_temp=-59, max_temp=60, city=lviv)

        weather = self.get_weather()

        self.assertNotIn("Foreca", weather["days_html"])
        self.assertNotIn("Pogoda", weather["days_html"])
        self.assertEqual(weather["general_statistics"]["lowest_temp"], [-3, "Sinoptik"])
        self.assertEqual(weather["general_statistics"]["highest_temp"], [12, "Meteofor"])

    def test_calculates_general_and_daily_statistics(self):
        self.create_report("Sinoptik", min_temp=-4, max_temp=8, condition="clear")
        self.create_report("Foreca", min_temp=-2, max_temp=12, condition="clear")
        self.create_report("Meteofor", min_temp=2, max_temp=10, condition="rain")
        self.create_report("Pogoda & Radar", min_temp=-8, max_temp=14, day_offset=1)

        weather = self.get_weather()

        self.assertEqual(weather["general_statistics"], {
            "lowest_temp": [-8, "Pogoda & Radar"],
            "highest_temp": [14, "Pogoda & Radar"],
            "most_frequent_condition": "Ясно",
            "least_frequent_condition": "Дощ",
        })
        self.assertEqual(weather["days_statistics"]["29.01"], {
            "avg_min": -1,
            "avg_max": 10,
            "lowest_temp": [-4, "Sinoptik"],
            "highest_temp": [12, "Foreca"],
            "most_frequent_condition": "Ясно",
            "least_frequent_condition": "Дощ",
        })

    def test_includes_all_weather_conditions_tied_in_frequency(self):
        self.create_report("Sinoptik", min_temp=-4, max_temp=8, condition="clear")
        self.create_report("Foreca", min_temp=-2, max_temp=10, condition="rain")

        weather = self.get_weather()

        for stats in (weather["general_statistics"], weather["days_statistics"]["29.01"]):
            for field in ("most_frequent_condition", "least_frequent_condition"):
                with self.subTest(field=field, stats=stats):
                    self.assertCountEqual(stats[field].split(" / "), ["Ясно", "Дощ"])

    def test_returns_empty_statistics_for_days_without_forecasts(self):
        weather = self.get_weather()

        self.assertNotIn('class="source-report"', weather["days_html"])
        self.assertEqual(weather["general_statistics"], {
            "lowest_temp": None,
            "highest_temp": None,
            "most_frequent_condition": "Немає даних",
            "least_frequent_condition": "Немає даних",
        })
        for day, stats in weather["days_statistics"].items():
            with self.subTest(day=day):
                self.assertIsNone(stats["lowest_temp"])
                self.assertIsNone(stats["highest_temp"])
                self.assertIsNone(stats.get("avg_min"))
                self.assertIsNone(stats.get("avg_max"))
                self.assertEqual(stats["most_frequent_condition"], "Немає даних")
                self.assertEqual(stats["least_frequent_condition"], "Немає даних")

    @expectedFailure
    def test_keeps_zero_as_a_valid_daily_average(self):
        self.create_report("Sinoptik", min_temp=-2, max_temp=8)
        self.create_report("Meteofor", min_temp=2, max_temp=12)

        stats = self.get_weather()["days_statistics"]["29.01"]

        self.assertEqual((stats.get("avg_min"), stats.get("avg_max")), (0, 10))

    @expectedFailure
    def test_missing_temperatures_do_not_replace_known_extremes(self):
        self.create_report("Sinoptik", min_temp=-4, max_temp=8)
        self.create_report("Meteofor", min_temp=None, max_temp=6)
        self.create_report("Foreca", min_temp=-2, max_temp=None)

        weather = self.get_weather()

        for stats in (weather["general_statistics"], weather["days_statistics"]["29.01"]):
            self.assertEqual(
                (stats["lowest_temp"], stats["highest_temp"]),
                ([-4, "Sinoptik"], [8, "Sinoptik"]),
            )

    @expectedFailure
    def test_excludes_missing_conditions_from_frequency_statistics(self):
        self.create_report("Sinoptik", min_temp=-4, max_temp=8, condition="clear")
        self.create_report("Meteofor", min_temp=-2, max_temp=10, condition=None)

        weather = self.get_weather()

        for stats in (weather["general_statistics"], weather["days_statistics"]["29.01"]):
            self.assertEqual(stats["most_frequent_condition"], "Ясно")
            self.assertEqual(stats["least_frequent_condition"], "Ясно")

    @expectedFailure
    def test_uses_latest_forecast_for_cards_and_statistics(self):
        # Proposed rule: compare the latest forecast from each source for each target day.
        self.create_report("Sinoptik", min_temp=-4, max_temp=10, condition="clear")
        self.create_report(
            "Sinoptik",
            min_temp=-28,
            max_temp=38,
            condition="rain",
            forecast_date=self.today - timedelta(days=1),
        )
        self.create_report("Meteofor", min_temp=-2, max_temp=8, condition="clear")

        weather = self.get_weather()
        stats = weather["days_statistics"]["29.01"]

        self.assertEqual((stats["avg_min"], stats["avg_max"]), (-3, 9))
        self.assertEqual(stats["lowest_temp"], [-4, "Sinoptik"])
        self.assertEqual(stats["highest_temp"], [10, "Sinoptik"])
        self.assertEqual(weather["general_statistics"]["highest_temp"], [10, "Sinoptik"])
        self.assertEqual(weather["general_statistics"]["least_frequent_condition"], "Ясно")
        self.assertInHTML('<span class="temp-max">10°</span>', weather["days_html"], count=1)
        self.assertNotIn("38°", weather["days_html"])


class HomePageTests(TestCase):
    now = datetime(2026, 1, 29, 15, 0, tzinfo=UTC)

    def setUp(self):
        self.url = reverse("home")
        self.enterContext(timezone.override("UTC"))
        template_clock = self.enterContext(patch("django.template.defaulttags.datetime", wraps=datetime))
        template_clock.now.return_value = self.now

    def create_report_at(self, city, source, parsed_at):
        report = WeatherReport.objects.create(city=city, source=source)
        WeatherReport.objects.filter(pk=report.pk).update(parsed_at=parsed_at)

    def test_renders_empty_home_page_with_search_and_chart(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "main/index.html")
        self.assertIsNone(response.context["last_update_time"])
        self.assertContains(response, "Невідомо")
        for element in ("city-input", "city-search", "forecast-wrapper", "chart-error-mode", "chart"):
            with self.subTest(element=element):
                self.assertContains(response, f'id="{element}"', count=1)

    def test_shows_most_recent_update_across_cities(self):
        newest = self.now - timedelta(hours=2)
        kyiv = City.objects.create(name="Київ")
        lviv = City.objects.create(name="Львів")
        self.create_report_at(lviv, "Meteofor", newest)
        self.create_report_at(kyiv, "Sinoptik", newest - timedelta(days=1))

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["last_update_time"], newest)
        self.assertContains(response, "Сьогодні, 13:00")

    def test_shows_date_and_time_when_last_update_was_on_another_day(self):
        last_update = datetime(2026, 1, 28, 9, 15, tzinfo=UTC)
        city = City.objects.create(name="Київ")
        self.create_report_at(city, "Sinoptik", last_update)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "28.01.2026, 09:15")
