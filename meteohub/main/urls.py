from django.urls import path
from . import views

urlpatterns = [
    path('', views.index, name="home"),
    path('api/weather/', views.get_weather_data, name="api_weather"),
    path('api/chart-data/', views.get_chart_data, name="chart_data"),
    path('api/forecast-history/', views.get_forecast_history, name="forecast_history")
]