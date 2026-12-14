"""Channel/application -> lowest opening plan maps (plan-gated UI)."""

from types import SimpleNamespace

from app.modules.billing.services.entitlements import EntitlementService


def plan(code, channels, price=0):
    return SimpleNamespace(
        code=code, name=code.title(), price=price, features={"channels": channels}
    )


def test_lowest_plan_per_channel():
    plans = [
        plan(
            "pro", ["whatsapp", "instagram", "messenger", "facebook", "telegram", "webchat"], 1500
        ),
        plan("starter", ["whatsapp", "webchat"]),
        plan("basic", ["whatsapp", "telegram", "webchat"], 590),
        plan("enterprise", "*"),
    ]
    required = EntitlementService.channel_required_plans(plans)
    assert required["whatsapp"]["code"] == "starter"
    assert required["telegram"]["code"] == "basic"
    assert required["facebook"]["code"] == "pro"
    assert required["messenger"]["code"] == "pro"
    assert required["instagram"]["code"] == "pro"


def test_lowest_plan_per_application_names_business_for_brand_marketing():
    plans = [
        plan("enterprise", "*", 5000),
        plan("pro", [], 1500),
        plan("business", [], 2500),
        plan("starter", []),
        plan("basic", [], 590),
    ]
    required = EntitlementService.application_required_plans(plans)
    assert required["growth.marketing"] == {"code": "business", "name": "Business"}
    assert required["retail.core"]["code"] == "starter"
    assert required["ai.customer_support"]["code"] == "pro"

    without_business = [p for p in plans if p.code != "business"]
    required = EntitlementService.application_required_plans(without_business)
    assert required["growth.marketing"]["code"] == "enterprise"
