"""Assistant batch: colour scope, low-stock definition, supplier period, overhead."""

import inspect

from app.modules.ai.agents.sales_intelligence import tools


def test_white_query_scopes_to_white_variants_not_product_title():
    rows = [
        {"color": "أبيض", "size": "M", "available": 5},
        {"color": "أبيض", "size": "L", "available": 12},
        {"color": "بيج", "size": "M", "available": 18},
    ]
    assert tools._scoped_option_values("قمصان كتان بيضاء", rows, "color") == {"أبيض"}
    assert tools._scoped_option_values("قمصان كتان بيج", rows, "color") == {"بيج"}
    assert tools._scoped_option_values("قميص كتان", rows, "color") == set()
    assert tools._scoped_option_values("قميص كتان M", rows, "size") == {"M"}


def test_low_stock_uses_dashboard_sellable_definition():
    for sql in (tools._STOCK_SQL, tools._LOW_STOCK_SQL):
        assert "sellable" in sql
        assert "COALESCE(p.status, 'draft') <> 'archived'" in sql
    assert "st.sellable <= st.reorder_level" in tools._STOCK_SQL


def test_supplier_period_is_not_assumed_30_days():
    assert tools.PurchasingArgs(view="purchasing").days is None
    assert tools.PurchasingArgs(view="suppliers").days is None
    src = inspect.getsource(tools._si_suppliers_summary)
    assert "_lookup_window" in src
    assert "_resolve_window(session, tenant_id, 30)" not in src
    assert "days or 30" not in inspect.getsource(tools._purchasing_tool)


def test_data_status_is_one_round_trip_and_timezone_cached():
    src = inspect.getsource(tools._si_data_status)
    assert "UNION ALL" in src
    assert src.count("session.execute") == 1
    assert "_TZ_CACHE" in inspect.getsource(tools._shop_timezone)
