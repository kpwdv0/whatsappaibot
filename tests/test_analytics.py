from backend.repos.files import FilesBackend
from backend.repos import Donor, Order, MessageLog
from backend import analytics


def _seed(tmp_path):
    b = FilesBackend(tmp_path)
    b.donors.upsert(Donor(phone="62800", donor_code="DNR-1", name="Budi"))
    b.donors.upsert(Donor(phone="62900", donor_code="DNR-2", name="Siti"))
    b.donors.upsert(Donor(phone="62700", donor_code="DNR-3", name="Andi"))
    return b


def test_metrics_with_no_data(tmp_path):
    b = FilesBackend(tmp_path)
    m = analytics.compute_metrics(b)
    assert m["donors_contacted"] == 0
    assert m["response_rate"] == 0.0
    assert m["conversion_rate"] == 0.0
    assert m["median_time_to_first_response_sec"] is None


def test_response_and_conversion_rates(tmp_path):
    b = _seed(tmp_path)
    # contact all three; only two reply; only one converts
    for i, phone in enumerate(["62800", "62900", "62700"]):
        b.messages.append(MessageLog(
            timestamp=f"2026-04-26T00:00:0{i}+00:00",
            phone=phone, direction="out", text="hi",
        ))
    b.messages.append(MessageLog(
        timestamp="2026-04-26T00:01:00+00:00",
        phone="62800", direction="in", text="yes",
    ))
    b.messages.append(MessageLog(
        timestamp="2026-04-26T00:02:00+00:00",
        phone="62900", direction="in", text="hello",
    ))
    b.orders.append(Order(
        no=1, order_code="ORD-1", order_date="", donor_code="DNR-1",
        donor_name="Budi", cluster_name="", product_name="",
        weight_est_kg="", quantity="", status="",
    ))
    m = analytics.compute_metrics(b)
    assert m["donors_contacted"] == 3
    assert m["donors_responded"] == 2
    assert m["response_rate"] == round(2 / 3, 3)
    assert m["orders_completed"] == 1
    assert m["conversion_rate"] == round(1 / 3, 3)


def test_time_to_first_response_uses_first_inbound_after_outbound(tmp_path):
    b = _seed(tmp_path)
    b.messages.append(MessageLog(
        timestamp="2026-04-26T00:00:00+00:00",
        phone="62800", direction="out", text="hi",
    ))
    b.messages.append(MessageLog(
        timestamp="2026-04-26T00:00:30+00:00",
        phone="62800", direction="in", text="yes",
    ))
    m = analytics.compute_metrics(b)
    assert m["median_time_to_first_response_sec"] == 30.0


def test_funnel_per_phone(tmp_path):
    b = _seed(tmp_path)
    b.messages.append(MessageLog(
        timestamp="2026-04-26T00:00:00+00:00",
        phone="62800", direction="out", text="hi",
    ))
    b.messages.append(MessageLog(
        timestamp="2026-04-26T00:01:00+00:00",
        phone="62800", direction="in", text="yes",
    ))
    b.orders.append(Order(
        no=1, order_code="A", order_date="", donor_code="DNR-1",
        donor_name="Budi", cluster_name="", product_name="",
        weight_est_kg="", quantity="", status="",
    ))
    funnel = analytics.per_donor_funnel(b)
    row = next(r for r in funnel if r["phone"] == "62800")
    assert row["outbound"] == 1
    assert row["inbound"] == 1
    assert row["responded"] is True
    assert row["converted"] is True
