"""``ServiceAreaDirectory`` backed by ``data/service_areas.yaml``.

Free text ("vallecas", "CDMX", "Roma, Ciudad de México", "Barcelna") is matched against the
cities, aliases and zones, ignoring case and accents, with fuzzy matching for typos. A place we
recognise but don't serve comes back with ``served=False`` (the domain then disqualifies); a place
we don't recognise at all comes back as ``None`` (the applicant is asked for the nearest city).
A zone name shared by two cities ("Centro") is only accepted alongside its city.
"""

import re
from collections import defaultdict
from datetime import tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict, Field

from sazon.screening.adapters.outbound.text_matching import closest, fold
from sazon.screening.domain.values import Country, Location


class _Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CityConfig(_Config):
    timezone: str | None = None
    aliases: list[str] = Field(default_factory=list)
    zones: list[str] = Field(default_factory=list)


class CountryConfig(_Config):
    timezone: str
    cities: dict[str, CityConfig]
    not_served: list[str] = Field(default_factory=list)


class ServiceAreasConfig(_Config):
    default_timezone: str
    countries: dict[Country, CountryConfig]
    elsewhere_not_served: list[str] = Field(default_factory=list)


class YamlServiceAreaDirectory:
    def __init__(self, config: ServiceAreasConfig) -> None:
        self._default_tz = ZoneInfo(config.default_timezone)
        self._timezones: dict[tuple[Country, str], ZoneInfo] = {}
        self._country_timezones: dict[Country, ZoneInfo] = {}
        self._places: dict[str, set[Location]] = defaultdict(set)

        for country, country_config in config.countries.items():
            self._country_timezones[country] = ZoneInfo(country_config.timezone)
            for city, city_config in country_config.cities.items():
                tz = city_config.timezone or country_config.timezone
                self._timezones[country, city] = ZoneInfo(tz)
                whole_city = Location(city, served=True, country=country)
                for name in [city, *city_config.aliases]:
                    self._places[fold(name)].add(whole_city)
                for zone in city_config.zones:
                    self._places[fold(zone)].add(
                        Location(city, served=True, country=country, zone=zone)
                    )
            for place in country_config.not_served:
                self._places[fold(place)].add(Location(place, served=False, country=country))
        for place in config.elsewhere_not_served:
            self._places[fold(place)].add(Location(place, served=False))
        self._names = list(self._places)

    @classmethod
    def from_file(cls, path: Path) -> YamlServiceAreaDirectory:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls(ServiceAreasConfig.model_validate(raw))

    def resolve(self, place: str) -> Location | None:
        folded = fold(place)
        exact = self._places.get(folded, set())
        if len(exact) == 1:
            return next(iter(exact))
        # Names inside a longer phrase ("en Madrid", "Condesa, CDMX"), then typos ("Barcelna").
        candidates = exact | self._named_in(folded) or self._fuzzy(place)
        named_cities = {(loc.country, loc.city) for loc in candidates if loc.zone is None}
        if len(named_cities) == 1:  # "Centro, Valencia": the city settles a shared zone name
            candidates = {loc for loc in candidates if (loc.country, loc.city) in named_cities}
        cities = {(loc.country, loc.city) for loc in candidates}
        if len(cities) != 1:
            return None  # unknown, or two different places: ask again
        zoned = {loc for loc in candidates if loc.zone is not None}
        if len(zoned) == 1:
            return next(iter(zoned))
        return next((loc for loc in candidates if loc.zone is None), None)

    def timezone_of(self, location: Location | None, country: Country | None = None) -> tzinfo:
        if location is not None and location.country is not None:
            city = self._timezones.get((location.country, location.city))
            if city is not None:
                return city
        if country is not None:
            return self._country_timezones.get(country, self._default_tz)
        return self._default_tz

    def _named_in(self, folded: str) -> set[Location]:
        words = folded.split()
        return {
            location
            for size in range(1, len(words) + 1)
            for start in range(len(words) - size + 1)
            for location in self._places.get(" ".join(words[start : start + size]), ())
        }

    def _fuzzy(self, place: str) -> set[Location]:
        parts = [fold(part) for part in re.split(r"[,()/]", place)]
        matches = (closest(part, self._names) for part in [fold(place), *parts] if part)
        return {location for match in matches if match for location in self._places[match]}
