import pytest
from django.test import Client

from crm.dashboard import _get_globe_context
from leads.models import City, Lead

pytestmark = pytest.mark.django_db


def _lead(name: str, city: City | None, priority: int, **kw: object) -> Lead:
    return Lead.objects.create(name=name, city=city, priority=priority, **kw)


def test_globe_routes_group_by_city_and_skip_low_priority() -> None:
    dublin = City.objects.create(name="Dublin", country="Ireland", iso2="IE")
    paris = City.objects.create(name="paris", country="France", iso2="FR")
    nowhere = City.objects.create(name="Atlantis", country="Sea", iso2="XX")
    _lead("Office lead", dublin, 9)
    _lead("Paris lead", paris, 7)
    _lead("Lost lead", paris, 9, status=Lead.Status.LOST)
    _lead("DNC lead", paris, 9, do_not_contact=True)
    _lead("Unknown city", nowhere, 8)
    _lead("Low", paris, 6)

    ctx = _get_globe_context()
    routes = ctx["data"]["routes"]
    assert [r["lead"] for r in routes] == ["Office lead", "Unknown city", "Paris lead"]
    paris_route = next(r for r in routes if r["lead"] == "Paris lead")
    assert paris_route["lat"] == pytest.approx(48.8566)
    assert next(r for r in routes if r["lead"] == "Unknown city")["lat"] is None
    names = [c["city"] for c in ctx["cities"]]
    assert names[0] == "Dublin" and ctx["cities"][0]["is_office"]
    assert names[-1] == "Location not verified"


def test_dashboard_renders_globe(admin_client: Client) -> None:
    city = City.objects.create(name="Berlin", country="Germany", iso2="DE")
    _lead("Globe lead", city, 8)
    html = admin_client.get("/admin/").content.decode()
    assert "Top-priority leads around the world" in html
    assert "ShannovaGlobe" in html
    globe_html = html[html.index("data-globe") :]
    assert "Berlin, Germany" in globe_html and "Globe lead" in globe_html
    assert '"routes": [{"lead": "Globe lead"' in globe_html


def test_lead_list_date_bar_links_back_to_dashboard(admin_client: Client) -> None:
    import datetime as dt

    from django.urls import reverse

    _lead("November lead", None, 3)
    december = _lead("December lead", None, 3)
    Lead.objects.filter(pk=december.pk).update(created_at=dt.datetime(2025, 12, 1, tzinfo=dt.UTC))
    html = admin_client.get(reverse("admin:leads_lead_changelist")).content.decode()
    bar = html[html.index("toplinks") :][:1500]
    assert f'href="{reverse("admin:index")}"' in bar and "Dashboard" in bar and "All dates" not in bar


def test_funnel_links_filter_lead_list_by_status(admin_client: Client) -> None:
    import json

    from django.urls import reverse

    from crm.dashboard import _get_chart_data

    urls = json.loads(_get_chart_data()["status_urls"])
    assert len(urls) == len(Lead.Status)
    assert urls[0] == reverse("admin:leads_lead_changelist") + "?status__exact=new"
    assert admin_client.get(urls[-1]).status_code == 200


def test_header_breadcrumb_starts_at_dashboard(admin_client: Client) -> None:
    from django.urls import reverse

    html = admin_client.get(reverse("admin:leads_lead_changelist")).content.decode()
    head = html[html.index('id="header-inner"') :][:3000]
    assert f'href="{reverse("admin:index")}"' in head and "Dashboard" in head
