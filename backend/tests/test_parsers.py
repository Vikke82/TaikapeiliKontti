from datetime import date, datetime, timedelta, timezone

from app import discovery
from app.config import parse_temp_table
from app.services import calendar, heating, prices, pricing, shelly, teletext


def test_route_table_gives_local_network():
    table = (
        "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n"
        "wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\n"
        "wlan0\t0001A8C0\t00000000\t0001\t0\t0\t600\t00FFFFFF\n"
        "docker0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\n"
    )
    assert str(discovery.parse_route_table(table)) == "192.168.1.0/24"


def test_arp_table_skips_incomplete_entries():
    text = (
        "IP address       HW type     Flags       HW address            Mask     Device\n"
        "192.168.1.23     0x1         0x2         AC:15:18:7B:E8:F0     *        wlan0\n"
        "192.168.1.40     0x1         0x0         00:00:00:00:00:00     *        wlan0\n"
    )
    assert discovery.parse_arp_table(text) == {"ac:15:18:7b:e8:f0": "192.168.1.23"}


def test_shelly_id_and_mac_from_hostname():
    assert shelly.device_id_from("SHELLYPRO3EM-AC15187BE8F0.local") == "ac15187be8f0"
    loc = shelly.make_locator("t", "SHELLYPRO3EM-AC15187BE8F0.local", "", "")
    assert loc.mac == "ac:15:18:7b:e8:f0"
    assert shelly.make_locator("t", "192.168.1.2", "", "").mac == ""


def test_shelly_power_three_phase_and_single_channel():
    pro3em = {"em:0": {"total_act_power": 1500.5, "a_act_power": 500, "b_act_power": 600,
                       "c_act_power": 400.5, "a_voltage": 230, "b_voltage": 231, "c_voltage": 229}}
    result = shelly.parse_power(pro3em)
    assert result["watts"] == 1500.5 and [p["name"] for p in result["phases"]] == ["A", "B", "C"]
    pm = {"switch:0": {"apower": 12.5, "voltage": 230}, "sys": {}}
    assert shelly.parse_power(pm)["watts"] == 12.5


def test_api_prices_are_normalized_to_quarters():
    rows = prices.parse_api_prices({"prices": [
        {"price": 1.5, "startDate": "2026-12-06T22:45:00.000Z", "endDate": "2026-12-06T22:59:59.999Z"}]})
    assert rows == [("2026-12-06T22:45:00+00:00", "2026-12-06T23:00:00+00:00", 1.5)]


def test_price_breakdown_day_and_night():
    day = pricing.breakdown(10.0, "2026-12-07T10:00:00Z")   # klo 12 Suomessa
    night = pricing.breakdown(10.0, "2026-12-07T22:00:00Z")  # klo 00
    assert day["tariff"] == "day" and night["tariff"] == "night"
    assert round(day["total"], 3) == round(10 + (2.45 + 2.325) * 1.255, 3)
    assert night["total"] < day["total"]


def test_cost_integration_caps_measurement_gaps():
    start = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
    price = [(start, start + timedelta(hours=2), 10.0)]
    samples = [(start, 1000.0), (start + timedelta(minutes=60), 1000.0)]
    # Ensimmäinen näyte kattaa vain 3 min (katko), toinen 3 min ennen loppua.
    cents = pricing.integrate_cost(samples, price, start, start + timedelta(minutes=63))
    assert round(cents, 3) == round(2 * 1.0 * 10 * 3 / 60, 3)


def test_heating_hours_interpolate():
    table = parse_temp_table("-20:7,0:3,10:1")
    assert heating.hours_for_temp(-30, table) == 7
    assert heating.hours_for_temp(-10, table) == 5
    assert heating.hours_for_temp(5, table) == 2
    assert heating.hours_for_temp(20, table) == 1


def test_plan_takes_cheapest_quarters_per_day_and_skips_partial_tomorrow():
    tz = pricing.LOCAL_TZ
    today = date(2026, 12, 7)
    rows = []
    for i in range(96):
        local = datetime(2026, 12, 7, tzinfo=tz) + timedelta(minutes=15 * i)
        rows.append({"start": local.astimezone(timezone.utc), "local": local, "total": float(100 - i)})
    tomorrow = datetime(2026, 12, 8, tzinfo=tz)
    rows.append({"start": tomorrow.astimezone(timezone.utc), "local": tomorrow, "total": 0.0})
    plan = heating.build_plan(rows, {today: 4}, today)
    assert len(plan) == 4
    assert {r["total"] for r in rows if r["start"] in plan} == {5.0, 6.0, 7.0, 8.0}


def test_teletext_page_lines_and_colors():
    payload = {"teletext": {"page": {"number": "102", "name": "Kotimaa", "time": "2026-12-06T12:57:09",
        "subpage": {"number": "1", "content": [
            {"type": "text", "line": [
                {"number": "1"}, {"number": "2", "Text": "   KOTIMAA      "},
                {"number": "3"}, {"number": "4"},
                {"number": "5", "Text": " 103 Otsikko yksi "}, {"number": "6"}]},
            {"type": "all", "line": [
                {"number": "2", "Text": "{GCyan}xx{Yellow}   KOTIMAA"},
                {"number": "5", "Text": "{White}103 Otsikko yksi"}]}]}}}}
    page = teletext.parse_page(payload)
    assert page["subpages"] == [[
        {"text": "   KOTIMAA", "color": "yellow"},
        {"text": "", "color": None},
        {"text": " 103 Otsikko yksi", "color": "white"},
    ]]


def test_calendar_expands_recurring_events():
    ics = (
        "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:test\n"
        "BEGIN:VEVENT\nUID:1\nSUMMARY:Treenit\nDTSTART;TZID=Europe/Helsinki:20261201T180000\n"
        "DTEND;TZID=Europe/Helsinki:20261201T193000\nRRULE:FREQ=WEEKLY\nEND:VEVENT\n"
        "BEGIN:VEVENT\nUID:2\nSUMMARY:Itsenäisyyspäivä\nDTSTART;VALUE=DATE:20261206\n"
        "DTEND;VALUE=DATE:20261207\nEND:VEVENT\nEND:VCALENDAR\n"
    )
    tz = pricing.LOCAL_TZ
    events = calendar.parse_events(ics, datetime(2026, 12, 6, tzinfo=tz), datetime(2026, 12, 16, tzinfo=tz))
    titles = sorted((e["start"][:10], e["title"], e["all_day"]) for e in events)
    assert titles == [("2026-12-06", "Itsenäisyyspäivä", True),
                      ("2026-12-08", "Treenit", False), ("2026-12-15", "Treenit", False)]
