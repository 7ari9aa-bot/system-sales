"""Channel -> lowest opening plan map (plan-gated channels UI)."""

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
