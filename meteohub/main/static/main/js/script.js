const sideBarButton = document.querySelector("#toggle-sidebar-btn");
const cityInput = document.querySelector("#city-input");
const citySearchButton = document.querySelector("#city-search");
const historyBlock = document.querySelector(".search-history");
const cityHeader = document.querySelector("#city-header");
const summaryBlock = document.querySelector("#summary");
const searchBlock = document.querySelector("#search-block");
const searchLabel = document.querySelector("label");
const statsWrapper = document.querySelector("#stats-wrapper");
const forecastWrapper = document.querySelector("#forecast-wrapper");
const chartMode = document.querySelector("#chart-error-mode");
const chartStatus = document.querySelector("#chart-status");
const chartHorizon = document.querySelector("#chart-horizon");
const chartInsight = document.querySelector("#chart-insight");
const chartInsightContext = document.querySelector("#chart-insight-context");
const chartInsightText = document.querySelector("#chart-insight-text");
const biasSection = document.querySelector("#forecast-bias");
const biasMode = document.querySelector("#forecast-bias-mode");
const biasChartElement = document.querySelector("#forecast-bias-chart");
const biasStatus = document.querySelector("#forecast-bias-status");
const forecastHistoryDate = document.querySelector("#forecast-history-date");
const forecastHistoryMode = document.querySelector("#forecast-history-mode");
const forecastHistoryElement = document.querySelector("#forecast-history-chart");
const forecastHistoryStatus = document.querySelector("#forecast-history-status");
const forecastHistorySourceColors = new Map([
    ["Sinoptik", "#0072B2"],
    ["Meteofor", "#C45100"],
    ["Foreca", "#00835F"],
    ["Pogoda & Radar", "#8646A8"]
]);
const forecastHistoryFallbackColors = ["#B23A71", "#726320", "#5E608F", "#6C4E31"];
const forecastHistoryDateFormat = new Intl.DateTimeFormat("uk-UA", {
    dateStyle: "medium",
    timeZone: "UTC"
});
const errorFormat = new Intl.NumberFormat("uk-UA", { maximumFractionDigits: 1 });
const biasFormat = new Intl.NumberFormat("uk-UA", {
    maximumFractionDigits: 1,
    signDisplay: "exceptZero"
});

const rawDaysDATA = document.querySelector("#days-stats").textContent;
let daysData = JSON.parse(rawDaysDATA);
let generalData = null;

const maxHistoryLenth = 5;

let history = getSearchHistory();
let currentOpenDate = null;

let chartData = [];
let chartCityName = "";
let chartRequest;
let biasChart;
let biasRender = Promise.resolve();
let forecastHistoryDays = new Map();
let forecastHistoryRequest;
let forecastHistoryChart;
let forecastHistoryRender = Promise.resolve();

renderHistory();

const chart = new window.ApexCharts(document.querySelector("#chart"), {
    chart: {
        type: "line",
        height: 340,
        toolbar: { show: false },
        events: {
            dataPointSelection(_event, _chart, { dataPointIndex }) {
                if (dataPointIndex < 0) return;
                chartHorizon.value = String(dataPointIndex + 1);
                renderChartInsight();
            }
        }
    },
    series: [],
    xaxis: {
        type: "category",
        title: { text: "Горизонт прогнозу, днів" }
    },
    yaxis: {
        min: 0,
        title: { text: "Середня абсолютна похибка, °C" }
    },
    markers: { size: 4 },
    noData: { text: chartStatus.textContent },
    tooltip: {
        shared: false,
        intersect: true,
        y: {
            formatter(value, { seriesIndex, dataPointIndex, w }) {
                const point = w.config.series[seriesIndex].data[dataPointIndex];
                if (!Number.isFinite(value) || !point?.count) return "Немає даних";
                return `${errorFormat.format(value)} °C · Кількість дат: ${point.count}`;
            }
        }
    }
});
let chartRender = chart.render();

chartMode.addEventListener("change", () => renderErrorChart());
chartHorizon.addEventListener("change", renderChartInsight);
biasMode.addEventListener("change", renderBiasChart);
forecastHistoryDate.addEventListener("change", renderForecastHistory);
forecastHistoryMode.addEventListener("change", renderForecastHistory);

function renderErrorChart(message = chartStatus.textContent) {
    chartStatus.textContent = message;
    chartMode.disabled = chartData.length === 0;
    renderChartInsight();
    const metric = chartMode.value;
    const series = chartData.map(source => ({
        name: source.name,
        data: source[metric].map((y, index) => ({
            x: String(index + 1),
            y,
            count: source.counts[index]
        }))
    }));

    chartRender = chartRender
        .then(async () => {
            await chart.updateOptions({ series, noData: { text: message } }, false, false);
            chartStatus.classList.remove("forecast-error-chart__status--render-error");
        })
        .catch(error => {
            console.error("Помилка побудови графіка", error);
            chartStatus.textContent = "Не вдалося побудувати графік.";
            chartStatus.classList.add("forecast-error-chart__status--render-error");
        });
}

function renderChartInsight() {
    chartInsight.hidden = chartData.length === 0;
    if (chartInsight.hidden) return;

    const index = Number(chartHorizon.value) - 1;
    const metric = chartMode.value;
    const modeLabel = chartMode.selectedOptions[0].textContent;
    const horizonLabel = chartHorizon.selectedOptions[0].textContent;
    chartInsightContext.textContent = `${chartCityName} · ${modeLabel} · ${horizonLabel}`;

    const available = chartData.filter(source => source.counts[index] > 0);
    if (!available.length) {
        chartInsightText.textContent = "На цьому горизонті ще немає даних.";
        return;
    }
    if (available.length === 1) {
        chartInsightText.textContent = `На цьому горизонті дані є лише від ${available[0].name}. Для порівняння потрібне ще одне джерело.`;
        return;
    }

    const ranking = available.flatMap(source => {
        const comparison = source.comparison?.[index];
        return comparison ? [{ name: source.name, error: comparison[metric], count: comparison.count }] : [];
    }).sort((first, second) => first.error - second.error || first.name.localeCompare(second.name, "uk"));

    if (ranking.length < 2) {
        chartInsightText.textContent = "Для цього горизонту бракує спільних дат, за якими можна порівняти всі джерела з даними.";
        return;
    }

    const best = ranking[0];
    const leaders = ranking.filter(source => source.error === best.error);
    const otherSources = ranking.slice(leaders.length);
    const names = leaders.map(source => source.name).join(", ");
    const emphasis = document.createElement("strong");
    emphasis.textContent = `${names} — ${errorFormat.format(best.error)} °C`;

    const intro = leaders.length === 1
        ? "Найменша середня похибка була у "
        : "Однакову найменшу середню похибку мали ";
    const others = otherSources.map(source => `${source.name} — ${errorFormat.format(source.error)} °C`);
    const comparisonText = others.length ? ` Решта джерел у цьому порівнянні — ${others.join(", ")}.` : "";
    chartInsightText.replaceChildren(
        intro,
        emphasis,
        `.${comparisonText} Кількість спільних дат порівняння — ${best.count}.`
    );
}

function renderBiasChart() {
    biasSection.hidden = chartData.length === 0;
    if (biasSection.hidden) return;

    biasRender = biasRender.then(async () => {
        if (biasSection.hidden) return;

        const metric = biasMode.value;
        const series = chartData.map(source => ({
            name: source.name,
            data: source.bias[metric].map((y, index) => ({
                x: String(index + 1),
                y,
                count: source.counts[index]
            }))
        }));
        const values = chartData
            .flatMap(source => [...source.bias.max, ...source.bias.min])
            .filter(Number.isFinite);
        const limit = Math.ceil(Math.max(1, ...values.map(Math.abs)));
        const options = { series, yaxis: { min: -limit, max: limit } };

        biasStatus.textContent = "";
        if (biasChart) {
            await biasChart.updateOptions(options, false, false);
            return;
        }

        const chart = new window.ApexCharts(biasChartElement, {
            ...options,
            chart: {
                type: "bar",
                height: 320,
                toolbar: { show: false }
            },
            plotOptions: { bar: { columnWidth: "64%" } },
            dataLabels: { enabled: false },
            xaxis: {
                type: "category",
                title: { text: "Горизонт прогнозу, днів" }
            },
            yaxis: {
                ...options.yaxis,
                title: { text: "Середнє відхилення, °C" },
                labels: { formatter: value => biasFormat.format(value) }
            },
            annotations: { yaxis: [{ y: 0, borderColor: "#637688", strokeDashArray: 0 }] },
            tooltip: {
                shared: true,
                intersect: false,
                hideEmptySeries: false,
                y: {
                    formatter(_value, { seriesIndex, dataPointIndex, w }) {
                        const point = w.config.series[seriesIndex].data[dataPointIndex];
                        if (!Number.isFinite(point?.y)) return "Немає даних";
                        return `${biasFormat.format(point.y)} °C · Кількість дат: ${point.count}`;
                    }
                }
            }
        });
        await chart.render();
        biasChart = chart;
    }).catch(error => {
        console.error("Помилка побудови графіка відхилення", error);
        biasStatus.textContent = "Не вдалося побудувати графік відхилення.";
    });
}

function renderForecastHistory() {
    const request = forecastHistoryRequest;
    forecastHistoryRender = forecastHistoryRender.then(async () => {
        if (request !== forecastHistoryRequest) return;
        const day = forecastHistoryDays.get(forecastHistoryDate.value);
        if (!day) return;

        const metric = forecastHistoryMode.value;
        const forecasts = day.series
            .filter(source => source[metric].some(Number.isFinite))
            .map(source => ({ name: source.name, data: source[metric] }));
        forecastHistoryElement.hidden = forecasts.length === 0;
        if (forecastHistoryElement.hidden) {
            forecastHistoryStatus.textContent = "На цю дату немає даних для вибраної температури.";
            return;
        }

        const series = [
            ...forecasts,
            { name: "Open-Meteo (еталон)", data: Array(6).fill(day.reference[metric]) }
        ];
        const sourceColors = forecasts.map(({ name }, index) =>
            forecastHistorySourceColors.get(name)
            ?? forecastHistoryFallbackColors[index % forecastHistoryFallbackColors.length]
        );
        const options = {
            series,
            colors: [...sourceColors, "#526475"],
            stroke: { curve: "straight", dashArray: [...forecasts.map(() => 0), 6] },
            markers: { size: [...forecasts.map(() => 4), 0], showNullDataPoints: false }
        };
        if (forecastHistoryChart) {
            await forecastHistoryChart.updateOptions(options, false, false);
        } else {
            const chart = new window.ApexCharts(forecastHistoryElement, {
                ...options,
                chart: { type: "line", height: 320, toolbar: { show: false } },
                xaxis: {
                    categories: ["6", "5", "4", "3", "2", "1"],
                    title: { text: "Днів до цільової дати" }
                },
                yaxis: {
                    title: { text: "Температура, °C" },
                    labels: { formatter: value => errorFormat.format(value) }
                },
                tooltip: {
                    shared: true,
                    intersect: false,
                    hideEmptySeries: false,
                    y: {
                        formatter(_value, { seriesIndex, dataPointIndex, w }) {
                            const temperature = w.config.series[seriesIndex].data[dataPointIndex];
                            return Number.isFinite(temperature)
                                ? `${errorFormat.format(temperature)} °C`
                                : "Немає даних";
                        }
                    }
                }
            });
            await chart.render();
            forecastHistoryChart = chart;
        }
        if (request === forecastHistoryRequest) forecastHistoryStatus.textContent = "";
    }).catch(error => {
        if (request !== forecastHistoryRequest) return;
        console.error("Помилка побудови історії прогнозів", error);
        forecastHistoryElement.hidden = true;
        forecastHistoryStatus.textContent = "Не вдалося побудувати графік історії прогнозів.";
    });
}

async function fetchForecastHistory(cityName) {
    forecastHistoryRequest?.abort();
    const request = new AbortController();
    forecastHistoryRequest = request;
    forecastHistoryDays = new Map();
    forecastHistoryDate.replaceChildren(new Option("Оберіть дату", ""));
    forecastHistoryDate.disabled = true;
    forecastHistoryMode.disabled = true;
    forecastHistoryElement.hidden = true;
    forecastHistoryStatus.textContent = "Завантаження історії прогнозів…";

    try {
        const params = new URLSearchParams({ city: cityName });
        const response = await fetch(`/api/forecast-history/?${params}`, { signal: request.signal });
        if (!response.ok) {
            throw new Error(`Помилка сервера: ${response.status}`);
        }

        const { days } = await response.json();
        if (request.signal.aborted) return;

        if (!days.length) {
            forecastHistoryDate.replaceChildren(new Option("Немає дат", ""));
            forecastHistoryStatus.textContent = "За останні 30 днів для цього міста немає прогнозів із даними Open-Meteo для порівняння.";
            return;
        }

        forecastHistoryDays = new Map(days.map(day => [day.date, day]));
        forecastHistoryDate.replaceChildren(...days.map(day =>
            new Option(forecastHistoryDateFormat.format(new Date(day.date)), day.date)
        ));
        forecastHistoryDate.value = days[0].date;
        forecastHistoryDate.disabled = false;
        forecastHistoryMode.disabled = false;
        renderForecastHistory();
    } catch (error) {
        if (request.signal.aborted) return;
        console.error("Помилка завантаження історії прогнозів", error);
        forecastHistoryDate.replaceChildren(new Option("Немає дат", ""));
        forecastHistoryStatus.textContent = "Не вдалося завантажити історію прогнозів.";
    }
}

function getSearchHistory() {
    const history = localStorage.getItem("weather_search_history");
    return history ? JSON.parse(history) : [];
}

function addToHistory(cityName) {

    let history = getSearchHistory();
    history = history.filter(city => city.toLowerCase() !== cityName.toLowerCase());

    history.unshift(cityName);

    if (history.length > maxHistoryLenth) {
        history.pop();
    }

    localStorage.setItem("weather_search_history", JSON.stringify(history));
    renderHistory();
}

async function fetchWeatherData(cityName) {
    try{
        const response = await fetch(`/api/weather/?city=${encodeURIComponent(cityName)}`);

        if (!response.ok) {
                throw new Error(`Помилка сервера: ${response.status}`);
            }

        const responseData = await response.json();

        daysData = responseData.days_statistics;
        generalData = responseData.general_statistics;
            
        forecastWrapper.innerHTML = responseData.days_html;

        if (summaryBlock.classList.contains("initial-state")) {
            summaryBlock.classList.remove("initial-state");
            searchBlock.classList.add("weather-found");

            statsWrapper.style.display = "contents";
            forecastWrapper.style.display = "contents"; 

            searchLabel.textContent = "Пошук міста";
        }

        if (currentOpenDate !== null) {
            renderDaysStats(currentOpenDate);
        }
        else{
            renderGeneralStats();
        }

        const daysBlock = document.querySelector(".days-of-week");
        daysBlock.addEventListener("click", (event) => {
            const clickedEl = event.target.closest("div");
            if (!clickedEl || !clickedEl.classList.contains("day-name")) return;

            renderDaysStats(clickedEl.dataset.date);
        });
    }
    catch (error) {
        console.log(`Помилка: ${error}`);
    }
}

function renderHistory() {
    const history = getSearchHistory();

    historyBlock.innerHTML = "";

    history.forEach(city => {
        li = document.createElement("li");

        li.className = "history-element";
        li.textContent = city;

        historyBlock.appendChild(li);
    });
}

async function fetchChartData(cityName) {
    fetchForecastHistory(cityName);
    chartRequest?.abort();
    const request = new AbortController();
    chartRequest = request;
    chartData = [];
    renderErrorChart("Завантаження статистики…");
    renderBiasChart();

    try {
        const params = new URLSearchParams({ city: cityName });
        const response = await fetch(`/api/chart-data/?${params}`, { signal: request.signal });

        if (!response.ok) {
            throw new Error(`Помилка сервера: ${response.status}`);
        }

        const data = await response.json();
        if (request.signal.aborted) return;

        chartCityName = cityName;
        chartData = data;
        renderErrorChart(data.length ? "" : "Недостатньо даних для цього міста.");
        renderBiasChart();

    } catch (error) {
        if (request.signal.aborted) return;
        
        console.error("Помилка завантаження статистики", error);
        renderErrorChart("Не вдалося завантажити статистику.");
    }
}

function renderDaysStats(date) {
    const chosenDayDATA = daysData[date];

    if (!chosenDayDATA) {
        renderGeneralStats();
        return;
    }

    statsWrapper.innerHTML = `
                    <div id="table-statistics">
                        <div id="stats-head">
                            <h3>Статистика за ${date}</h3>
                            <button>X</button>
                        </div>
                        <div id="stats-body-day">

                            <h4>Температура</h4>
                            <div class="stats-type">
                                
                                <div class="stat-card">
                                    <span class="stat-name">Максимальна</span>
                                    <span class="stat-content">${chosenDayDATA.highest_temp[0]}</span>
                                    <span class="stat-source">${chosenDayDATA.highest_temp[1]}</span>
                                </div>

                                <div class="stat-card">
                                    <span class="stat-name">Мінімальна</span>
                                    <span class="stat-content">${chosenDayDATA.lowest_temp[0]}</span>
                                    <span class="stat-source">${chosenDayDATA.lowest_temp[1]}</span>
                                </div>

                                <div class="stat-card">
                                    <span class="stat-name">Середня максимальна</span>
                                    <span class="stat-content">${chosenDayDATA.avg_max}</span>
                                </div>

                                <div class="stat-card">
                                    <span class="stat-name">Середня мінімальна</span>
                                    <span class="stat-content">${chosenDayDATA.avg_min}</span>
                                </div>
                            </div>

                            <h4>Погода</h4>
                            <div class="stats-type">

                                <div class="stat-card">
                                    <span class="stat-name">Найчастіша</span>
                                    <span class="stat-content">${chosenDayDATA.most_frequent_condition}</span>
                                </div>

                                <div class="stat-card">
                                    <span class="stat-name">Найрідкісніша</span>
                                    <span class="stat-content">${chosenDayDATA.least_frequent_condition}</span>
                                </div>
                            </div>

                        </div>
                    </div>`;

    const exitBtn = statsWrapper.querySelector("button");

    exitBtn.addEventListener("click", () => {
        renderGeneralStats();
    });
}

function renderGeneralStats() {
    currentOpenDate = null;
    statsWrapper.innerHTML = `
                    <div id="table-statistics">
                        <div id="stats-head">
                            <h3>Загальна статистика</h3>
                        </div>
                        <div id="stats-body-general">

                            <div class="stat-card">
                                <span class="stat-name">Максимальна температура</span>
                                <span class="stat-content">${generalData.highest_temp[0]}</span>
                                <span class="stat-source">${generalData.highest_temp[1]}</span>
                            </div>

                            <div class="stat-card">
                                <span class="stat-name">Мінімальна температура</span>
                                <span class="stat-content">${generalData.lowest_temp[0]}</span>
                                <span class="stat-source">${generalData.lowest_temp[1]}</span>
                            </div>

                            <div class="stat-card">
                                <span class="stat-name">Найчастіша погода</span>
                                <span class="stat-content">${generalData.most_frequent_condition}</span>
                            </div>

                            <div class="stat-card">
                                <span class="stat-name">Найрідкісніша погода</span>
                                <span class="stat-content">${generalData.least_frequent_condition}</span>
                            </div>
                        </div>
                    </div>`;
}

sideBarButton.addEventListener("click", () => {
    document.getElementById("sidebar").classList.toggle("collapsed");
});

citySearchButton.addEventListener("click", () => {
    const cityName = cityInput.value.trim();
    if (!cityName) return;

    addToHistory(cityName);
    fetchWeatherData(cityName);
    fetchChartData(cityName);
});

cityInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
        const cityName = cityInput.value.trim();
        if (!cityName) return;

        addToHistory(cityName);
        fetchWeatherData(cityName);
        fetchChartData(cityName);
    }
});

historyBlock.addEventListener("click", (event) => {
    const clickedItem = event.target;
    const ItemContent = clickedItem.textContent;

    fetchWeatherData(ItemContent);
    addToHistory(ItemContent);
    fetchChartData(ItemContent);
});