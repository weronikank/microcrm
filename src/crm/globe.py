"""Data for the dashboard lead globe.

Edit OFFICE to move the bright office marker, and CITY_COORDINATES to place more cities.
Routes run from the office to every lead with priority >= GLOBE_MIN_PRIORITY whose city is listed here;
leads in other cities still appear in the city list, marked "Location not verified".
"""

import typing as t

from django.urls import reverse

from leads.models import Lead

GLOBE_MIN_PRIORITY = 7

OFFICE: dict[str, t.Any] = {"city": "Dublin", "country": "Ireland", "lat": 53.3498, "lon": -6.2603}

# (city, country, latitude, longitude). Matching on city name is case-insensitive.
CITY_COORDINATES: list[tuple[str, str, float, float]] = [
    ("Dublin", "Ireland", 53.3498, -6.2603),
    ("Cork", "Ireland", 51.8985, -8.4756),
    ("Galway", "Ireland", 53.2707, -9.0568),
    ("Limerick", "Ireland", 52.6638, -8.6267),
    ("London", "United Kingdom", 51.5072, -0.1276),
    ("Paris", "France", 48.8566, 2.3522),
    ("Berlin", "Germany", 52.5200, 13.4050),
    ("Hamburg", "Germany", 53.5511, 9.9937),
    ("Munich", "Germany", 48.1351, 11.5820),
    ("Zurich", "Switzerland", 47.3769, 8.5417),
    ("Stockholm", "Sweden", 59.3293, 18.0686),
    ("Amsterdam", "Netherlands", 52.3676, 4.9041),
    ("Vienna", "Austria", 48.2082, 16.3738),
    ("Madrid", "Spain", 40.4168, -3.7038),
    ("Lisbon", "Portugal", 38.7223, -9.1393),
    ("Sofia", "Bulgaria", 42.6977, 23.3219),
    ("Belgrade", "Serbia", 44.7866, 20.4489),
    ("New York", "United States", 40.7128, -74.0060),
    ("San Francisco", "United States", 37.7749, -122.4194),
]


def _coords_by_city() -> dict[str, tuple[str, str, float, float]]:
    return {row[0].lower(): row for row in CITY_COORDINATES}


def get_globe_routes() -> list[dict[str, t.Any]]:
    """One route per top-priority lead that is still worth pursuing."""
    coords = _coords_by_city()
    leads = (
        Lead.objects.filter(priority__gte=GLOBE_MIN_PRIORITY, do_not_contact=False)
        .exclude(status=Lead.Status.LOST)
        .select_related("city")
        .order_by("-priority", "name")
    )
    routes: list[dict[str, t.Any]] = []
    for lead in leads:
        row = coords.get(lead.city.name.lower()) if lead.city else None
        routes.append(
            {
                "lead": lead.name,
                "priority": lead.priority,
                "url": reverse("admin:leads_lead_change", args=[lead.pk]),
                "city": row[0] if row else (lead.city.name if lead.city else None),
                "country": row[1] if row else (lead.city.country if lead.city else ""),
                "lat": row[2] if row else None,
                "lon": row[3] if row else None,
            }
        )
    return routes
