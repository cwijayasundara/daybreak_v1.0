import pytest

from daybreak.enterprise_data import AccessDenied, BadQuery


def test_rows_are_filtered_to_the_viewers_regions(data):
    bob = data.query("bob", "sales_orders", group_by=["region"], metrics=[{"op": "count"}])
    assert [r[0] for r in bob["rows"]] == ["EMEA"]
    alice = data.query("alice", "sales_orders", group_by=["region"], metrics=[{"op": "count"}])
    assert sorted(r[0] for r in alice["rows"]) == ["AMER", "APAC", "EMEA"]


def test_dataset_outside_the_viewers_groups_is_denied(data):
    with pytest.raises(AccessDenied):
        data.query("carol", "sales_orders")
    assert [d["name"] for d in data.list_datasets("carol")] == ["support_tickets"]


def test_filter_cannot_widen_the_row_filter(data):
    r = data.query("bob", "sales_orders", filters={"region": ["AMER", "APAC"]})
    assert r["rows"] == []


def test_unknown_columns_and_ops_are_rejected(data):
    with pytest.raises(BadQuery):
        data.query("alice", "sales_orders", filters={"1=1; DROP TABLE x": 1})
    with pytest.raises(BadQuery):
        data.query("alice", "sales_orders", metrics=[{"op": "median", "column": "amount"}])
    with pytest.raises(BadQuery):
        data.query("alice", "sales_orders", group_by=["region"], order_by=[{"column": "amount; --"}])


def test_metrics_and_ordering(data):
    r = data.query("alice", "sales_orders", filters={"status": "closed"}, group_by=["product"],
                   metrics=[{"op": "sum", "column": "amount"}], order_by=[{"column": "sum_amount", "desc": True}])
    assert r["columns"] == ["product", "sum_amount"]
    totals = [row[1] for row in r["rows"]]
    assert totals == sorted(totals, reverse=True)


def test_restricted_viewer_has_strictly_less_access():
    from daybreak.enterprise_data import EnterpriseData
    assert EnterpriseData.restricted_viewer("alice")["regions"] == ["AMER"]
    assert EnterpriseData.restricted_viewer("carol")["regions"] == ["AMER"]
    assert EnterpriseData.restricted_viewer("bob")["regions"] == []
    assert EnterpriseData.restricted_viewer("bob")["groups"] == ["sales", "everyone"]


def test_viewer_with_no_regions_gets_empty_results(data):
    from daybreak.enterprise_data import EnterpriseData
    r = data.query(EnterpriseData.restricted_viewer("bob"), "sales_orders", group_by=["region"], metrics=[{"op": "count"}])
    assert r["rows"] == [] and r["viewer"] == "restricted-viewer"


def test_unknown_user_is_denied(data):
    with pytest.raises(AccessDenied):
        data.query("mallory", "sales_orders")
