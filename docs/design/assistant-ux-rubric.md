# معيار تقييم تجربة المساعد (chat + voice)

**الهدف:** `assistant-ux-eval` — المهمة `ux-rubric`.
**الحالة:** مُقفَل قبل فتح المنتج. أي تعديل بعد كده يتكتب في «سجل التعديلات» بسبب ومصدر، مش يتعدّل في مكانه.
**النطاق:** المساعد في `fihrist.world` على الإنتاج، بحساب المالك، شات + فويس، ديسكتوب + موبايل.
**مش داخل التقييم:** صحة الحسابات والأرقام في الباك إند (دي متابَعة في `backend/docs/assistant-gap-inventory.md`)، الأسعار، ومحتوى النصوص التسويقية. لو المساعد قال رقم غلط، ده **عيوب تجربة** هنا لأن المستخدم شاف رقم غلط، لكن إصلاح الحساب نفسه مش شرط إغلاق المهمة دي.

---

## 1) القاعدة الحاكمة: الدرجة من دليل، مش من رأي

كل درجة في كل محور لازم يكون معاها **واحد من الأربعة دول**، مكتوب في التقرير بجانب الدرجة:

| نوع الدليل | الشكل المطلوب |
|---|---|
| صورة | `session-01/07-error-state.png` + وصف اللي فيها في سطر |
| رقم مقاس | `زمن الرد 4.3s` / `تباين 3.9:1` / `عرض المحتوى 412px على شاشة 360px` |
| سطر كود | `frontend/src/voice/VoiceScreen.jsx:202` + الاقتباس |
| مخرَج أداة | `axe: 2 critical` / `grep -c` بنتيجته |

**ممنوع:** «حاسس إنه بطيء»، «الشكل مش حلو»، «محتاج تحسين». أي جملة زي دي تتحول لرقم أو تتحذف.
لو الدليل ناقص، الدرجة تتحسب **صفر في المحور** لحد ما الدليل يتجاب. المحور مش بيتقيّم بالنيابة.

**القياس المتكرر:** كل زمن رد يتقاس **3 مرات** والدرجة تتحسب على **الوسيط**، والثلاثة يتكتبوا. مرة واحدة مش قياس.

---

## 2) المحاور والأوزان

| # | المحور | الوزن | المصدر الحاكم |
|---|---|---|---|
| 1 | الوصول والفهم من أول نظرة | 12 | NN/G #2، #6، #8 |
| 2 | سرعة الرد وإحساس الانتظار | 15 | NN/G Response Times، OpenAI Voice |
| 3 | شكل الفويس (البكورة، الحجم، الحركة، الإحساس بالكلام) | 15 | Apple HIG Motion، OpenAI Voice |
| 4 | الألوان والتباين والاتساق مع `theme.css` | 15 | WCAG 1.4.3 / 1.4.11، Material 3، Apple HIG Color |
| 5 | RTL والخطوط العربية | 10 | NN/G #4، Apple HIG (الاتساق) |
| 6 | الحالات الحرجة (فاضي، خطأ، نفاد ميزانية، انقطاع) | 13 | NN/G #1، #9؛ Intercom Handoffs |
| 7 | الموبايل واللمس | 10 | WCAG 2.5.8 |
| 8 | إمكانية الوصول | 10 | WCAG 2.2، Apple HIG Motion |
| | **الإجمالي** | **100** | |

**ليه الأوزان كده:** المساعد بيتباع كإنه «بتكلمه زي واحد شغال عندك»، فالثقة بتتكوّن من حاجتين: الرد سريع وصادق (2) والصوت شكله مقنع (3). الألوان وزنها عالي مش عشان الجمال، عشان قاعدة المستخدم الصريحة إن مفيش لون مخترع، وعشان التباين شرط AA مش ذوق.

---

## 3) تفصيل كل محور

### المحور 1 — الوصول والفهم من أول نظرة (12)

**المعيار المقتبس:** «The design should speak the users' language. Use words, phrases, and concepts familiar to the user, rather than internal jargon» (NN/G #2)، و«Minimize the user's memory load by making elements, actions, and options visible» (NN/G #6).

**القياس:** تفتح الشاشة أول مرة، وتوقف 5 ثواني، وتكتب: (أ) إيه اللي الشاشة بتقوله، (ب) إيه أول 3 حاجات ممكن تعملها. بعدها تدوّر على أول إجراء مطلوب (كتابة سؤال / تشغيل الفويس) وتقيس عدد النقرات والثواني لحد أول حرف.

| الدرجة | الشرط |
|---|---|
| 5 | الغرض مفهوم من غير شرح، أول إجراء ظاهر في الشاشة الأولى، 0 نقرة زيادة، ومفيش مصطلح داخلي (`trace`، `block`، `KPI`، `token`) ظاهر للمستخدم |
| 3 | الغرض مفهوم بعد تدوير العين، أو فيه مصطلح واحد غامض، أو إجراء أساسي محتاج فتح قائمة |
| 1 | المستخدم محتاج حد يشرحله الشاشة، أو الإجراء الأساسي مش ظاهر |
| 0 | مفيش دليل مكتوب |

### المحور 2 — سرعة الرد وإحساس الانتظار (15)

**المعيار المقتبس:** «0.1 second is about the limit for having the user feel that the system is reacting instantaneously… 1.0 second is about the limit for the user's flow of thought to stay uninterrupted… 10 seconds is about the limit for keeping the user's attention focused» (NN/G, Response Times). وللفويس: «we can deliver the sub-second responsiveness that humans expect from conversation» (OpenAI، GPT‑Live).

**القياس:** تسجيل شاشة + ساعة. ثلاث قيم لكل سؤال: (أ) زمن أول تغذية راجعة بعد الإرسال، (ب) زمن الرد الكامل، (ج) للفويس: من سكتة الكلام لظهور/سماع أول صوت.

| الدرجة | الشرط |
|---|---|
| 5 | أول تغذية راجعة < 300ms، الرد الكامل < 5s، والفويس < 800ms بعد السكوت |
| 4 | الرد الكامل < 8s مع مؤشر تقدّم حقيقي |
| 3 | 8–10s مع مؤشر، أو > 1s قبل أي تغذية راجعة |
| 2 | 10–20s |
| 1 | > 20s، أو انتظار بلا أي مؤشر |
| 0 | الرد بيفشل أو بيفضل معلّق |

**شرط إضافي:** المؤشر لازم يكون **مربوط بالحقيقة** (نقطة متحركة، «بيدور على مبيعات الشهر») مش شاشة تحميل عامة. NN/G: «Feedback during the delay is especially important if the response time is likely to be highly variable».

### المحور 3 — شكل الفويس (15)

**المعيار المقتبس:** «Add motion purposefully, supporting the experience without overshadowing it… Gratuitous or excessive animation can distract people» و«Make motion optional… avoid using it as the only way to communicate important information» و«Aim for brevity and precision in feedback animations» (Apple HIG، Motion). ومن OpenAI: «guess too soon, and the user gets cut off; guess too late, and the response feels sluggish».

**القياس:** فيديو 10 ثواني للبكورة في 4 حالات: خامل، بيسمع، بيفكر، بيتكلم. تقيس: قطر البكورة كـ% من عرض الشاشة، هل فيه حركة في الحالة الخاملة (المفروض مفيش أو نبض خفيف ≤ 2s دورة)، هل الحالة بتتغير بصريًا **وكمان** بنص، وهل فيه مؤشر إن المايك شغال.

| الدرجة | الشرط |
|---|---|
| 5 | أربع حالات مميزة بصريًا + نص، حركة < 300ms للتحول، البكورة 30–45% من العرض، خاملة ساكنة، وفيه إيقاف فوري واضح |
| 3 | الحالات موجودة لكن واحدة مش واضحة، أو الحركة مستمرة بلا داعي، أو الحجم مش متوازن |
| 1 | الحالة الوحيدة اللي بتفرّق صوت/سكوت، أو الحركة بتمنع قراءة أي حاجة |
| 0 | الشاشة بتفتح وبتبقى سودا/فاضية |

**قاعدة صريحة:** لو الشاشة فيها فراغ غير مبرر (مساحة ميتة > 25% من الارتفاع بلا وظيفة)، دي P1 على المحور ده.

### المحور 4 — الألوان والتباين والاتساق (15)

**المعيار المقتبس:** «The visual presentation of text and images of text has a contrast ratio of at least 4.5:1» مع استثناء «Large Text… at least 3:1» (WCAG 1.4.3 عبر WebAIM)، و«visual information required to identify user interface components and states… at least 3:1» (WCAG 1.4.11). و«Avoid using the same color to mean different things» و«Avoid hard-coding system color values» (Apple HIG، Color). ومن Material 3: طبقات الحالة (state layers) بشفافية ثابتة: **8% hover، 12% focus/pressed، 16% dragged**.

**القياس:**
1. تباين كل نص على خلفيته الحقيقية بأداة (DevTools / axe)، مش تقدير بالعين. **ممنوع التقريب لفوق**: WebAIM: «#777777—a commonly-used shade of gray with a 4.47:1 contrast ratio—does not meet this requirement».
2. `grep -rnE "#[0-9a-fA-F]{3,8}\b|oklch\(|rgba?\(" frontend/src/voice frontend/src/components/salesAssistant` — كل لون خارج `index.css` (tokens) يتسجّل كـ**لون مخترع**.
3. مطابقة `theme.css`: جدول تحويل oklch→sRGB يتحسب بالمعادلة القياسية (OKLab matrix) ويتراجع، والفرق لكل قناة ≤ 1.

**جدول التحويل المُتحقَّق منه** (أُعيد حسابه في هذه المهمة، ويطابق التعليق الموجود في `frontend/src/voice/agent/VoiceStage.jsx:17-24`):

| token | oklch | sRGB | hex | تباينه على background |
|---|---|---|---|---|
| primary | `oklch(0.72 0.1 183)` | 79, 185, 170 | `#4FB9AA` | **8.01:1** |
| chart-2 | `oklch(0.8 0.1 195)` | 101, 210, 210 | `#65D2D2` | — |
| chart-3 | `oklch(0.74 0.12 40)` | 235, 144, 112 | `#EB9070` | **7.92:1** |
| background | `oklch(0.17 0.015 190)` | 8, 18, 17 | `#081211` | — |

| الدرجة | الشرط |
|---|---|
| 5 | كل نص ≥ 4.5:1 (الكبير ≥ 3:1)، كل حدود/أيقونات وظيفية ≥ 3:1، **صفر** لون خارج الـtokens، والتحويل مطابق |
| 3 | كل النص الأساسي ≥ 4.5:1 لكن فيه لون واحد مخترع أو تباين ثانوي 3–4.4:1 |
| 1 | نص أساسي < 4.5:1، أو 3+ ألوان مخترعة، أو لون واحد بيحمل معنيين |
| 0 | الشاشة مش مقروءة |

### المحور 5 — RTL والخطوط العربية (10)

**المعيار المقتبس:** «Follow platform and industry conventions… people spend most of their time using digital products other than yours» (NN/G #4، Jakob's Law).

**القياس** على عرض 360px و1280px:
1. مفيش تمرير أفقي: `document.documentElement.scrollWidth <= clientWidth`.
2. مفيش قص للحروف العربية: قياس `scrollHeight` للحاوية النصية عند `line-height: 1.5` و`1.6` — العربي محتاج ≥ 1.6 لأسطر متعددة.
3. الأيقونات الاتجاهية (سهم الإرسال، رجوع) مقلوبة صح؛ المسافات بـ`ms-/me-/ps-/pe-` مش `ml-/mr-/`.
4. الأرقام: نفس النمط في كل الشاشة (لاتيني أو عربي-هندي، مش خلط).
5. الخط: `IBM Plex Sans Arabic` محمّل فعليًا (`document.fonts.check`)، مفيش fallback صامت.

| الدرجة | الشرط |
|---|---|
| 5 | كل الخمسة سليمة على المقاسين |
| 3 | واحدة منهم فيها خلل شكلي بسيط |
| 1 | تمرير أفقي، أو حروف مقصوصة، أو خلط أرقام |
| 0 | مفيش دليل |

### المحور 6 — الحالات الحرجة (13)

**المعيار المقتبس:** NN/G #1 («keep users informed about what is going on… Predictable interactions create trust») و#9 (مساعدة المستخدم على تشخيص الخطأ والتعافي منه)، ومن Intercom: عند التحويل لازم تقول للمستخدم «what is happening and what to expect… preferable to a silent transfer that leaves the customer wondering if the conversation is being abandoned».

**القياس:** تفتح وتصوّر **كل** حالة من دول، ولو حالة مش موجودة تُسجَّل «غائبة» مش «مقبولة»:

| الحالة | المطلوب |
|---|---|
| محادثة فاضية | أول خطوة مقترحة + 2–3 أمثلة أسئلة حقيقية بأرقام المحل |
| خطأ شبكة | نص عربي مفهوم + زر «جرّب تاني» + السؤال محفوظ مش مضمون |
| نفاد ميزانية | الرقم المتبقي + إمتى يترجع + بديل (مش رد تقني) |
| انقطاع فويس | سبب واضح + رجوع للشات بلا فقدان السياق |
| سؤال مش موجود / مش مصرّح | «مش عندي» + أقرب حاجة متاحة |
| رد طويل | قابل للقراءة، مش قص عند حد معيّن |

| الدرجة | الشرط |
|---|---|
| 5 | كل الحالات موجودة، وكل واحدة فيها: إيه حصل + إيه الخطوة الجاية + مخرج |
| 3 | 4 من 6، أو حالة واحدة بلا مخرج |
| 1 | 2 أو أقل، أو خطأ بيفضل ساكت |
| 0 | مفيش أي حالة |

### المحور 7 — الموبايل واللمس (10)

**المعيار المقتبس:** «The size of the target for pointer inputs is at least 24 by 24 CSS pixels» (WCAG 2.2 SC 2.5.8، Level AA).

**القياس:** viewport 360×740 و390×844، مع الكيبورد المفتوح:
1. كل هدف لمس ≥ 24×24 (المستهدف الفعلي 44×44 للزر الأساسي).
2. الكومبوزر ظاهر مع الكيبورد المفتوح.
3. مفيش عنصر أساسي تحت الحافة أو محتاج تمرير أفقي.
4. البكورة والرسائل مش متداخلة.

| الدرجة | الشرط |
|---|---|
| 5 | كل الأربعة سليمة على المقاسين |
| 3 | هدف لمس واحد < 24، أو الكومبوزر بيتغطي جزئيًا |
| 1 | زر أساسي مش بيتلمس، أو تمرير أفقي |
| 0 | الشاشة مش قابلة للاستخدام على الموبايل |

### المحور 8 — إمكانية الوصول (10)

**المعيار المقتبس:** «Let people cancel motion. As much as possible, don't make people wait for an animation to complete» (Apple HIG Motion) و«Avoid relying solely on color to differentiate between objects, indicate interactivity, or communicate essential information» (Apple HIG Color)، مع WCAG 2.2.

**القياس:**
1. Tab من أول الشاشة: كل عنصر تفاعلي بياخد تركيز مرئي واضح (مش outline محذوف).
2. `axe-core` على الشاشة: صفر `critical`، وكل `serious` مبرَّر كتابةً.
3. `prefers-reduced-motion: reduce`: الحركة المستمرة بتتوقف فعليًا.
4. كل أيقونة/زر بلا نص ليه `aria-label` عربي.
5. الحالة (بيسمع/بيفكر/بيتكلم) متوصّلة بـ`aria-live` مش بصريًا بس.

| الدرجة | الشرط |
|---|---|
| 5 | الخمسة سليمة |
| 3 | مشكلة واحدة (مثلاً فوكس ضعيف) |
| 1 | axe critical، أو الحالة بصرية/صوتية بلا مكافئ |
| 0 | مش متاح أصلًا للكيبورد |

---

## 4) حساب الدرجة الكلية والبوابات

```
total = Σ (score_i × weight_i) / 100        // من 5
```

**بوابات (gates) بتتنفّذ بعد الجمع، مش بتتدوّر:**

| الشرط | الأثر |
|---|---|
| أي **P0 مفتوح** | `total = min(total, 3.0)` والنتيجة **فشل** |
| 3 عيوب **P1** مفتوحة أو أكتر | `total = min(total, 3.9)` |
| عيب واحد P1 مفتوح | `total = min(total, 4.4)` |

**السلّم:** ≥ 4.5 جاهز · 3.8–4.49 مقبول بملاحظات · 3.0–3.79 ضعيف · < 3.0 مرفوض.

**مثال محسوب:** (4×12 + 2×15 + 3×15 + 1×15 + 4×10 + 2×13 + 4×10 + 3×10) / 100 = **2.74**، وبوجود P0 واحد تفضل 2.74 والنتيجة فشل. الرقم ده مقصود: محور واحد بدرجة 1 (ألوان مخترعة) بيسقط التقييم، لأن ده مخالفة صريحة لقاعدة المستخدم.

---

## 5) تعريفات الشدة

| الشدة | التعريف | أمثلة من نطاقنا |
|---|---|---|
| **P0** | يمنع إتمام المهمة الأساسية، أو بيعرض رقم/حالة غلط بثقة، أو بيكسر AA في نص أساسي، أو الشاشة مش قابلة للاستخدام على الموبايل | الشات بيرد رقم مختلف عن الداشبورد · الفويس بيفضل «بيسمع» بعد ما تسكت · نص أساسي تباينه < 4.5 · تمرير أفقي على 360px |
| **P1** | بيبطّأ أو بيلخبط الفهم لكن فيه مخرج، أو مخالفة صريحة لقاعدة مكتوبة، أو حالة حرجة غائبة | لون مخترع في الكود · مفيش حالة نفاد ميزانية · مفيش مؤشر انتظار بعد 1s · مصطلح داخلي ظاهر |
| **P2** | اتساق وجمال وأداء ثانوي | مسافة غير متسقة · أيقونة مش مقلوبة في RTL · حركة زيادة |

**قاعدة الإغلاق:** المهمة `ux-fix-p0-p1` مش بتقفل بحجة «اتصلح في الكود». لازم **صورة قبل وصورة بعد** لنفس المسار، وبناء واختبارات خضراء.

---

## 6) المصادر: إيه اللي أخدته من كل واحد

| # | المصدر | الرابط | اللي أخدته (مقتبس) |
|---|---|---|---|
| 1 | NN/G — 10 Usability Heuristics (Nielsen 1994، مراجعة 2024-01-30) | nngroup.com/articles/ten-usability-heuristics/ | «The design should always keep users informed about what is going on, through appropriate feedback within a reasonable amount of time» (#1) · «Use words, phrases, and concepts familiar to the user, rather than internal jargon» (#2) · «Minimize the user's memory load» (#6) · «Follow platform and industry conventions» + Jakob's Law (#4) |
| 2 | NN/G — Response Times: The 3 Important Limits (Nielsen 1993) | nngroup.com/articles/response-times-3-important-limits/ | عتبات 0.1s / 1.0s / 10s بنصها، وقاعدة إن التأخير المتغيّر لازم يتعامل بمؤشر، و«percent-done progress indicators should be used for operations taking more than about 10 seconds» |
| 3 | Material Design 3 — States / state layers | m3.material.io/foundations/interaction/states/state-layers | شفافيات طبقة الحالة الثابتة: **8% hover، 12% focus، 12% pressed، 16% dragged**، والطبقة بتاخد لون المحتوى (on-color) مش لون جديد → أي حالة تفاعل تتعمل بـoverlay من التوكن |
| 4 | Apple HIG — Motion | developer.apple.com/design/human-interface-guidelines/motion | «Add motion purposefully… Gratuitous or excessive animation can distract people» · «Make motion optional» · «Aim for brevity and precision in feedback animations» · «Let people cancel motion» |
| 5 | Apple HIG — Color | developer.apple.com/design/human-interface-guidelines/color | «Avoid using the same color to mean different things» · «Avoid hard-coding system color values» · «Avoid relying solely on color to differentiate…» · «Make sure all your app's colors work well in light, dark, and increased contrast contexts» |
| 6 | WCAG 2.2 عبر WebAIM (النص الحرفي للـSC) | webaim.org/articles/contrast/ | 1.4.3: «at least 4.5:1» ونص كبير «at least 3:1» (18pt / 14pt bold ≈ 24px / 18.67px) · 1.4.11: «at least 3:1 against adjacent color(s)» · «You cannot round a contrast ratio up… #777777… 4.47:1 does not meet» · SC 2.5.8: «at least 24 by 24 CSS pixels» |
| 7 | OpenAI — Continuous voice interaction with GPT‑Live (2026-08-03) | openai.com/index/continuous-voice-interaction-with-gpt-live/ | «sub-second responsiveness that humans expect from conversation» · «guess too soon, and the user gets cut off; guess too late, and the response feels sluggish» · فصل مسار الصوت عن مسار التفكير (delegation) → عتبة 800ms وقاعدة إن التفكير الطويل ميوصلش كسكوت |
| 8 | Intercom — AI-Human Collaboration: Handoffs That Work | intercom.com/learning-center/ai-human-collaboration-procedures-handoffs | handoff note بخمسة حقول (الطلب، اللي اتجمع، اللي اتلقى، سبب التحويل، الخطوة المقترحة) · «tell the customer what is happening and what to expect… preferable to a silent transfer» |

**شفافية في القراءة:** صفحات `w3.org` رجّعت 403 في هذه الجولة، فاقتبست نص الـSC من WebAIM اللي بينقل النص الحرفي ويشرحه. صفحات `m3.material.io` بتتطلب JavaScript، فقيم طبقات الحالة اتأكدت من نص الـspec المنقول في أكثر من مرجع. لو حد بيعيد التقييم ويوصل لصفحة W3C/M3 مباشرة، الاقتباس يترقّى للمصدر الأول من غير تغيير في العتبات.

---

## 7) اصطلاح الأدلة

```
docs/design/ux-evidence/
  session-01/             # قبل الإصلاح
    01-open-chat.png
    02-sales-question.png
    ...
    10-voice-listening.png
    log.md                # خطوة، وقت، زمن رد ×3، ملاحظة
  session-02/             # بعد الإصلاح، نفس الترقيم ونفس المسار
```

نفس رقم الصورة في الجلستين = نفس الخطوة. المقارنة قبل/بعد بتتم بالرقم، مش بالوصف.

---

## 8) سجل التعديلات

| التاريخ | التعديل | السبب |
|---|---|---|
| 2026-12-02 | النسخة الأولى، مُقفَلة قبل الجلسة | بدء `assistant-ux-eval` |
