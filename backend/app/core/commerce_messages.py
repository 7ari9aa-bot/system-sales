"""الرسائل الإنجليزية التي يقرأها صاحب المحل أو الموظف ← جملة عربية فصيحة.

طبقة التجارة (pos، inventory، customers، expenses، settings، reports، products) كانت ترفع
برسائل إنجليزية: الكود يرفع بالنص الإنجليزي لأنه عقد ثابت للاختبارات واللوج، لكن الجسم الذي
يقرأه المستخدم عربي أولًا، فالسطر البشري يُترجم هنا عند حدود الـHTTP ويبقى النص الأصلي على
الاستثناء كما هو (``app/core/errors.py`` يقرأ هذه الطبقة عبر ``arabic_for``).

القاموس مفتاحه **النص الإنجليزي كما هو مكتوب في مصدر الرفع**، وحتى النصوص التي فيها متغيّر
تُكتب بشكلها الحرفي (``register {register.code} is not active``) فتُطابق أي قيمة. القيمة العربية
تستخدم ``{0}`` و``{1}`` بنفس ترتيب المتغيّرات.

الحارس ``tests/test_commerce_messages_arabic.py`` يمشي على مواقع الرفع في هذه الوحدات ويفشل لو
ظهرت رسالة إنجليزية بلا ترجمة وليست في ``INTERNAL`` بسبب مكتوب، فالطبقتان لا تفترقان.
"""

from __future__ import annotations

import re

#: النصوص التي لا يراها مستخدم: تشخيص تكامل أو خطأ برمجة داخلي. كل سطر هنا لازم يكون له سبب
#: مكتوب، والحارس يطالب بالسبب.
INTERNAL: dict[str, str] = {
    "_PAGE_OVERRIDES names unregistered keys: {_missing_overrides}": "خطأ برمجة: جدول داخلي",
    "unknown consumption order {order!r}; expected ": "خطأ برمجة: قيمة داخلية",
    "unknown preset {name!r}": "خطأ برمجة: اسم إعداد داخلي",
    "unknown preset {preset_name!r}": "خطأ برمجة: اسم إعداد داخلي",
    "unknown scope {scope!r}": "خطأ برمجة: نطاق داخلي",
    "unknown capability: ": "خطأ برمجة: قدرة داخلية",
    "unknown setting {key!r}": "خطأ برمجة: مفتاح داخلي غير مسجّل",
    "{self.key}: unknown type {self.type}": "خطأ برمجة: نوع إعداد داخلي",
    "{self.key}: expected list, got {type(value).__name__}": "خطأ برمجة: نوع قيمة داخلي",
    "{self.key}: expected number, got bool": "خطأ برمجة: نوع قيمة داخلي",
    "{self.key}: expected number, got {type(value).__name__}": "خطأ برمجة: نوع قيمة داخلي",
    "{self.key}: expected string, got {type(value).__name__}": "خطأ برمجة: نوع قيمة داخلي",
    "expected IP/CIDR string, got {type(value).__name__}": "خطأ برمجة: نوع قيمة داخلي",
    "preset extends cycle at {current!r}": "خطأ برمجة: سلسلة إعدادات داخلية",
    "preset extends cycle detected: {chain}": "خطأ برمجة: سلسلة إعدادات داخلية",
    "unknown segment {segment!r}; expected one of {list(SEGMENTS)}": "خطأ برمجة: قطاع داخلي",
    "instagram_login: not JSON ({resp.status_code})": "تشخيص تكامل مع إنستجرام",
    "instagram_login: unexpected payload": "تشخيص تكامل مع إنستجرام",
    "instagram_login: {resp.status_code} {message or ": "تشخيص تكامل مع إنستجرام",
    "Meta OAuth covers {": "تشخيص تكامل مع ميتا",
    "invalid ": "جزء من رسالة أطول، لا يُقرأ وحده",
    "condition must be one of (": "جزء من رسالة أطول تُبنى بقائمة الشروط، لا يُقرأ وحده",
    "failure[:200])": "أثر استخراج من المصدر لا رسالة",
    "str(exc)) from exc": "أثر استخراج من المصدر لا رسالة",
    "str(exc)) from None": "أثر استخراج من المصدر لا رسالة",
    "no pack file for vertical {vertical!r} ({path})": "خطأ برمجة: ملف حزمة داخلي",
    "pack {path}: cannot be read as JSON: {exc}": "خطأ برمجة: ملف حزمة داخلي",
    "pack {source}: {where}: {problem}": "خطأ برمجة: ملف حزمة داخلي",
    "the terminal": "جزء من رسالة أطول، لا يُقرأ وحده",
}

#: الرسائل التي يقرأها المستخدم، بالنص الإنجليزي الحرفي من مصدر الرفع.
MESSAGES: dict[str, str] = {
    # ---------- رسائل مشتركة بين الوحدات (الحقل متغيّر) ----------
    "{field} must be an integer": "الحقل {0} يجب أن يكون عددًا صحيحًا",
    "{field} must be a whole number": "الحقل {0} يجب أن يكون عددًا صحيحًا",
    "{field} must be a valid number": "الحقل {0} يجب أن يكون رقمًا صالحًا",
    "{field} must be a finite number": "الحقل {0} يجب أن يكون عددًا منتهيًا",
    "{field} must be greater than zero": "الحقل {0} يجب أن يكون أكبر من صفر",
    "{field} must not be negative": "الحقل {0} لا يجوز أن يكون سالبًا",
    "{field} must be between 0 and {_MAX_COUNT}": "الحقل {0} يجب أن يكون بين ٠ و{1}",
    "line {idx}: variant_id is not valid": "السطر {0}: variant_id غير صالح",
    "profile code must be 1-31 characters": "رمز ملف الكاشير يجب أن يكون بين حرف واحد و٣١ حرفًا",
    "the rejection reason must be at most 255 characters": "سبب الرفض يجب ألا يزيد عن ٢٥٥ حرفًا",
    "{self.key}: value {num} below minimum {self.min_value}": "{0}: القيمة {1} أقل من الحد الأدنى {2}",
    "{self.key}: value {num} above maximum {self.max_value}": "{0}: القيمة {1} أعلى من الحد الأقصى {2}",
    "{self.key}: value {value!r} not in {self.allowed_values}": "{0}: القيمة {1} ليست من القيم المسموحة {2}",
    "preset {preset_name!r} not found": "الإعداد الجاهز {0} غير موجود",
    "invalid ISO timestamp: {body.snapshot_before!r}": "طابع زمني غير صالح بصيغة ISO: {0}",
    "{scope.value} {scope_id} not found for this tenant": "النطاق {0} بالمعرّف {1} غير موجود لهذا المحل",
    # ---------- الكاشير: الوردية والدرج ----------
    "register code must be 1-31 characters": "رمز الماكينة يجب أن يكون بين حرف واحد و٣١ حرفًا",
    "register {register_id} not found": "الماكينة {0} غير موجودة",
    "register {register.code} is not active": "الماكينة {0} غير مفعّلة",
    "register {register.code} already has an open session": "الماكينة {0} لديها وردية مفتوحة بالفعل",
    "pos session not found": "الوردية غير موجودة",
    "pos session {session_id} not found": "الوردية {0} غير موجودة",
    "pos session is already {pos_session.status}": "الوردية في حالة {0} بالفعل",
    "pos profile {profile_id} not found": "ملف الكاشير {0} غير موجود",
    "this POS profile is not active": "ملف الكاشير غير مفعّل",
    "this user does not operate this POS profile": "هذا المستخدم لا يشغّل ملف الكاشير هذا",
    "this user does not operate this profile": "هذا المستخدم لا يشغّل هذا الملف",
    "this user already operates this profile": "هذا المستخدم يشغّل هذا الملف بالفعل",
    "this drawer is held by another cashier": "هذا الدرج بيد أمين صندوق آخر",
    "cannot add cash movement to a closed session": "لا يمكن تسجيل حركة نقد على وردية مغلقة",
    "cannot hand over a closed session": "لا يمكن تسليم وردية مغلقة",
    "count the drawer: counted_cash is required to close": "عدّ الدرج مطلوب: قيمة counted_cash لازمة للإغلاق",
    "count the drawer: counted_cash is required to hand it over": "عدّ الدرج مطلوب: قيمة counted_cash لازمة للتسليم",
    "counted_cash cannot be negative": "النقد المعدود لا يجوز أن يكون سالبًا",
    "counted {name} cannot be negative": "المبلغ المعدود في {0} لا يجوز أن يكون سالبًا",
    "counted_methods must be an object of {method: amount}": "counted_methods يجب أن يكون كائنًا من {طريقة: مبلغ}",
    "opening_float is required to start the day": "العهدة الافتتاحية مطلوبة لبدء اليوم",
    "opening_float must not be negative": "العهدة الافتتاحية لا يجوز أن تكون سالبة",
    "could not start the day for this register": "تعذّر بدء اليوم لهذه الماكينة",
    "could not allocate a receipt number": "تعذّر تخصيص رقم إيصال",
    "status must be OPEN or CLOSED": "الحالة يجب أن تكون OPEN أو CLOSED",
    "direction must be ": "الاتجاه يجب أن يكون ",
    "reason must be one of {sorted(_MANUAL_REASONS)}": "السبب يجب أن يكون واحدًا من الأسباب المسجّلة",
    "reason must be one of {sorted(_VALID_MOVEMENT_REASONS)}": "السبب يجب أن يكون واحدًا من أسباب الحركة المسجّلة",
    "reason must be at most 255 characters": "السبب يجب ألا يزيد عن ٢٥٥ حرفًا",
    "cannot take {amount} out of the drawer: it holds {available}": (
        "لا يمكن سحب {0} من الدرج: به {1} فقط"
    ),
    "the drawer is off: variance_reason is required to close": (
        "الدرج مغلق: سبب الفرق variance_reason لازم للإغلاق"
    ),
    "variance_reason must be at most {VARIANCE_REASON_MAX} characters": (
        "سبب الفرق يجب ألا يزيد عن {0} حرفًا"
    ),
    "the drawer is closed: open a shift to pay cash out": "الدرج مغلق: افتح وردية لصرف نقد منه",
    "the void reason must be at most 255 characters": "سبب الإلغاء يجب ألا يزيد عن ٢٥٥ حرفًا",
    "a void needs a reason": "الإلغاء يحتاج سببًا",
    "this sale was already voided": "هذه البيعة ملغاة بالفعل",
    "this session is closed; a void rides the open drawer": "الوردية مغلقة: الإلغاء يُسجَّل على الدرج المفتوح",
    "this session is closed; returns ride the open drawer": "الوردية مغلقة: المرتجع يُسجَّل على الدرج المفتوح",
    "this session is closed; exchanges ride the open drawer": "الوردية مغلقة: الاستبدال يُسجَّل على الدرج المفتوح",
    "this session is closed; open a new one to scan": "الوردية مغلقة: افتح وردية جديدة للمسح",
    "this session is closed; open a new one to browse": "الوردية مغلقة: افتح وردية جديدة للاستعراض",
    "this session is closed; open a new one to quote": "الوردية مغلقة: افتح وردية جديدة لعرض السعر",
    "voiding a confirmed sale needs a manager override": "إلغاء بيعة مؤكدة يحتاج تجاوزًا من مدير",
    # ---------- الكاشير: البيع والدفع ----------
    "a sale must contain at least one item": "البيعة يجب أن تحتوي صنفًا واحدًا على الأقل",
    "a sale on account needs a named customer": "البيع الآجل يحتاج عميلًا محددًا بالاسم",
    "this till takes payments: send at least one payment line": "هذه الماكينة تقبض دفعات: أرسل سطر دفع واحدًا على الأقل",
    "this till requires a customer on every sale": "هذه الماكينة تطلب عميلًا في كل بيعة",
    "each variant may appear once in a sale: merge its quantity": "كل مقاس يظهر مرة واحدة في البيعة: اجمع كميته",
    "each item needs a valid variant_id": "كل صنف يحتاج variant_id صالحًا",
    "each held item needs a valid variant_id": "كل صنف معلّق يحتاج variant_id صالحًا",
    "each held item must be an object": "كل صنف معلّق يجب أن يكون كائنًا",
    "quantity must be a positive integer": "الكمية يجب أن تكون عددًا صحيحًا موجبًا",
    "quantity must be a whole number": "الكمية يجب أن تكون عددًا صحيحًا",
    "quantity must be greater than zero": "الكمية يجب أن تكون أكبر من صفر",
    "quantity must be non-negative": "الكمية لا يجوز أن تكون سالبة",
    "quantity to consume must be positive": "الكمية المستهلكة يجب أن تكون موجبة",
    "discount_pct must be a number between 0 and 100": "نسبة الخصم يجب أن تكون رقمًا بين ٠ و١٠٠",
    "discount_pct must be between 0 and 100": "نسبة الخصم يجب أن تكون بين ٠ و١٠٠",
    "max_discount_pct must be a number from 0 to 100": "سقف نسبة الخصم يجب أن يكون رقمًا من ٠ إلى ١٠٠",
    "max_discount_pct takes at most two decimal places": "سقف نسبة الخصم يقبل منزلتين عشريتين على الأكثر",
    "a refund cannot be negative": "الاسترداد لا يجوز أن يكون سالبًا",
    "refund must be a list of {method, amount} lines": "الاسترداد يجب أن يكون قائمة سطور {طريقة، مبلغ}",
    "payments must be a list": "الدفعات يجب أن تكون قائمة",
    "payments[{index}] must be an object": "سطر الدفع رقم {0} يجب أن يكون كائنًا",
    "payments[{index}].method is required": "طريقة الدفع في السطر {0} مطلوبة",
    "payment method {line.method!r} needs a reference number": "طريقة الدفع {0} تحتاج رقمًا مرجعيًا",
    "cash tendered cannot be less than the amount it covers": (
        "النقد المدفوع لا يجوز أن يقل عن المبلغ الذي يغطيه"
    ),
    "only cash can be tendered above its amount ({line.method})": (
        "النقد فقط هو ما يجوز دفعه بأكثر من مبلغه ({0})"
    ),
    "payments {paid} exceed the sale total {total}": "الدفعات {0} تتجاوز إجمالي البيعة {1}",
    "payments {paid} do not cover the sale total {total}": "الدفعات {0} لا تغطي إجمالي البيعة {1}",
    "at least one payment line is required": "يلزم سطر دفع واحد على الأقل",
    "cash movement direction must be in or out, got {direction!r}": (
        "اتجاه الحركة النقدية يجب أن يكون in أو out، والوارد {0}"
    ),
    "this sale is past the {int(window)}-day {what} window ({key})": (
        "انتهت نافذة {1} لهذه البيعة: {0} أيام ({2})"
    ),
    "refund[{index}] must be an object": "سطر الاسترداد رقم {0} يجب أن يكون كائنًا",
    "refund[{index}].method is required": "طريقة الاسترداد في السطر {0} مطلوبة",
    "a return must contain at least one line": "المرتجع يجب أن يحتوي سطرًا واحدًا على الأقل",
    "rejecting a refund needs a reason": "رفض الاسترداد يحتاج سببًا",
    "a card or wallet reversal needs the terminal": "عكس دفعة بطاقة أو محفظة يحتاج الطرفية",
    "refund {refund_id} is already {row.status}": "الاسترداد {0} في حالة {1} بالفعل",
    "no such refund": "لا يوجد استرداد بهذا المعرّف",
    "the refunded order no longer exists": "الطلب الذي تم استرداده لم يعد موجودًا",
    "the refunded payment no longer exists": "الدفعة التي تم استردادها لم تعد موجودة",
    "no POS sale receipt for order {order_id}": "لا يوجد إيصال بيع على الماكينة للطلب {0}",
    "pos receipt {receipt_id} not found": "إيصال الماكينة {0} غير موجود",
    "order {order_id} not found": "الطلب {0} غير موجود",
    "a quote must contain at least one item": "عرض السعر يجب أن يحتوي صنفًا واحدًا على الأقل",
    "a held cart must contain at least one item": "السلة المعلّقة يجب أن تحتوي صنفًا واحدًا على الأقل",
    "carts are held on the open session only": "تعليق السلال يكون على الوردية المفتوحة فقط",
    "held cart {held_cart_id} not found": "السلة المعلّقة {0} غير موجودة",
    "holding a cart is turned off for this till (pos.allow_hold_cart)": "تعليق السلة موقوف لهذه الماكينة (pos.allow_hold_cart)",
    "limit must be between 1 and 50": "الحد يجب أن يكون بين ١ و٥٠",
    "limit must be between 1 and 60": "الحد يجب أن يكون بين ١ و٦٠",
    "offset must not be negative": "الإزاحة لا يجوز أن تكون سالبة",
    "an exchange must return at least one line": "الاستبدال يجب أن يعيد سطرًا واحدًا على الأقل",
    "an exchange must replace with at least one line": "الاستبدال يجب أن يستبدل بسطر واحد على الأقل",
    # ---------- التقارير ----------
    "this report takes business_date (YYYY-MM-DD), not start and end": (
        "هذا التقرير يأخذ business_date (YYYY-MM-DD) لا start وend"
    ),
    "this report takes date_from and date_to, not since and until": (
        "هذا التقرير يأخذ date_from وdate_to لا since وuntil"
    ),
    "since and until must be YYYY-MM-DD": "تاريخا البداية والنهاية يجب أن يكونا بصيغة YYYY-MM-DD",
    "until must not be before since": "تاريخ النهاية لا يجوز أن يسبق تاريخ البداية",
    "the range is limited to 366 days": "المدى محدود بـ٣٦٦ يومًا",
    "business_date must be YYYY-MM-DD": "business_date يجب أن يكون بصيغة YYYY-MM-DD",
    "start and end must be ISO dates or datetimes": "البداية والنهاية يجب أن تكونا تاريخين بصيغة ISO",
    "the period must end after it starts": "الفترة يجب أن تنتهي بعد بدايتها",
    # ---------- الإعدادات ----------
    "Unknown setting key: {key!r}": "مفتاح الإعداد {0} غير معروف",
    "setting {key!r} not found in registry": "الإعداد {0} غير موجود في السجل",
    "missing permission: settings:read": "الصلاحية المطلوبة غير متاحة: settings:read",
    "applying a preset requires settings:write": "تطبيق إعداد جاهز يحتاج صلاحية settings:write",
    "restore requires settings:write": "الاستعادة تحتاج صلاحية settings:write",
    "rollback requires settings:write": "الرجوع لنسخة سابقة يحتاج صلاحية settings:write",
    "running config migrations requires settings:write": "تشغيل ترحيلات الإعدادات يحتاج صلاحية settings:write",
    "approving a change request requires settings:approve": "اعتماد طلب تغيير يحتاج صلاحية settings:approve",
    "rejecting a change request requires settings:approve": "رفض طلب تغيير يحتاج صلاحية settings:approve",
    "you cannot approve your own change request (§172)": "لا يمكنك اعتماد طلب تغيير قدّمته بنفسك (§172)",
    "you cannot reject your own change request (§172)": "لا يمكنك رفض طلب تغيير قدّمته بنفسك (§172)",
    "change request is {request.status}, not pending_approval": "طلب التغيير في حالة {0} لا في انتظار الاعتماد",
    "change request {request_id} not found": "طلب التغيير {0} غير موجود",
    "a change request needs at least one change or reset": "طلب التغيير يحتاج تغييرًا أو إعادة تعيين واحدة على الأقل",
    "tenant {self._tenant_id} has no workspace": "المتجر {0} ليس له مساحة عمل",
    "tenant scope takes no scope_id": "نطاق المحل لا يقبل scope_id",
    "scope {scope.value!r} requires a scope_id": "النطاق {0} يحتاج scope_id",
    "{key}: scope {scope_enum.value!r} not allowed": "{0}: النطاق {1} غير مسموح لهذا الإعداد",
    "{defn.key}: requires {needed} at scope {scope.value!r}": "{0}: يحتاج صلاحية {1} على النطاق {2}",
    "{defn.key}: a user setting can only be changed by its user": "{0}: إعداد المستخدم لا يغيّره إلا صاحبه",
    "{target.key}: rollback not supported for this setting": "{0}: الرجوع لنسخة سابقة غير مدعوم لهذا الإعداد",
    "invalid IP/CIDR {value!r}: {exc}": "قيمة IP/CIDR غير صالحة {0}: {1}",
    "unknown customer fields: {sorted(unknown)}": "حقول عميل غير معروفة: {0}",
    "invalid decision: {decision}": "قرار غير صالح: {0}",
    "invalid tracking mode: {mode!r}": "وضع تتبّع غير صالح: {0}",
    "invalid serial status: {status!r}": "حالة رقم تسلسلي غير صالحة: {0}",
    "unknown scope {scope!r}": "نطاق غير معروف: {0}",
    # ---------- المنتجات ----------
    "product {product_id} has no active variants": "المنتج {0} ليس له مقاسات مفعّلة",
    "bundle not found": "الحزمة غير موجودة",
    "bundle has no component lines": "الحزمة ليس لها مكوّنات",
    "bundle quantity must be positive": "كمية الحزمة يجب أن تكون موجبة",
    "cannot sell an inactive bundle": "لا يمكن بيع حزمة غير مفعّلة",
    "name is required": "الاسم مطلوب",
    "name must not be blank": "الاسم لا يجوز أن يكون فارغًا",
    "name must not be null": "الاسم لا يجوز أن يكون بلا قيمة",
    "name must be at most 80 characters": "الاسم يجب ألا يزيد عن ٨٠ حرفًا",
    "code is required": "الرمز مطلوب",
    "description is required": "الوصف مطلوب",
    "description must be at most 255 characters": "الوصف يجب ألا يزيد عن ٢٥٥ حرفًا",
    "tag name must not be empty": "اسم الوسم لا يجوز أن يكون فارغًا",
    "item_group_ids must be a list": "item_group_ids يجب أن تكون قائمة",
    "item_group_ids contains a category this tenant does not have": "item_group_ids يحتوي تصنيفًا لا يملكه هذا المحل",
    "each item_group_ids entry must be a UUID": "كل عنصر في item_group_ids يجب أن يكون معرّفًا صحيحًا",
    "search needs at least 3 characters": "البحث يحتاج ٣ أحرف على الأقل",
    "at most 5000 lines per request": "الحد الأقصى ٥٠٠٠ سطر في الطلب الواحد",
    "reorder level must be a whole number": "حد إعادة الطلب يجب أن يكون عددًا صحيحًا",
    "reorder level must be between 0 and {MAX_REORDER_LEVEL}": "حد إعادة الطلب يجب أن يكون بين ٠ و{0}",
    "max_stock cannot be less than min_stock": "الحد الأقصى للمخزون لا يجوز أن يقل عن الحد الأدنى",
    "moq, order_multiple and review_period must be > 0": "الحد الأدنى للطلب ومضاعفه ومدة المراجعة يجب أن تكون أكبر من صفر",
    # ---------- المخزون ----------
    "warehouse not found": "المخزن غير موجود",
    "location {location_id} not found": "الموقع {0} غير موجود",
    "parent location {parent_id} not found in this warehouse": "الموقع الأب {0} غير موجود في هذا المخزن",
    "source and destination location must differ": "موقع المصدر وموقع الوجهة يجب أن يختلفا",
    "source and destination warehouses must differ": "مخزن المصدر ومخزن الوجهة يجب أن يختلفا",
    "at least one of from_location_id or to_location_id is required": "يلزم تحديد from_location_id أو to_location_id على الأقل",
    "transfer must contain at least one line": "التحويل يجب أن يحتوي سطرًا واحدًا على الأقل",
    "transfer {transfer_id} not found": "التحويل {0} غير موجود",
    "transfer line {l_id} is not part of this transfer": "سطر التحويل {0} ليس من هذا التحويل",
    "variant {v_id} is not part of this transfer": "المقاس {0} ليس من هذا التحويل",
    "variant not found": "هذا الصنف غير موجود",
    "nothing to ship for this transfer": "لا يوجد ما يُشحن في هذا التحويل",
    "nothing to receive for this transfer": "لا يوجد ما يُستلم في هذا التحويل",
    "cannot ship transfer in ": "لا يمكن شحن تحويل في حالة ",
    "cannot receive transfer in ": "لا يمكن استلام تحويل في حالة ",
    "cannot approve a transfer in ": "لا يمكن اعتماد تحويل في حالة ",
    "each line requires variant_id or transfer_line_id": "كل سطر يحتاج variant_id أو transfer_line_id",
    "stocktake not found": "الجرد غير موجود",
    "the stocktake is already {stocktake.status}": "الجرد في حالة {0} بالفعل",
    "the stocktake is {stocktake.status}, it takes no more counts": "الجرد في حالة {0}، ولم يعد يقبل عدًّا",
    "cannot assign counter to a {stocktake.status} stocktake": "لا يمكن تعيين عادّ لجرد في حالة {0}",
    "this warehouse already has an open stocktake": "هذا المخزن لديه جرد مفتوح بالفعل",
    "every count needs a valid variant_id": "كل عدّ يحتاج variant_id صالحًا",
    "must provide counted line or counts list": "يلزم إرسال سطر معدود أو قائمة عدّ",
    "must provide at least one serial code": "يلزم إرسال رقم تسلسلي واحد على الأقل",
    "nothing was counted yet, there is nothing to approve": "لم يُعَدّ شيء بعد، فلا يوجد ما يُعتمد",
    "cannot complete an inspection with no recorded results": "لا يمكن إتمام فحص بلا نتائج مسجّلة",
    "stocktake scope entry has no variant id: {item!r}": "سطر نطاق الجرد بلا معرّف مقاس: {0}",
    "quality inspection not found": "فحص الجودة غير موجود",
    "inspection is already {inspection.status}": "الفحص في حالة {0} بالفعل",
    "a result for this variant has already been recorded": "سُجّلت نتيجة لهذا المقاس بالفعل",
    "duplicate serial codes in input": "أرقام تسلسلية مكرّرة في الطلب",
    "serial codes already registered: {existing}": "أرقام تسلسلية مسجّلة بالفعل: {0}",
    "serial {serial_code!r} not found for this variant": "الرقم التسلسلي {0} غير موجود لهذا المقاس",
    "lot_code cannot be empty": "رمز الدفعة لا يجوز أن يكون فارغًا",
    "lot_code {code_clean!r} already exists for this variant": "رمز الدفعة {0} موجود بالفعل لهذا المقاس",
    "batch {lot_code!r} already exists with a different expiry date": "الدفعة {0} موجودة بتاريخ انتهاء مختلف",
    "landed cost not found": "التكلفة الإضافية غير موجودة",
    "landed cost is already posted": "التكلفة الإضافية مرحّلة بالفعل",
    "landed cost total must be non-negative": "إجمالي التكلفة الإضافية لا يجوز أن يكون سالبًا",
    "must provide at least one item to allocate landed cost": "يلزم إرسال صنف واحد على الأقل لتوزيع التكلفة الإضافية",
    "must provide items to allocate landed cost": "يلزم إرسال أصناف لتوزيع التكلفة الإضافية",
    "cannot post landed cost with no allocated lines": "لا يمكن ترحيل تكلفة إضافية بلا سطور موزّعة",
    "cannot allocate a {doc.status} landed cost": "لا يمكن توزيع تكلفة إضافية في حالة {0}",
    "total value must be positive for value-based allocation": "الإجمالي يجب أن يكون موجبًا للتوزيع بالقيمة",
    "unsupported allocation method: {method!r}": "طريقة توزيع غير مدعومة: {0}",
    "total quantity must be positive": "إجمالي الكمية يجب أن يكون موجبًا",
    "unit_cost cannot be negative": "تكلفة الوحدة لا يجوز أن تكون سالبة",
    "stock quantities and lead time must not be negative": "كميات المخزون ومدة التوريد لا يجوز أن تكون سالبة",
    "status must be one of in, low, out": "الحالة يجب أن تكون واحدة من: in أو low أو out",
    "received_quantity must be positive": "الكمية المستلمة يجب أن تكون موجبة",
    "kind must be one of {sorted(_VALID_KINDS)}": "النوع يجب أن يكون واحدًا من الأنواع المسجّلة",
    "channel cannot be empty": "القناة لا يجوز أن تكون فارغة",
    "channel allocation {allocation_id} not found": "توزيع القناة {0} غير موجود",
    "finding {finding_id} not found": "الملاحظة {0} غير موجودة",
    "finding {finding_id} is already {finding.status}": "الملاحظة {0} في حالة {1} بالفعل",
    "history revision {history_id} not found": "نسخة السجل {0} غير موجودة",
    # ---------- العملاء ----------
    "customer {customer_id} not found": "العميل {0} غير موجود",
    "customer {customer_id} not found (archived)": "العميل {0} غير موجود (مؤرشف)",
    "customer to merge away not found": "العميل المطلوب دمجه غير موجود",
    "canonical customer not found": "العميل الأساسي غير موجود",
    "merge candidate not found": "العميل المرشح للدمج غير موجود",
    "candidate must be two different customers": "الدمج يحتاج عميلين مختلفين",
    "cannot merge a customer into itself": "لا يمكن دمج عميل في نفسه",
    "customer name must not be blank": "اسم العميل لا يجوز أن يكون فارغًا",
    "a valid email address is required": "يلزم بريد إلكتروني صالح",
    "invitation {invitation_id} not found": "الدعوة {0} غير موجودة",
    "no customer holds the phone number ": "لا يوجد عميل بهذا الرقم ",
    "customer with phone ": "يوجد عميل بهذا الرقم ",
    "customer phone ": "رقم هاتف العميل ",
    "email delivery is not configured on this deployment": "إرسال البريد غير مهيّأ على هذا التنصيب",
    "allowed_payment_methods must be a non-empty list": "allowed_payment_methods يجب أن تكون قائمة غير فارغة",
    "default_payment_method must be one of {sorted(PAYMENT_METHODS)}": "طريقة الدفع الافتراضية يجب أن تكون واحدة من الطرق المسجّلة",
    # ---------- المصروفات ----------
    "expense not found": "المصروف غير موجود",
    "expense category not found": "تصنيف المصروف غير موجود",
    "this expense category is inactive": "تصنيف المصروف غير مفعّل",
    "this expense is already voided": "هذا المصروف ملغى بالفعل",
    "a reason is required to void an expense": "إلغاء المصروف يحتاج سببًا",
    "this shift is closed; an expense cannot be paid out of it": "الوردية مغلقة: لا يمكن صرف مصروف منها",
    "suggestion not found": "الاقتراح غير موجود",
    "suggestion is already {suggestion.status}": "الاقتراح في حالة {0} بالفعل",
    # ---------- قنوات ميتا (تظهر لصاحب المحل في شاشة القنوات) ----------
    "Diagnostics exist for the Meta channels only.": "التشخيص متاح لقنوات ميتا فقط.",
    "Reconciliation exists for Messenger and Instagram only.": "المطابقة متاحة لماسنجر وإنستجرام فقط.",
    "The WhatsApp roadmap exists for the WhatsApp channel only.": "خطة واتساب متاحة لقناة واتساب فقط.",
    "The linking layer exists for the Meta channels only.": "طبقة الربط متاحة لقنوات ميتا فقط.",
    "Meta is temporarily unavailable. Try again.": "خدمة ميتا غير متاحة مؤقتًا. حاول مرة أخرى.",
    "Meta is temporarily unavailable ({step}).": "خدمة ميتا غير متاحة مؤقتًا ({0}).",
    "Meta no longer lists that Page for your account.": "ميتا لم تعد تُظهر هذه الصفحة لحسابك.",
    "Meta rejected the WhatsApp authorization code. Press connect again.": "رفضت ميتا رمز تصريح واتساب. اضغط «ربط» مرة أخرى.",
    "Meta rejected the authorization code.": "رفضت ميتا رمز التصريح.",
    "Meta returned an invalid WhatsApp number cursor.": "أعادت ميتا مؤشر أرقام واتساب غير صالح.",
    "Meta returned an invalid WhatsApp number list.": "أعادت ميتا قائمة أرقام واتساب غير صالحة.",
    "Meta returned an invalid page webhook response.": "أعادت ميتا رد ويب هوك غير صالح للصفحة.",
    "Meta returned an invalid token response.": "أعادت ميتا رد رمز وصول غير صالح.",
    "Meta returned too many WhatsApp number pages to verify.": "أعادت ميتا صفحات أرقام واتساب أكثر من الحد للتحقق.",
    "Only a disconnected channel can have its Meta subscription removed.": "لا يُزال اشتراك ميتا إلا من قناة غير متصلة.",
    "That Page was not one of the choices. Choose one from the list.": "هذه الصفحة ليست من الخيارات. اختر واحدة من القائمة.",
    "This channel has no Page id to reconcile against.": "هذه القناة بلا معرّف صفحة للمطابقة.",
    "This channel has no usable token to reconcile with.": "هذه القناة بلا رمز وصول صالح للمطابقة.",
    "This channel provider cannot be verified.": "لا يمكن التحقق من مزوّد هذه القناة.",
    "This channel was permanently disabled and cannot be reconnected.": "هذه القناة معطّلة نهائيًا ولا يمكن إعادة ربطها.",
    "This channel was permanently disabled.": "هذه القناة معطّلة نهائيًا.",
    "This choice expired. Press connect again.": "انتهت صلاحية هذا الخيار. اضغط «ربط» مرة أخرى.",
    "This choice was not started by you. Press connect again.": "هذا الخيار لم تبدأه أنت. اضغط «ربط» مرة أخرى.",
    "This workspace has no WhatsApp channel to reconcile.": "لا توجد قناة واتساب في هذا الحساب للمطابقة.",
    "Unexpected channel configuration fields for this provider.": "حقول تهيئة قناة غير متوقعة لهذا المزوّد.",
    "Unexpected credential fields for this provider.": "حقول اعتماد غير متوقعة لهذا المزوّد.",
    "Use POST /integrations/connect to verify channel credentials.": "استخدم POST /integrations/connect للتحقق من اعتماد القناة.",
    "Unknown WhatsApp sync type: {payload.sync_type}": "نوع مزامنة واتساب غير معروف: {0}",
    "channel integration not found": "تكامل القناة غير موجود",
    "WhatsApp connection is not available right now. Try again later or contact support.": "ربط واتساب غير متاح حاليًا. حاول مرة أخرى لاحقًا أو تواصل مع الدعم.",
    "Channel connection is not available right now. Try again later or contact support.": "ربط القناة غير متاح حاليًا. حاول مرة أخرى لاحقًا أو تواصل مع الدعم.",
    "Instagram connection is not available right now. Try again later or contact support.": "ربط إنستجرام غير متاح حاليًا. حاول مرة أخرى لاحقًا أو تواصل مع الدعم.",
    "only webchat has a rotatable public key": "المحادثة عبر الموقع فقط لها مفتاح عام قابل للتدوير",
    "unknown customer sort: {sort!r}": "ترتيب عملاء غير معروف: {0}",
    "invalid customer cursor": "مؤشر تصفح العملاء غير صالح",
    "unknown customer segment: {segment!r}": "شريحة عملاء غير معروفة: {0}",
    "expense_date cannot be in the future": "لا يجوز أن يكون تاريخ المصروف في المستقبل",
    "missing permission: purchasing:read": "الصلاحية المطلوبة غير متاحة: قراءة المشتريات",
    "default warehouse is being created; retry": "جارٍ إنشاء المخزن الافتراضي؛ حاول مرة أخرى",
    "a movement batch needs at least one movement": "دفعة الحركات تحتاج إلى حركة واحدة على الأقل",
    "a movement batch is at most 500 movements": "دفعة الحركات بحد أقصى ٥٠٠ حركة",
    "a warehouse needs a name of 1-255 characters": "المخزن يحتاج إلى اسم من ١ إلى ٢٥٥ حرفًا",
    "{what} must not be empty": "{0} لا يجوز أن يكون فارغًا",
    "no free code near {base!r}": "لا يوجد رمز متاح قرب {0}",
    "warehouse code {code!r} already exists": "رمز المخزن {0} موجود بالفعل",
    "the current PIN is required to change it": "الرقم السري الحالي مطلوب لتغييره",
    "the current PIN does not match": "الرقم السري الحالي غير صحيح",
    "manager PINs are unavailable right now": "الأرقام السرية للمدير غير متاحة الآن",
    "the manager PIN does not match": "الرقم السري للمدير غير صحيح",
    "{what} must be 4-8 digits": "{0} يجب أن يكون من ٤ إلى ٨ أرقام",
    "{what} must not repeat one digit": "{0} لا يجوز أن يكرر رقمًا واحدًا",
    "{what} must not be a simple sequence": "{0} لا يجوز أن يكون تسلسلًا بسيطًا",
    "limit must be between 1 and 500": "الحد يجب أن يكون بين ١ و٥٠٠",
    "count cash as counted_cash, not counted_methods.cash": "سجّل النقدية في حقل النقدية المعدودة",
    "this sale was cancelled (voided): it cannot be {what} again": "هذه البيعة ملغاة؛ لا يمكن تنفيذ {0} عليها مرة أخرى",
    "serial_codes must be a list of serial codes": "الأرقام التسلسلية يجب أن تكون قائمة",
    "each serial code must be 1-63 characters": "كل رقم تسلسلي يجب أن يكون من ١ إلى ٦٣ حرفًا",
    "serial code {code!r} is named twice": "الرقم التسلسلي {0} مذكور مرتين",
    "lot_id must be a lot id": "معرّف التشغيلة يجب أن يكون معرّف تشغيلة صالحًا",
    "a returned serial code was never sold on this order": "رقم تسلسلي مرتجع لم يُبع في هذا الطلب",
    "a returned serial code already came back": "رقم تسلسلي مرتجع سبق إرجاعه",
    "one returned variant cannot name two lots": "المتغير المرتجع الواحد لا يمكن أن يسمي تشغيلتين",
    "the returned lot is not a lot this sale sold from": "التشغيلة المرتجعة ليست من تشغيلات هذه البيعة",
    "{field} is too large": "الحقل {0} كبير جدًا",
    "business.tax_id must be exactly 9 digits": "الرقم الضريبي يجب أن يكون ٩ أرقام بالضبط",
    "{key}: the {vertical} vertical cannot use this capability": "{0}: هذا النشاط لا يمكنه استخدام هذه الخاصية",
    # ---------- السلال المسودة ورابط إتمام الشراء والاستلام من الفرع ----------
    # رسائل تصل عميلًا عامًا بلا حساب: فصحى، بلا معرّفات أو أرقام داخلية.
    "a draft cart needs at least one line": "السلة المسودة تحتاج صنفًا واحدًا على الأقل",
    "a draft cart holds at most 50 lines": "السلة المسودة تحتوي خمسين صنفًا على الأكثر",
    "each line quantity must be between 1 and 1000": "كمية كل صنف يجب أن تكون بين واحد وألف",
    "a line in this basket is not available for sale in this shop": "أحد أصناف هذه السلة غير متاح للبيع في هذا المتجر حاليًا",
    "a pickup draft needs a pickup point": "سلة الاستلام من الفرع تحتاج تحديد فرع الاستلام",
    "only a pickup draft names a pickup point": "فرع الاستلام يُحدَّد لسلال الاستلام من الفرع فقط",
    "this pickup point is not active in this shop": "فرع الاستلام هذا غير مفعّل في هذا المتجر",
    "draft cart not found": "السلة المسودة غير موجودة",
    "this draft already became an order; cancel the order instead": "تحولت هذه السلة إلى طلب بالفعل؛ ألغِ الطلب نفسه إن لزم",
    "this checkout link is not valid": "رابط إتمام الشراء هذا غير صالح",
    "this checkout link was cancelled and cannot be completed": "أُلغي رابط إتمام الشراء هذا، فلم يعد صالحًا لإتمام الطلب",
    "this checkout link has expired and cannot be completed": "انتهت صلاحية رابط إتمام الشراء هذا، فلم يعد صالحًا لإتمام الطلب",
    "this checkout link cannot be completed": "لا يمكن إتمام الطلب عبر هذا الرابط",
    "the customer name and phone are required to place the order": "يلزم إدخال الاسم ورقم الهاتف لإتمام الطلب",
    "choose a pickup point to collect from": "اختر فرع الاستلام",
    "a pickup order has no shipping address": "طلب الاستلام من الفرع لا يحتاج عنوان توصيل",
    "a delivery order names no pickup point": "طلب التوصيل لا يُحدَّد له فرع استلام",
    "a delivery order needs an address": "طلب التوصيل يحتاج عنوانًا",
    "this customer cannot place an order": "لا يمكن إتمام الطلب بهذه البيانات؛ تواصل مع المتجر",
    "customer is blocked and cannot place orders": "لا يمكن إتمام الطلب بهذه البيانات؛ تواصل مع المتجر",
    "this pickup point is not active; the customer cannot collect there": "فرع الاستلام هذا غير مفعّل حاليًا؛ اختر فرعًا آخر",
    "this warehouse is not active; the order cannot be prepared there": "لا يمكن تجهيز الطلب حاليًا؛ تواصل مع المتجر",
    "a pickup order needs a pickup point": "طلب الاستلام من الفرع يحتاج تحديد فرع الاستلام",
    "only a pickup order names a pickup point": "فرع الاستلام يُحدَّد لطلبات الاستلام من الفرع فقط",
    "fulfillment_type must be 'pickup' or 'delivery'": "طريقة الاستلام يجب أن تكون الاستلام من الفرع أو التوصيل",
    "this line is not on sale": "أحد أصناف هذه السلة غير متاح للبيع حاليًا",
    "invalid website-platform key": "مفتاح ربط الموقع غير صالح",
    "tenant id in mapping is not a uuid": "إعداد ربط الموقع غير مكتمل؛ تواصل مع الدعم",
    "not_entitled": "هذه الخدمة غير مفعّلة لهذا المتجر حاليًا",
    # ---------- نقص المخزون: بلا معرّفات أو أرصدة داخلية ----------
    "insufficient stock to reserve this order": "لا تتوفر الكمية المطلوبة من أحد الأصناف حاليًا",
    "insufficient stock for this movement": "لا تتوفر الكمية المطلوبة في المخزون",
    "insufficient stock to settle this sale": "لا تتوفر الكمية المطلوبة لإتمام هذه البيعة",
    "some of this stock is reserved for orders": "جزء من هذا المخزون محجوز لطلبات قائمة",
    "some of this stock is quarantined and not sellable": "جزء من هذا المخزون محجوز للفحص وغير متاح للبيع",
    "insufficient stock allocated to this channel": "لا تتوفر الكمية المطلوبة لهذه القناة حاليًا",
    "channel allocations would exceed sellable stock": "تخصيصات القنوات تتجاوز المخزون المتاح للبيع",
    "insufficient stock for a bundle component": "لا تتوفر الكمية المطلوبة من أحد مكوّنات الحزمة",
    "insufficient cost layers for this variant": "لا تتوفر طبقات تكلفة كافية لهذا الصنف",
}


_PLACEHOLDER = re.compile(r"\{[^{}]*\}")
_COMPILED: dict[str, re.Pattern[str]] = {}


def _pattern_for(template: str) -> re.Pattern[str]:
    """قالب المصدر ← تعبير نمطي: كل متغيّر يقبل أي قيمة، وباقي النص حرفي."""
    compiled = _COMPILED.get(template)
    if compiled is None:
        parts = _PLACEHOLDER.split(template)
        compiled = re.compile(
            "^" + "(.+?)".join(re.escape(part) for part in parts) + "$", re.DOTALL
        )
        _COMPILED[template] = compiled
    return compiled


def arabic_for_commerce(message: str) -> str | None:
    """السطر العربي لرسالة تجارية، أو ``None`` إن كانت غير مسجّلة (فتُركت كما هي)."""
    text = (message or "").strip()
    if not text:
        return None
    direct = MESSAGES.get(text)
    if direct is not None:
        return direct
    # القوالب فيها متغيّر، فالمفتاح الحرفي لا يطابق نصًا فيه قيمة حقيقية: تُطابق كلها بعد فشل
    # المطابقة الحرفية. المسار ده خطأ فقط، فلا يكلّف شيئًا في الردود الناجحة.
    for template, arabic in MESSAGES.items():
        if "{" not in template:
            continue
        match = _pattern_for(template).match(text)
        if match:
            try:
                return arabic.format(*match.groups())
            except (IndexError, KeyError):
                return arabic
    return None
