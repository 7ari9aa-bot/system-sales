"""Arabic text for the errors a user can actually read.

The domain layer raises with a canonical English message: it is what the logs
and the tests key on, and it is stable. The product is Arabic-first, so the HTTP
boundary swaps that message for Modern Standard Arabic when a translation is
known, and keeps the canonical text on the exception for logs.

Anything raised to a user in the identity layer must appear here; the test
``tests/test_auth_error_messages_arabic.py`` walks the raise sites and fails if a
new message is added without its Arabic line, so the two cannot drift.
"""

from __future__ import annotations

ARABIC_MESSAGES: dict[str, str] = {
    # Session and credential state
    "account disabled": "هذا الحساب موقوف. تواصل مع الدعم.",
    "account is inactive": "هذا الحساب غير نشط حاليًا.",
    "account not available": "هذا الحساب غير متاح.",
    "this caller is no longer active": "هذا الحساب لم يعد نشطًا.",
    "account email is not verified": (
        "لم يتم تأكيد بريدك الإلكتروني بعد. افتح رابط التأكيد الذي أرسلناه إليك."
    ),
    "missing bearer token": "يلزم تسجيل الدخول للمتابعة.",
    "missing or mismatched csrf token": (
        "انتهت صلاحية الجلسة لأسباب أمنية. أعد تحميل الصفحة وحاول مرة أخرى."
    ),
    "invalid token": "الرابط غير صالح. اطلب رابطًا جديدًا.",
    "wrong token type": "نوع الرابط غير صحيح. اطلب رابطًا جديدًا.",
    "invalid or expired refresh token": "انتهت صلاحية الجلسة. سجّل الدخول من جديد.",
    "invalid refresh token": "رمز تحديث الجلسة غير صالح. سجّل الدخول من جديد.",
    "refresh token expired": "انتهت صلاحية الجلسة. سجّل الدخول من جديد.",
    "refresh token revoked": "تم إنهاء هذه الجلسة. سجّل الدخول من جديد.",
    "session revoked by password reset": (
        "أُنهيت الجلسة بعد إعادة تعيين كلمة المرور. سجّل الدخول من جديد."
    ),
    "no refresh token supplied": "لا توجد جلسة نشطة. سجّل الدخول من جديد.",
    "password step-up failed — re-authenticate first": (
        "انتهت صلاحية التحقق. سجّل الدخول من جديد للمتابعة."
    ),
    "two-factor authentication is required — please enroll before signing in": (
        "التحقق بخطوتين مطلوب. فعّله أولًا ثم سجّل الدخول."
    ),
    # Sign-in refusals. These are the class defaults on the identity errors, so
    # they are raised without an explicit message and the raise-site scan cannot
    # see them: they belong here all the same, because a merchant reading the
    # response body must not meet English.
    "password is incorrect": "كلمة المرور غير صحيحة.",
    "no account with this email address": "لا يوجد حساب بهذا البريد الإلكتروني.",
    "too many failed sign-in attempts — try again later": (
        "محاولات دخول كثيرة خاطئة. حاول مرة أخرى بعد قليل."
    ),
    "password reset link is invalid or expired": "رابط إعادة تعيين كلمة المرور غير صالح أو منتهي.",
    "email verification code is invalid or expired": "كود تأكيد البريد غير صالح أو منتهي.",
    "email verification code is incorrect": "كود تأكيد البريد غير صحيح.",
    "too many wrong verification codes — try again later": (
        "أدخلت رمز التحقق خطأً مرات كثيرة. حاول مرة أخرى بعد قليل."
    ),
    "could not issue a verification code, try again": ("تعذّر إصدار رمز التحقق. حاول مرة أخرى."),
    "this person is already a member": "هذا الشخص عضو بالفعل.",
    "too many apps created today — please try again tomorrow": (
        "أنشأت تطبيقات كثيرة اليوم. حاول مرة أخرى غدًا."
    ),
    (
        "a store name is required to create an app: the store/brand name names "
        "the tenant and its workspace, and is never derived from the email address"
    ): "اسم المتجر مطلوب لإنشاء تطبيق؛ فهو اسم علامتك ومساحة عملك.",
    "password does not meet the strength policy": "كلمة المرور لا تستوفي سياسة القوة المطلوبة.",
    # Password rules
    "password is required": "كلمة المرور مطلوبة.",
    "password must be at least 8 characters long": "كلمة المرور يجب ألا تقل عن ٨ أحرف.",
    "password must contain both letters and numbers": ("كلمة المرور يجب أن تحتوي حروفًا وأرقامًا."),
    "current password is incorrect": "كلمة المرور الحالية غير صحيحة.",
    "the new password must be different from the current one": (
        "يجب أن تختلف كلمة المرور الجديدة عن الحالية."
    ),
    # Tenant and workspace context
    "invalid tenant header": "ترويسة المتجر غير صالحة.",
    "invalid workspace header": "ترويسة مساحة العمل غير صالحة.",
    "invalid location header": "ترويسة الفرع غير صالحة.",
    "no active tenant — switch or pick a tenant": "لا يوجد متجر نشط. اختر متجرًا للمتابعة.",
    "tenant not found": "لم نعثر على هذا المتجر.",
    "tenant slug already taken": "هذا المعرّف مستخدم بالفعل، اختر غيره.",
    "not a member of this tenant": "أنت لست عضوًا في هذا المتجر.",
    "already a member of this tenant": "أنت عضو في مساحة العمل هذه بالفعل.",
    "workspace not available for this tenant": "مساحة العمل غير متاحة لهذا المتجر.",
    "location not available for this tenant": "الفرع غير متاح لهذا المتجر.",
    "location is not in the requested workspace": "الفرع لا ينتمي إلى مساحة العمل المطلوبة.",
    "no access grant for this workspace": "لا تملك صلاحية الوصول إلى مساحة العمل هذه.",
    "no access grant for this location": "لا تملك صلاحية الوصول إلى هذا الفرع.",
    "this IP address is not allowed for this workspace": (
        "عنوان الشبكة هذا غير مسموح لهذه المساحة."
    ),
    # Members, roles and invitations
    "member invitations are disabled for this workspace": (
        "دعوة الأعضاء متوقفة في مساحة العمل هذه."
    ),
    "invitation not found": "لم نعثر على هذه الدعوة.",
    "invitation expired": "انتهت صلاحية الدعوة. اطلب دعوة جديدة.",
    "invitation already used or revoked": "تم استخدام هذه الدعوة أو إلغاؤها.",
    "invitation is not pending": "هذه الدعوة لم تعد معلّقة.",
    "invitation already pending for this email": "توجد دعوة معلّقة لهذا البريد بالفعل.",
    "that person is not a member of this workspace": "هذا الشخص ليس عضوًا في مساحة العمل.",
    "the workspace owner cannot be removed": "لا يمكن إزالة مالك مساحة العمل.",
    "you cannot remove yourself from the workspace": "لا يمكنك إزالة نفسك من مساحة العمل.",
    "unknown role in this request": "الدور المطلوب غير معروف.",
    "the actor's identity is required to sync the workspace grant for a non-owner role change": (
        "تعذّر مزامنة صلاحية مساحة العمل لأن هوية منفذ تغيير الدور غير معروفة."
    ),
    "only a platform admin can assign the owner role": ("تعيين دور المالك متاح لمسؤول المنصة فقط."),
    "owner invitations require a platform admin": "دعوة مالك تتطلب مسؤول منصة.",
    "ownership is transferred, not reassigned": "نقل الملكية يتم بنقلها لا بإسنادها.",
    "platform admin access required": "هذه العملية تتطلب صلاحية مسؤول منصة.",
    "this account's email is not verified — confirm the address "
    "(or complete a password reset) before accepting this invitation": (
        "بريد هذا الحساب غير مؤكد. أكّد العنوان أو أكمل إعادة تعيين كلمة المرور قبل قبول الدعوة."
    ),
    # Registration and sign-in branching
    "a store name is required to create an account: the store/brand "
    "name names the tenant and its workspace, and is never derived "
    "from the email address": (
        "اسم المتجر مطلوب لإنشاء الحساب. اسم المتجر أو العلامة التجارية هو ما "
        "يسمّي المتجر ومساحة العمل، ولا يُستمد من البريد الإلكتروني أبدًا."
    ),
    "email already registered": "هذا البريد مسجّل بالفعل.",
    "mfa enabled: sign in with password": (
        "هذا الحساب يستخدم التحقق بخطوتين. سجّل الدخول بكلمة المرور ثم أدخل الرمز."
    ),
    # Google sign-in
    "google email is not verified": ("بريد حساب جوجل غير مؤكد. أكّده من جوجل ثم حاول مرة أخرى."),
    # Neutral confirmations the auth routes return
    "Check your email to confirm your account before signing in.": (
        "تحقق من بريدك لتأكيد حسابك قبل تسجيل الدخول."
    ),
    "cannot tell which device is signed in — send the refresh cookie": (
        "تعذّر تحديد الجهاز الحالي. أعد تحميل الصفحة ثم حاول مرة أخرى."
    ),
    "If the account needs verification, a confirmation email will be sent shortly.": (
        "إذا كان الحساب يحتاج تأكيدًا فستصلك رسالة تأكيد قريبًا."
    ),
    "If the account exists, password reset instructions will be sent shortly.": (
        "إذا كان البريد مرتبطًا بحساب فستصلك خطوات إعادة التعيين قريبًا."
    ),
    # Throttling. These reach a person mid-flow, so they say what happened and
    # what to do, never how the limit is computed.
    "too many requests for this address": (
        "طلبت رسائل كثيرة لهذا البريد في وقت قصير. انتظر قليلًا ثم حاول مرة أخرى."
    ),
    "rate limit exceeded": "المحاولات كثيرة في وقت قصير. انتظر قليلًا ثم حاول مرة أخرى.",
    "try again later": "الخدمة مزدحمة الآن. حاول مرة أخرى بعد قليل.",
}


def arabic_for(message: str) -> str | None:
    """The Arabic line for a canonical message, or ``None`` when it is internal.

    The identity catalogue is checked first (it is the older contract), then the commerce
    catalogue, which carries the till, inventory, settings, reports, products, customers and
    expenses messages — the ones a shop owner or cashier reads while working.
    """
    direct = ARABIC_MESSAGES.get(message)
    if direct is not None:
        return direct
    from app.core.commerce_messages import arabic_for_commerce

    return arabic_for_commerce(message)
