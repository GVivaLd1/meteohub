from django.http import JsonResponse
from datetime import date, timedelta
from django.shortcuts import render
from django.template.loader import render_to_string
from .models import City, WeatherReport
from django.db.models import Count, Avg, F
from collections import defaultdict

def index(request):
    # Отримання часу останнього парсингу
    last_report = WeatherReport.objects.order_by("-parsed_at").first()

    last_update_time = last_report.parsed_at if last_report else None

    forecast = {
        "last_update_time": last_update_time,
    }
    return render(request, "main/index.html", forecast)

def get_weather_data(request):
    search_query = request.GET.get("city")

    if not search_query:
        return JsonResponse({'error': 'Не вказано місто'}, status=400)
        
    city = City.objects.filter(name__iexact=search_query).first()
    
    if not city:
        return JsonResponse({'error': 'Місто не знайдено'}, status=404)
    
    today = date.today()
    target_dates = [today + timedelta(days=i) for i in range(7)]
    
    reports = WeatherReport.objects.filter(city=city, target_date__in=target_dates)

    # Групування звітів за джерелами
    grouped_data = {}
    
    for report in reports:
        source = report.source
        
        if source not in grouped_data:
            grouped_data[source] = {d: None for d in target_dates}
            
        grouped_data[source][report.target_date] = report

    days_html_fragment = render_to_string(
        "main/days_cards.html",
        {"grouped_data": [grouped_data, target_dates, city.name]}
    )

    # Збирання загальної статистики
    general_statistics = {}

    lowest_temp_report = reports.order_by("min_temp").first()
    highest_temp_report = reports.order_by("-max_temp").first()

    if lowest_temp_report and highest_temp_report:
        general_statistics["lowest_temp"] = [lowest_temp_report.min_temp, lowest_temp_report.source]
        general_statistics["highest_temp"] = [highest_temp_report.max_temp, highest_temp_report.source]
    else:
        general_statistics["lowest_temp"] = None
        general_statistics["highest_temp"] = None

    general_condition_stats = list(reports.values("condition").annotate(total=Count("condition")).order_by("-total"))

    if general_condition_stats:
        # Отримання найрідкісніших погодних умов
        min_count = general_condition_stats[-1]["total"]

        least_frequent_conditions_codes = [
            item["condition"] for item in general_condition_stats if item["total"] == min_count
        ]
        LFC_readable_names = [
            WeatherReport(condition=code).get_condition_display() for code in least_frequent_conditions_codes
        ]
        
        final_LFC_string = " / ".join(LFC_readable_names)

        # Отримання найчастіших погодних умов
        max_count = general_condition_stats[0]["total"]

        most_frequent_conditions_codes = [
            item["condition"] for item in general_condition_stats if item["total"] == max_count
        ]
        MFC_readable_names = [
            WeatherReport(condition=code).get_condition_display() for code in most_frequent_conditions_codes
        ]
        
        final_MFC_string = " / ".join(MFC_readable_names)

        general_statistics["least_frequent_condition"] = final_LFC_string
        general_statistics["most_frequent_condition"] = final_MFC_string

    else:
        general_statistics["least_frequent_condition"] = "Немає даних"
        general_statistics["most_frequent_condition"] = "Немає даних"

    # Створення поденної погодної статистики
    days_statistics = {}

    for t_date in target_dates:
        date_key = t_date.strftime("%d.%m")

        if date_key not in days_statistics:
            days_statistics[date_key] = {}

        t_date_reports = WeatherReport.objects.filter(city=city, target_date=t_date)

        # Отримання середніх значень температур
        average_temps = t_date_reports.aggregate(
            raw_avg_min=Avg("min_temp"),
            raw_avg_max=Avg("max_temp")
        )

        if average_temps["raw_avg_min"] and average_temps["raw_avg_max"] is not None:

            avg_min = round(average_temps["raw_avg_min"]) 
            avg_max = round(average_temps["raw_avg_max"])

            days_statistics[date_key]["avg_min"] = avg_min
            days_statistics[date_key]["avg_max"] = avg_max
        
        # Отримання макс. та мін. температур
        lowest_temp_report = t_date_reports.order_by("min_temp").first()
        highest_temp_report = t_date_reports.order_by("-max_temp").first()
            
        if lowest_temp_report and highest_temp_report:
            days_statistics[date_key]["lowest_temp"] = [lowest_temp_report.min_temp, lowest_temp_report.source]
            days_statistics[date_key]["highest_temp"] = [highest_temp_report.max_temp, highest_temp_report.source]
        else:
            days_statistics[date_key]["lowest_temp"] = None
            days_statistics[date_key]["highest_temp"] = None

        condition_stats = list(t_date_reports.values("condition").annotate(total=Count("condition")).order_by("-total"))

        if condition_stats:
            # Отримання найрідкісніших погодних умов
            min_count = condition_stats[-1]["total"]

            least_frequent_conditions_codes = [
                item["condition"] for item in condition_stats if item["total"] == min_count
            ]
            LFC_readable_names = [
                WeatherReport(condition=code).get_condition_display() for code in least_frequent_conditions_codes
            ]
            
            final_LFC_string = " / ".join(LFC_readable_names)

            # Отримання найчастіших погодних умов
            max_count = condition_stats[0]["total"]
    
            most_frequent_conditions_codes = [
                item["condition"] for item in condition_stats if item["total"] == max_count
            ]
            MFC_readable_names = [
                WeatherReport(condition=code).get_condition_display() for code in most_frequent_conditions_codes
            ]
            
            final_MFC_string = " / ".join(MFC_readable_names)

            days_statistics[date_key]["least_frequent_condition"] = final_LFC_string
            days_statistics[date_key]["most_frequent_condition"] = final_MFC_string

        else:
            days_statistics[date_key]["least_frequent_condition"] = "Немає даних"
            days_statistics[date_key]["most_frequent_condition"] = "Немає даних"

    forecast = {
        "days_html": days_html_fragment,
        "general_statistics": general_statistics,   #lowest_temp, highest_temp, least_frequent_condition, most_frequent_condition
        "days_statistics": days_statistics          #avg_min avg_max lowest_temp, highest_temp, least_frequent_condition, most_frequent_condition
    }

    return JsonResponse(forecast)

def calculate_temperature_errors(errors):
    max_errors, min_errors = zip(*errors)
    count = len(max_errors)
    max_total = sum(map(abs, max_errors))
    min_total = sum(map(abs, min_errors))
    return {
        "data": round((max_total + min_total) / (2 * count), 1),
        "max": round(max_total / count, 1),
        "min": round(min_total / count, 1),
        "count": count,
    }


def get_chart_data(request):
    search_query = request.GET.get("city")
    if not search_query:
        return JsonResponse({"error": "Не вказано місто"}, status=400)

    city = City.objects.filter(name__iexact=search_query).first()
    if not city:
        return JsonResponse({"error": "Місто не знайдено"}, status=404)

    end_date = date.today()
    start_date = end_date - timedelta(days=30)

    complete_reports = WeatherReport.objects.filter(
        city=city,
        target_date__range=(start_date, end_date),
        min_temp__isnull=False,
        max_temp__isnull=False,
    )
    facts = {
        report.target_date: report
        for report in complete_reports.filter(
            source="Open-Meteo",
            forecast_date=F("target_date"),
        )
    }
    if not facts:
        return JsonResponse([], safe=False)

    forecasts = complete_reports.filter(forecast_date__isnull=False).exclude(
        source="Open-Meteo"
    )
    errors_by_horizon = defaultdict(lambda: defaultdict(dict))
    for forecast in forecasts:
        fact = facts.get(forecast.target_date)
        horizon = (forecast.target_date - forecast.forecast_date).days
        if fact is None or not 1 <= horizon <= 6:
            continue

        error_max = forecast.max_temp - fact.max_temp
        error_min = forecast.min_temp - fact.min_temp
        errors_by_horizon[horizon][forecast.source][forecast.target_date] = (
            error_max,
            error_min,
        )

    series_by_source = defaultdict(lambda: {
        "data": [None] * 6,
        "max": [None] * 6,
        "min": [None] * 6,
        "counts": [0] * 6,
        "comparison": [None] * 6,
        "bias": {"max": [None] * 6, "min": [None] * 6},
    })
    for horizon, sources in errors_by_horizon.items():
        index = horizon - 1
        common_dates = set.intersection(*(set(errors) for errors in sources.values()))
        for source, errors in sources.items():
            series = series_by_source[source]
            metrics = calculate_temperature_errors(errors.values())
            for metric in ("data", "max", "min"):
                series[metric][index] = metrics[metric]
            count = metrics["count"]
            series["counts"][index] = count
            max_errors, min_errors = zip(*errors.values())
            series["bias"]["max"][index] = round(sum(max_errors) / count, 1)
            series["bias"]["min"][index] = round(sum(min_errors) / count, 1)

            if len(sources) > 1 and common_dates:
                series["comparison"][index] = calculate_temperature_errors(
                    errors[target_date] for target_date in common_dates
                )

    chart_data = [
        {"name": source, **series}
        for source, series in series_by_source.items()
    ]
    return JsonResponse(chart_data, safe=False)

def get_forecast_history(request):
    search_query = request.GET.get("city")
    if not search_query:
        return JsonResponse({"error": "Не вказано місто"}, status=400)

    city = City.objects.filter(name__iexact=search_query).first()
    if not city:
        return JsonResponse({"error": "Місто не знайдено"}, status=404)

    today = date.today()
    reports = WeatherReport.objects.filter(
        city=city,
        target_date__range=(today - timedelta(days=30), today - timedelta(days=1)),
        forecast_date__isnull=False,
    )
    references = {
        report.target_date: report
        for report in reports.filter(source="Open-Meteo", forecast_date=F("target_date"))
    }

    history_by_date = defaultdict(lambda: defaultdict(lambda: {
        "max": [None] * 6,
        "min": [None] * 6,
    }))
    forecasts = reports.filter(target_date__in=references).exclude(source="Open-Meteo")
    for forecast in forecasts:
        horizon = (forecast.target_date - forecast.forecast_date).days
        if not 1 <= horizon <= 6:
            continue

        reference = references[forecast.target_date]
        for metric, temperature, reference_temperature in (
            ("max", forecast.max_temp, reference.max_temp),
            ("min", forecast.min_temp, reference.min_temp),
        ):
            if temperature is not None and reference_temperature is not None:
                source_history = history_by_date[forecast.target_date][forecast.source]
                source_history[metric][6 - horizon] = temperature

    days = []
    for target_date in sorted(history_by_date, reverse=True):
        reference = references[target_date]
        series = history_by_date[target_date]
        days.append({
            "date": target_date.isoformat(),
            "reference": {"max": reference.max_temp, "min": reference.min_temp},
            "series": [{"name": source, **series[source]} for source in sorted(series)],
        })

    return JsonResponse({"days": days})