# خريطة طبقة الهوية والأمان والبريد — system-sales

الحالة: عمل جارٍ ضمن هدف `auth-layer-gap-audit`. كل سطر هنا مقروء من الكود على
`ed5c44e` (main، ٣ ديسمبر ٢٠٢٦) أو من بيئة الإنتاج على Northflank، لا من الذاكرة.

## ١. أين تعيش الطبقة

| الجزء | المسار |
|---|---|
| الوحدات (بعد إعادة الهيكلة) | `backend/app/modules/identity/` |
| إرسال البريد وقوالبه | `backend/app/modules/identity/email_delivery.py` (452 سطرًا) |
| البريد التسويقي/المحادثات | `backend/app/modules/conversations/gateway/email.py` |
| الأمان الأساسي | `backend/app/core/security.py` (تجزئة الباسورد، JWT) |
| قفل الحساب | `backend/app/core/auth_lockout.py` (Redis + Lua، تصعيد ١٥ دقيقة ← ٢٤ ساعة) |
| الكوكيز و CSRF | `backend/app/modules/identity/cookies.py` |
| صفحات الفرونت | `frontend/src/pages/{Login,Register,ForgotPassword,ResetPassword,VerifyEmail,AcceptInvitation}.jsx` |
| محرك الجلسات في الفرونت | `frontend/src/lib/AuthContext.jsx` + `frontend/src/lib/api.js` |

## ٢. نقاط النهاية (identity routers)

تسجيل `POST /auth/register` (202 محايد ضد تعداد الحسابات) · `POST /auth/verify-email` ·
`POST /auth/resend-verification` · `POST /auth/login` · `POST /auth/password-reset/request` ·
`POST /auth/password-reset/confirm` · `POST /auth/refresh` · `POST /auth/logout` ·
`GET /auth/me` · `POST /auth/switch-tenant` · `POST /auth/mfa/{verify,enroll,confirm,disable}` ·
`POST /auth/password/change` · `GET /auth/sessions` · `POST /auth/sessions/{revoke-others,revoke-all}` ·
`POST /auth/sessions/{id}/revoke` · `POST /invitations/accept` ·
`GET /auth/google/authorize` · `POST /auth/google/complete` · `GET /auth/google/callback`.

## ٣. خط أنابيب البريد

1. الطلب يكتب صف توكن مجزّأ (SHA-256) في قاعدة البيانات، لا التوكن نفسه.
2. مهام متكررة في `scheduler_worker` تفرّغ الطابور كل ٥ ثوانٍ:
   `password_reset_email` و`email_verification_email`.
3. `ResendEmailSender` يرسل عبر `https://api.resend.com/emails` بمفتاح إيديمبوتنسي.
4. صلاحية رابط الاستعادة ساعة، ورابط التحقق ٢٤ ساعة (مطابقة لنص الرسالة).

## ٤. فجوات مؤكدة بدليل

### ف١ — حرجة: البريد مطفأ في الإنتاج، فلا تحقق ولا استعادة باسورد
- دليل البيئة (Northflank، `system-sales/runtime-environment`):
  `EMAIL_DELIVERY_ENABLED=false` · `EMAIL_DELIVERY_STRICT=false` · `RESEND_API_KEY` **غير موجود** · `EMAIL_FROM` **غير موجود**.
- دليل الكود: `backend/app/core/config.py:444-452` — `auth_email_delivery_configured`
  تحتاج الأربعة معًا، وإلا كل إرسال يرمي «email delivery is not configured».
- والأسوأ أنه مقصود ومكتوب: `config.py:615-627` يسمح بالإقلاع بلا بريد عندما
  `EMAIL_DELIVERY_STRICT=false` ويكتب في اللوج: «password-reset-by-email is unavailable».
- الأثر: أي مستخدم جديد لا يستطيع تأكيد بريده، وأي مستخدم نسي باسوره لا يستطيع استعادته.

### ف٢ — حرجة: حماية البوت معطلة
- `TURNSTILE_SECRET_KEY` غير موجود في بيئة الإنتاج.
- الأثر: `turnstile.verify` لا يعمل، وتسجيل الحساب وإعادة إرسال التحقق وطلب استعادة
  الباسورد بلا أي بوابة بوت، وتحدي تسجيل الدخول بعد فشل متكرر لا يظهر أبدًا.

### ف٣ — عالية: رسائل البريد بالإنجليزية وبلا هوية بصرية
- `email_delivery.py:67,77,108,111` — «Reset your password» و«Confirm your email address»،
  HTML مجرد بلا RTL ولا اسم المتجر ولا تذييل.
- الأثر: المنتج عربي بالكامل في الواجهة، والرسالة الوحيدة التي تصل للعميل إنجليزية.

## ٥. ما يلي

استكمال جرد الفجوات: الجلسات وإبطالها، صلاحية الكوكيز و CSRF، سياسة الباسورد،
توكنات الاستعادة، جوجل، الدعوات والأدوار، إغلاق الحساب، ثم مصفوفة السيناريوهات.
