"""The sole-owner refusal is read by an Arabic screen, so it must be Arabic.

Live check on fihrist.world returned the English sentence
"hand over or share ownership of these shops first: متجر اختبار" in the error
message of an otherwise Arabic response.
"""

from __future__ import annotations

import inspect

from app.modules.identity.services import account_closure


def test_sole_owner_refusal_is_arabic_and_names_the_shops() -> None:
    source = inspect.getsource(account_closure.AccountClosureService.open)
    assert "hand over or share ownership" not in source
    assert "لا يمكن إغلاق الحساب قبل نقل ملكية هذه المتاجر" in source
    assert "{names}" in source
