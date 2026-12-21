"""Offline tropical natal chart. Read one JSON object from stdin."""
import json
import math
import sys
from datetime import date, datetime, time, timezone
from getpass import getpass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import geonamescache
import swisseph as swe

SIGNS = "Овен Телец Близнецы Рак Лев Дева Весы Скорпион Стрелец Козерог Водолей Рыбы".split()
BODIES = "Солнце Луна Меркурий Венера Марс Юпитер Сатурн Уран Нептун Плутон".split()


class ChartError(ValueError):
    pass


def location(data):
    if "lat" in data or "lon" in data:
        lat, lon = float(data["lat"]), float(data["lon"])
        if not (-90 < lat < 90 and -180 <= lon <= 180):
            raise ChartError("Проверь координаты.")
        return lat, lon, ZoneInfo(data["zone"])
    cities = geonamescache.GeonamesCache(min_city_population=1000).get_cities()
    query = data["city"].strip().casefold()
    country = data["country"].strip().upper()
    matches = []
    for city in cities.values():
        if city["countrycode"] != country:
            continue
        if data.get("id") and str(city["geonameid"]) != str(data["id"]):
            continue
        if any(query == name.casefold() for name in [city["name"], *city["alternatenames"]]):
            matches.append(city)
    if not matches:
        raise ChartError("Город не найден. Уточни название или введи координаты и зону IANA.")
    if len(matches) > 1:
        choices = [{k: c[k] for k in ("name", "geonameid", "admin1code", "latitude", "longitude")}
                   for c in matches]
        raise ChartError("Уточни регион и передай id из списка " + json.dumps(choices, ensure_ascii=False))
    city = matches[0]
    return city["latitude"], city["longitude"], ZoneInfo(city["timezone"])


def utc_time(local, zone, fold):
    options = {}
    for index in (0, 1):
        utc = local.replace(tzinfo=zone, fold=index).astimezone(timezone.utc)
        if utc.astimezone(zone).replace(tzinfo=None) == local:
            options[index] = utc
    if not options:
        raise ChartError("Такого местного времени не было при переводе часов. Уточни время.")
    if len(set(options.values())) > 1 and fold not in (0, 1):
        raise ChartError("Час повторялся. Уточни первое (fold=0) или второе (fold=1) вхождение.")
    return options[fold if fold in (0, 1) else 0]


def positions(moment):
    hour = moment.hour + moment.minute / 60 + moment.second / 3600
    jd = swe.julday(moment.year, moment.month, moment.day, hour)
    return jd, [swe.calc_ut(jd, i, swe.FLG_MOSEPH)[0][0] for i in range(10)]


def label(angle):
    return f"{SIGNS[int(angle // 30)]} {math.floor(angle % 30 * 100) / 100:.2f}°"


def chart(data):
    lat, lon, zone = location(data)
    day = date.fromisoformat(data["date"])
    if not 1800 <= day.year <= 2100:
        raise ChartError("Поддерживаются годы 1800–2100.")
    if data["time"] is None:
        samples = []
        for hour in range(24):
            local = datetime.combine(day, time(hour, 30))
            try:
                instants = {utc_time(local, zone, fold) for fold in (0, 1)}
            except ChartError:
                continue  # The local clock skipped this hour.
            samples.extend(positions(instant)[1] for instant in instants)
        if not samples:
            raise ChartError("Проверь местную дату.")
        stable = {name: SIGNS[int(values[0] // 30)]
                  for name, values in zip(BODIES, zip(*samples))
                  if len({int(v // 30) for v in values}) == 1
                  and min(min(v % 30, 30 - v % 30) for v in values) > 1}
        return {"режим": "время неизвестно, консервативная оценка знаков", "планеты": stable}
    local = datetime.strptime(data["date"] + " " + data["time"], "%Y-%m-%d %H:%M")
    jd, angles = positions(utc_time(local, zone, data.get("fold")))
    system = "Плацидус"
    try:
        cusps, axes = swe.houses_ex(jd, lat, lon, b"P")
    except swe.Error:
        system = "Равнодомная от ASC (Плацидус недоступен)"
        cusps, axes = swe.houses_ex(jd, lat, lon, b"E")
    cusps = cusps[-12:]
    planets = {}
    for name, angle in zip(BODIES, angles):
        house = min(range(12), key=lambda i: (angle - cusps[i]) % 360) + 1
        planets[name] = {"положение": label(angle), "дом": house}
    return {"система": system, "ASC": label(axes[0]), "MC": label(axes[1]),
            "куспиды": [label(c) for c in cusps], "планеты": planets}


if __name__ == "__main__":
    try:
        raw = getpass("JSON: ") if sys.stdin.isatty() else sys.stdin.readline()
        print(json.dumps(chart(json.loads(raw)), ensure_ascii=False))
    except ZoneInfoNotFoundError:
        sys.exit("Уточни часовой пояс IANA.")
    except (TypeError, KeyError, AttributeError, json.JSONDecodeError):
        sys.exit("Проверь поля JSON.")
    except ChartError as error:
        sys.exit(str(error))
    except (ValueError, swe.Error):
        sys.exit("Проверь дату, время и координаты.")
