"""اسم الموسم مش رقم مقاس.

القياس الحي على c678df60: «مبيعات موسم SS26 كانت كام؟» رجع نص الفشل «كان فيه رقم مش
مدعوم من بياناتك» — والرقم اللي اتقال هو «26» جوّه اسم الموسم نفسه. الاسم اللي المحل
بيستخدمه (SS26، FW25، TSHIRT-M) مش قياس، ومينفعش بوابة الأرقام ترفضه.
"""

from __future__ import annotations

from app.modules.analytics.numbers import free_numerals, strip_labels


def test_a_season_label_is_not_scanned():
    assert strip_labels("مبيعات موسم SS26 كانت كام") == "مبيعات موسم   كانت كام"
    assert free_numerals("مبيعات موسم SS26 صفر") == []


def test_other_shop_labels_are_not_scanned_either():
    assert free_numerals("مفيش حركة على TSHIRT-M ولا FW25 ولا SKU-1234") == []


def test_a_real_measurement_is_still_caught():
    """الشغل المهم ما يتكسرش: رقم مش مقاس لازم يفضل مرفوض."""
    assert free_numerals("مبيعات موسم SS26 كانت 1,112.98 جنيه") == ["1,112.98"]


def test_an_arabic_sentence_with_a_bare_number_is_still_caught():
    assert free_numerals("عندك 42 قطعة في المخزون") == ["42"]
