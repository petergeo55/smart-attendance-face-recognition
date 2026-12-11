# Smart University Attendance System

نظام حضور ذكي للجامعة (Face Recognition + Liveness + RFID + Offline). المواصفات المعتمدة هي `docs/PROJECT_MASTER_PROMPT.md` (Version 1.0) ولم يتغير أي متطلب فيها.

**الحالة الحالية: Milestone 1 (نسخة مصغّرة تعمل على اللابتوب بدون هاردوير)**
الـ Backend فقط: طلاب، جلسات محاضرات، تسجيل حضور، منع التكرار، سجل الحضور.

---

## 1. إيه اللي موجود وإيه المؤجّل

| موجود في M1 | مؤجّل للمرحلة المتقدمة (مع الهاردوير) |
|---|---|
| Students: إضافة، عرض، تعديل، تعطيل (الاسم + الـ ID) | Courses, Classrooms, Doctors, Enrollments |
| Lecture Sessions: إنشاء، فتح، إغلاق | فحص "الطالب مسجّل في المادة" (الخطوة 5 في Section 10) |
| Attendance: تسجيل، present/late، منع التكرار، سجل الحضور | Login حقيقي و RBAC (Milestone 5) |
| ملخص الجلسة: حاضر / متأخر / غائب | Audit logs والتصحيح اليدوي (Milestone 5) |
| Alembic migrations + 44 اختبار | Face / Liveness / RFID (Milestones 2-4)، Offline Sync (Milestone 6) |

"غائب" في M1 معناه: طالب نشط ليس له سجل حضور في الجلسة. بعد إضافة المواد سيصبح: مسجّل في المادة وليس له سجل.

---

## 2. التشغيل لأول مرة (Windows 11 - PowerShell)

المطلوب: Python 3.11 أو 3.12 أو 3.13 (من python.org، علّم على "Add python.exe to PATH") و Git.

```powershell
cd Smart-University-Attendance\backend

# 1) بيئة افتراضية وتثبيت المكتبات
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2) الإعدادات
copy .env.example .env

# 3) إنشاء قاعدة البيانات (ملف attendance.db داخل backend)
alembic upgrade head

# 4) استيراد الطلاب (عدّل الملف بأسماء وأرقام الـ 14 طالب الحقيقيين)
copy ..\scripts\students.sample.csv ..\scripts\students.csv
notepad ..\scripts\students.csv
python ..\scripts\import_students.py ..\scripts\students.csv

# 5) تشغيل السيرفر
uvicorn app.main:app --reload
```

افتح المتصفح على **http://127.0.0.1:8000/docs** وجرّب كل الـ endpoints من هناك.

> **خصوصية:** `scripts/students.csv` (الأسماء والـ IDs الحقيقية) مكتوب في `.gitignore` فلن يُرفع على GitHub. لا تنقله إلى `students.sample.csv`.

---

## 3. سيناريو تجربة سريع من صفحة /docs

1. `POST /sessions` بالجسم التالي (التوقيت لازم يحتوي على timezone):
   ```json
   {"title": "Lecture 1", "scheduled_start": "2026-11-12T10:00:00+02:00", "scheduled_end": "2026-11-12T12:00:00+02:00"}
   ```
2. `POST /sessions/1/open`
3. `POST /attendance`:
   ```json
   {"student_id": 1, "session_id": 1, "method": "rfid"}
   ```
   النتيجة: `201` و `"result": "created"`
4. نفس الطلب مرة ثانية: `200` و `"result": "already_recorded"` ولا يتكوّن سجل جديد.
5. `GET /sessions/1/summary` لعرض الحاضر والمتأخر والغائب.
6. `POST /sessions/1/close` ثم حاول تسجيل حضور: `409 SESSION_CLOSED`.

ملاحظة: `method: "face"` يتطلب `"liveness_passed": true` (القيمة الحقيقية تأتي من Milestone 3).

---

## 4. الاختبارات

```powershell
cd backend
pytest
```

النتيجة المتوقعة: `44 passed` (قد يظهر تحذير deprecation عن `httpx`، وهو غير ضار).

---

## 5. الـ API

| Method + Path | الوظيفة |
|---|---|
| `POST /students` · `GET /students` · `GET /students/{id}` · `PATCH /students/{id}` | إدارة الطلاب (التعطيل: `{"is_active": false}`) |
| `POST /sessions` · `GET /sessions` · `GET /sessions/{id}` | إنشاء وعرض الجلسات |
| `POST /sessions/{id}/open` · `POST /sessions/{id}/close` | فتح وإغلاق الجلسة |
| `GET /sessions/{id}/summary` | حاضر / متأخر / غائب |
| `POST /attendance` | تسجيل حضور (`face` أو `rfid`) |
| `GET /attendance?session_id=&student_id=` | سجل الحضور |
| `GET /health` | فحص أن السيرفر شغال |

كل الأخطاء بالشكل: `{"error": {"code": "...", "message": "..."}}`

| الكود | HTTP | المعنى |
|---|---|---|
| `STUDENT_CODE_EXISTS` | 409 | الـ ID مستخدم من قبل |
| `STUDENT_NOT_FOUND` / `SESSION_NOT_FOUND` | 404 | غير موجود |
| `STUDENT_INACTIVE` | 409 | الطالب معطّل |
| `SESSION_NOT_OPEN` / `SESSION_CLOSED` | 409 | الجلسة غير مفتوحة / مغلقة |
| `INVALID_SESSION_STATE` | 409 | انتقال حالة غير مسموح (مثل فتح جلسة مغلقة) |
| `EVENT_ID_CONFLICT` | 409 | نفس `event_id` استُخدم لحدث مختلف |
| `LIVENESS_REQUIRED` | 422 | حضور بالوجه بدون liveness ناجح |
| `METHOD_NOT_SUPPORTED` | 422 | `manual` غير متاح قبل Milestone 5 |
| `INVALID_TIMESTAMP` | 422 | `occurred_at` في المستقبل |

---

## 5.1 قواعد الحضور المطبّقة

- **التكرار:** قيد `UNIQUE (student_id, session_id)` في قاعدة البيانات هو خط الدفاع الأخير، والكود يتعامل مع التصادم المتزامن.
- **`event_id`:** إعادة إرسال نفس الـ `event_id` ترجع السجل الأصلي (أساس الـ Offline Sync لاحقًا).
- **`occurred_at` و `recorded_at`:** وقت الحدث ووقت التخزين منفصلان. صلاحية الجلسة تُحكَم بوقت الحدث وليس بالوقت الحالي، فحدث حصل أثناء المحاضرة ويصل متأخرًا بعد إغلاقها يُقبل، وحدث بعد الإغلاق يُرفض.
- **present / late:** `late` إذا كان `occurred_at` بعد `scheduled_start + late_after_minutes`.
- **كل الأوقات** تُخزَّن بتوقيت UTC.
- الدالة المنطقية البحتة في `backend/app/services/rules.py` (بدون قاعدة بيانات)، ليستخدمها جهاز الـ Edge لاحقًا بنفس القواعد.

---

## 6. قرارات تحتاج تأكيدكم

| البند | الحالي | المطلوب |
|---|---|---|
| `LATE_AFTER_MINUTES` | **15 (قيمة مؤقتة)** | قاعدة الجامعة الحقيقية. تتغير من `.env` أو لكل جلسة على حدة. |
| قاعدة البيانات | SQLite للتطوير | الانتقال إلى PostgreSQL بتغيير `DATABASE_URL` + `pip install "psycopg[binary]"` |
| `method: manual` | مرفوض | يُفتح مع workflow التصحيح المعتمد في Milestone 5 |

---

## 7. إيه اللي اتجرّب وإيه اللي لا

**اتجرّب فعليًا (على Linux, Python 3.13):**
- 44 اختبار نجحوا، واختبار التزامن ثابت في 25 تشغيل متتالي من 25.
- الاختبار حدثت فيه تصادمات فعلية مع قيد UNIQUE (15 تصادم في 10 جولات × 10 threads) وقاعدة البيانات منعت التكرار في كل مرة.
- Migration: `upgrade` ثم `downgrade` ثم `upgrade` نجحوا، و `alembic check` لم يجد أي اختلاف بين الـ models والـ schema.
- تشغيل السيرفر الفعلي وسيناريو كامل: استيراد 14 طالب (مرتين، والثانية تتخطى الكل)، فتح جلسة، حضور، تكرار، رفض بدون liveness، رفض بعد الإغلاق، ملخص الجلسة.

**لم يُجرَّب (لازم تتأكدوا منه عندكم):**
- التشغيل على **Windows 11** (الأوامر أعلاه مكتوبة لكن لم أستطع تنفيذها على Windows).
- التشغيل على **PostgreSQL**. اختبار التزامن تحديدًا لازم يتعاد عليه قبل الاعتماد عليه، لأن سلوك الـ locking يختلف عن SQLite.

---

## 8. مشاكل شائعة

| المشكلة | الحل |
|---|---|
| `Activate.ps1 cannot be loaded because running scripts is disabled` | افتح PowerShell وشغّل: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `py` غير معروف | أعد تثبيت Python وعلّم على "Add python.exe to PATH"، أو استخدم `python` بدل `py` |
| `no such table: students` | لم تشغّل `alembic upgrade head`، أو شغّلته من خارج مجلد `backend` |
| `ModuleNotFoundError: app` | شغّل الأوامر من داخل مجلد `backend` |
| الـ API يرجع 422 على الوقت | لازم يحتوي على timezone: `...+02:00` أو `...Z` |
| تغيّر الـ models | لا تعدّل الجداول يدويًا: `alembic revision --autogenerate -m "message"` ثم `alembic upgrade head` |

---

## 9. هيكل المشروع

```
Smart-University-Attendance/
├── backend/
│   ├── app/
│   │   ├── api/          students.py, sessions.py, attendance.py
│   │   ├── core/         config, errors, security (dev stub), timeutils
│   │   ├── database/     base.py, session.py
│   │   ├── models/       student, lecture_session, attendance, types
│   │   ├── schemas/      student, session, attendance
│   │   ├── services/     attendance.py (engine), sessions.py, rules.py
│   │   └── main.py
│   ├── alembic/          migrations
│   ├── tests/
│   ├── requirements.txt  .env.example  pytest.ini  alembic.ini
├── ai_engine/            Milestone 2: detector, embedder, gallery, enroll, demo, tests
├── scripts/              import_students.py, download_models.py, students.sample.csv
├── docs/
└── .gitignore
```

بقية المجلدات في Section 15 (`ai_engine`, `frontend`, `edge_device`, `embedded`) تُضاف عند الحاجة لها فقط.

---

## 10. Definition of Done - Milestone 1

- [x] `alembic upgrade head` ينشئ الجداول (تم التحقق على Linux)
- [x] إضافة طالب، عرض الطلاب، إنشاء جلسة، تسجيل حضور، سجل الحضور
- [x] التسجيل الثاني لنفس الطالب والجلسة لا ينشئ صفًا جديدًا
- [x] الحضور مرفوض لجلسة غير مفتوحة أو مغلقة
- [x] اختبار التزامن ينجح
- [x] `pytest` أخضر (44 اختبار)
- [ ] **التشغيل من repo جديد على Windows 11 (على فريقكم)**
- [ ] **تأكيد قاعدة التأخير الحقيقية (على فريقكم)**

## 11. أول commit

```powershell
git init
git add .
git commit -m "Milestone 1: backend foundation (students, sessions, attendance)"
git tag v0.1
```

---

# Milestone 2: التعرف على الوجه (عرض الاسم والـ ID)

**الهدف:** لما وجهك يظهر قدام الكاميرا، يظهر فوقه الاسم والـ ID. الكاميرا: لابتوب أو DroidCam.

## خطوات التشغيل (Windows 11 - PowerShell، من مجلد المشروع الرئيسي)

```powershell
cd Smart-University-Attendance

# 1) تثبيت مكتبات الذكاء الاصطناعي (فقط OpenCV و NumPy)
backend\.venv\Scripts\Activate.ps1      # لو البيئة الافتراضية غير مفعّلة
pip install -r ai_engine\requirements.txt

# 2) تحميل النموذجين (حوالي 37 ميجا، يحتاج إنترنت مرة واحدة)
python scripts\download_models.py
```

> لو بيئتك الافتراضية في `backend\.venv` (كما في خطوات M1) فاستخدمها. الأمر الأول بدّله بمسار البيئة عندك.

### 3) تجهيز الصور
اعمل مجلد `enrollment` في المجلد الرئيسي، وبداخله **مجلد لكل طالب باسم الـ ID**:

```
Smart-University-Attendance\
└── enrollment\
    ├── 20260001\  ← صورتان إلى 5 صور واضحة لوجه هذا الطالب
    │     ├── 1.jpg
    │     └── 2.jpg
    ├── 20260002\
    │     └── 1.jpg
    ...
```
- يفضّل 2 إلى 5 صور للشخص: وجه أمامي واضح، إضاءة جيدة، وجه واحد في الصورة.
- الطلاب اللي مفيش لهم صور هيظهروا في العرض كـ **Unknown** (ده طبيعي).
- أسماء الطلاب تؤخذ من `scripts\students.csv`، والمجلد لازم يكون برقم الـ ID بالظبط.

```powershell
python -m ai_engine.enroll
```
النتيجة المتوقعة: قائمة بالطلاب اللي اتسجلوا وعدد صورهم، وسطر `Saved N face(s) ...`. لو صورة فيها مشكلة (مفيش وجه، أو أكثر من وجه) يظهر `WARNING` بالتفصيل.

### 4) تشغيل العرض

```powershell
# كاميرا اللابتوب
python -m ai_engine.demo

# DroidCam (اختر واحدة):
python -m ai_engine.demo --camera 1                               # لو برنامج DroidCam على الويندوز مثبّت (جرّب 1 ثم 2)
python -m ai_engine.demo --camera http://192.168.1.5:4747/video   # عبر الواي فاي (غيّر الـ IP لرقم الموبايل المعروض في تطبيق DroidCam)

# اختبار على صورة واحدة بدون كاميرا
python -m ai_engine.demo --image photo.jpg --out result.jpg
```
اضغط **q** أو **Esc** للخروج. على الشاشة: مربع أخضر + `الاسم (ID)` للمعروف، مربع أحمر + `Unknown` للغريب، والرقم بجانبه هو درجة التشابه، وفي الركن الـ FPS وزمن المعالجة.

## الأخطاء الشائعة

| المشكلة | الحل |
|---|---|
| `Could not read from camera source 0` | أغلق أي برنامج يستخدم الكاميرا (Zoom, Teams)، أو جرّب `--camera 1` أو `2` |
| `Model not found ... download_models.py` | شغّل `python scripts\download_models.py` |
| `Gallery not found ... ai_engine.enroll` | شغّل `python -m ai_engine.enroll` الأول |
| اسمي بيظهر Unknown بالرغم إني مسجّل | أضف صور أوضح أو في إضاءة قريبة من إضاءة العرض وأعد `enroll`. شوف الرقم بجانب Unknown: لو قريب من 0.42 ممكن تجرّب `--threshold 0.38` |
| اسم غير صحيح بيظهر لشخص مش هو | ارفع الحد: `--threshold 0.45` |
| `cv2.imshow` يعطي خطأ GUI | ثبّت `opencv-python` (وليس `opencv-python-headless`) |
| كاميرا الموبايل بطيئة | استخدم USB بدل الواي فاي، أو قلل جودة البث من تطبيق DroidCam |

## القرارات والتغييرات عن المخطط المبدئي

- **المكتبة:** استخدمت **OpenCV YuNet (كشف) + SFace (تعرّف)** بدل InsightFace. السبب: ترخيص Apache-2.0 (لا قيود تجارية)، ويتثبت بـ `pip install` عادي على Windows بدون برامج compile (InsightFace كثيرًا ما يفشل في التثبيت على Windows)، وسريع على المعالج. الكود مقسّم (detector / embedder / gallery) فنقدر نستبدل النموذج ونقارنه بـ InsightFace لاحقًا في مرحلة تقييم الدقة.
- **التسجيل التلقائي للحضور من الكاميرا غير موصول بعد.** الـ backend يشترط `liveness_passed=true` للحضور بالوجه، والـ liveness هو Milestone 3. حاليًا العرض يظهر الاسم والـ ID فقط.

## اللي اتجرّب وإللي لا

**اتجرّب فعليًا (Linux, OpenCV 5.0.0.93):**
- 12 اختبار للـ gallery والـ enroll والـ camera parsing نجحوا.
- على صورة فيها 6 وجوه حقيقية مختلفة: كل الوجوه الـ 6 اتكشفت. سجّلت 4 فقط، فاتعرّف الـ 4 بالاسم والـ ID (التشابه من 0.84 إلى 0.98) وطلع الـ 2 الباقيين Unknown (0.33 و 0.24).
- نفس الوجوه بعد blur وإضاءة ضعيفة وإضاءة عالية: كل وجه اتعرّف على نفسه (أقل تشابه 0.84).
- تجربة على فيديو بنفس مسار الكاميرا: اشتغل بسرعة حوالي 8.6 FPS مع 6 وجوه (معالج الـ sandbox، مش لابتوبك).
- تحميل النماذج مع التحقق من SHA-256.

**لم يُجرَّب (على فريقكم):**
- **الكاميرا الفعلية و DroidCam**: الـ sandbox ما فيهوش كاميرا، فاختبرت نفس الكود على فيديو. فتح الكاميرا على Windows (`CAP_DSHOW`) ونافذة العرض لازم تجربوهم.
- **الدقة على وجوه الطلاب الحقيقيين.** الحد اتغيّر لـ **0.42** (2026-11-14) بعد قياس على 31 صورة لـ 5 طلاب: أعلى تشابه بين شخصين مختلفين 0.366، وأقل تشابه لنفس الشخص 0.508. لسه محتاج قياس بصور الكاميرا وطلاب أكتر.
  - في اختباري، أقرب وجهين مختلفين وصلوا 0.31، وهو قريب من الحد.
  - وجه صغير جدًا (حوالي 50 بكسل، مثلاً بعيد عن الكاميرا) نزل تشابهه مع نفسه لـ 0.44.
  - فقف على بعد معقول من الكاميرا (نصف متر لمتر) في العرض.
- معايرة الحد وقياس FAR/FRR الرسمي (من المواصفات) بعد ما تتوفر صور كل الطلاب.

## مشاكل معروفة (Known Issues)

- ملف الوجوه `ai_engine/data/gallery.npz` **غير مشفّر بعد** (المواصفات تشترط تشفير البيانات البيومترية). مؤقتًا هو وصور `enrollment/` مكتوبين في `.gitignore` فلن يُرفعوا على GitHub. التشفير يُضاف قبل أي استخدام فعلي.
- لازم موافقة كل طالب على استخدام صورته، ومعظم الصور اللي معاك لازم تكون بموافقة أصحابها.

---

# Milestone 3: Liveness + تسجيل الحضور من الكاميرا

**الهدف:** الطالب يقف قدام الكاميرا، يتعرّف عليه، يعدّي اختبار liveness (لف الراس)، والحضور يتسجل في الـ backend تلقائيًا.

## إزاي بيشتغل

1. نفس الطالب يتعرّف عليه في **3 frames متتالية** (`CONFIRM_FRAMES`)، وأفضل تشابه لازم يعدّي الحد **ويتفوق على تاني أقرب طالب بـ 0.05** (`MATCH_MARGIN`).
2. **تحدي لف الراس**: ترتيب عشوائي (يمين ثم شمال، أو العكس) خلال 6 ثواني. القياس من landmarks بتاعة YuNet: إزاحة الأنف عن منتصف العينين ÷ المسافة بين العينين.
   - التحدي يبدأ فقط والوش مستقيم، فصورة مايلة من الأول ماتعدّيش أول خطوة.
   - يفشل لو: اللف في الاتجاه الغلط أولًا، انتهى الوقت، ظهر وش تاني، اتغيّر الشخص، اختفى الوش أكتر من ثانية، أو الوش "نطّ" فجأة.
3. لو نجح: `POST /attendance` بـ `method=face` و `liveness_passed=true` و `event_id` ثابت و `occurred_at` = وقت الالتقاط.
   - لو السيرفر واقع أو 5xx: يعيد المحاولة كل 3 ثواني **بنفس الـ `event_id`** (آمن بسبب الـ idempotency).
   - لو 4xx (جلسة مقفولة، طالب معطّل...): يتوقف ويطبع السبب.
4. الربط بين صور الوجوه والـ DB بـ `student_code` من `GET /students` (مفيش IDs مكتوبة في الكود).

## التشغيل (من المجلد الرئيسي)

```powershell
.venv\Scripts\Activate.ps1
# Terminal 1: السيرفر
cd backend; python -m uvicorn app.main:app --reload
# Terminal 2: محاضرة جديدة تبدأ دلوقتي (بتتعمل وتتفتح لوحدها)
python -m ai_engine.attend --course CS101 --room "Class 204"
# أو جلسة موجودة ومفتوحة
python -m ai_engine.attend --session 3
python -m ai_engine.attend --session 1 --camera http://PHONE_IP:4747/video   # DroidCam
```

ألوان المربع: أحمر = Unknown، أخضر = اتعرّف، أصفر = التحدي شغال، برتقالي = متسجّل قبل كده.

## قياس الـ Liveness (APCER / BPCER / ACER)

```powershell
python -m ai_engine.attend --eval genuine   # شخص حقيقي ينفّذ التعليمات
python -m ai_engine.attend --eval print     # صورة مطبوعة
python -m ai_engine.attend --eval screen    # صورة على موبايل
python -m ai_engine.attend --eval video     # فيديو متسجّل للشخص وهو بيلف راسه
python -m ai_engine.liveness_eval           # النتايج
```
كل محاولة تتسجل في `ai_engine/data/liveness_trials.csv` (مش بيبعت حاجة للـ API). APCER = أسوأ نوع هجوم (حسب ISO/IEC 30107-3). اعملوا 20-30 محاولة على الأقل لكل نوع، بأكتر من شخص، في إضاءة القاعة.

## الإعدادات (`ai_engine/config.py`) - غير معايرة

| الإعداد | القيمة | المعنى |
|---|---|---|
| `LIVENESS_TURN_RATIO` | 0.22 | قد إيه لازم الراس يلف |
| `LIVENESS_CENTER_RATIO` | 0.10 | يعتبر الوش مستقيم تحت القيمة دي |
| `LIVENESS_TIMEOUT_SECONDS` | 6 | مدة التحدي |
| `LIVENESS_LEFT_IS_POSITIVE` | True | اعكسها لو "يمين" و"شمال" طالعين بالعكس |
| `CONFIRM_FRAMES` / `MIN_FACE_WIDTH` / `MATCH_MARGIN` | 3 / 60px / 0.05 | تأكيد الهوية |

## اللي اتجرّب وإللي لا

**اتجرّب (Windows 11, Python 3.12, OpenCV 5.0):**
- 41 اختبار في `ai_engine/tests` نجحوا (منطق التحدي، الـ tracker، الـ retry، حساب APCER/BPCER).
- `api_client` على سيرفر حقيقي: تسجيل جديد = `created`، نفس الطالب تاني = `already_recorded`، بعد قفل الجلسة = `rejected SESSION_CLOSED`، والسيرفر واقع = يفضل `pending`.
- الـ backend على PostgreSQL 17: الـ migration و `/health` شغالين، والـ 44 اختبار نجحوا (الاختبارات نفسها على SQLite).

**لم يُجرَّب:**
- **بالكاميرا الفعلية وبوش حقيقي** (اتجاه اللف، القيم، السرعة). جرّبوا وظبطوا `LIVENESS_LEFT_IS_POSITIVE` لو الاتجاه معكوس.
- **أي هجوم حقيقي.** الأرقام مش معروفة لحد ما تعملوا `--eval`.

## مشاكل معروفة

- **فيديو متسجّل للطالب وهو بيلف راسه في الاتجاهين ممكن يعدّي** (الترتيب العشوائي بيقلل الفرصة لـ 50% بس). المطلوب في المرحلة الجاية: نموذج anti-spoofing بيبص على texture الصورة (passive)، ويتقاس بنفس الأداة.
- طابور إعادة الإرسال **في الذاكرة بس**: لو قفلت البرنامج والسيرفر واقع، الأحداث المعلقة تضيع (البرنامج بيطبع تحذير بأسمائهم). الحل الدائم (SQLite outbox) في Milestone 6.

---

# المواد والقاعات وتسجيل الطلاب في المواد (migration 0002)

## الجداول الجديدة
| الجدول | الأعمدة | ملاحظات |
|---|---|---|
| `courses` | `code` (فريد، بيتخزن capital: cs101 → CS101)، `name`، `is_active` | |
| `classrooms` | `name` (فريد)، `building`، `capacity`، `is_active` | |
| `enrollments` | `student_id`، `course_id` | فريد لكل (طالب، مادة) |
| `lecture_sessions` | + `course_id`، `classroom_id` | الجلسات القديمة (1 و 2) فاضيين، والجديدة لازم الاتنين |

## القواعد
- **جلسة جديدة لازم مادة وقاعة موجودين ومفعّلين.** العنوان اختياري، والافتراضي `CS101 - Computer Science`.
- **الحضور مرفوض لطالب مش متسجّل في المادة:** `422 NOT_ENROLLED`.
- **الغياب = طلاب المادة النشطين اللي ماسجّلوش** (مش كل طلاب الجامعة). العدّاد على الكاميرا بقى `المسجلين / طلاب المادة`.
- الجلسات القديمة اللي من غير مادة شغالة زي الأول (أي طالب نشط).

## الـ API الجديد
| Method + Path | الوظيفة |
|---|---|
| `POST /courses` · `GET /courses?code=&active_only=` · `GET/PATCH /courses/{id}` | المواد |
| `GET /courses/{id}/students` | طلاب المادة |
| `POST /courses/{id}/students` `{"student_codes": ["20260002", ...]}` | تسجيل طلاب (لحد 2000 في المرة، والتكرار آمن) |
| `DELETE /courses/{id}/students/{student_id}` | شطب طالب من المادة (سجلات حضوره القديمة بتفضل) |
| `POST /classrooms` · `GET /classrooms?name=` · `GET/PATCH /classrooms/{id}` | القاعات |
| `GET /sessions?course_id=&classroom_id=&status=` | فلترة الجلسات |

أكواد أخطاء جديدة: `COURSE_CODE_EXISTS` و `CLASSROOM_NAME_EXISTS` (409)، `COURSE_NOT_FOUND` و `CLASSROOM_NOT_FOUND` (404)، `COURSE_INACTIVE` و `CLASSROOM_INACTIVE` (409)، `NOT_ENROLLED` (422 في الحضور، 404 في الشطب).

## إدخال البيانات من CSV (أسهل طريقة لـ 200 طالب)
عدّل الملفات دي في `scripts\` (فيه نسخ `*.sample.csv` توضّح الشكل):
```
courses.csv       code,name                    CS101,Computer Science
classrooms.csv    name,building,capacity       Class 204,,60
enrollments.csv   course_code,student_code     CS101,20260002
```
```powershell
cd backend
alembic upgrade head
python ..\scripts\import_students.py ..\scripts\students.csv
python ..\scripts\import_catalog.py
```
تقدر تشغّله تاني بعد ما تزوّد سطور: الموجود بيتخطّى. السطور الغلط بتتطبع برقم السطر. `scripts/enrollments.csv` في `.gitignore`.

## اللي اتجرّب
- الـ backend: 58 اختبار نجحوا (منهم 14 جديد للمواد والقاعات والتسجيل والغياب).
- الـ AI engine: 50 اختبار نجحوا.
- الـ migration: upgrade ثم downgrade ثم upgrade ثم `alembic check` على SQLite وعلى قاعدة PostgreSQL تجريبية.
- على الـ PostgreSQL الحقيقية: backup في `data/backups/attendance_before_0002.dump`، ثم upgrade، ثم الاستيراد (CS101، Class 204، 5 طلاب).
- الكاميرا: `--course CS101 --room "Class 204"` عملت Session 3، وبيتر اتسجّل حاضر.

## لسه
- **الدكاترة** (مين بيدرّس أي مادة) مرتبطين بتسجيل الدخول والصلاحيات في Milestone 5.
- لو احتجت ترجّع الـ backup (من مجلد المشروع): `D:/PostgreSQL/17/bin/pg_restore.exe -U attendance -h localhost -d attendance --clean data/backups/attendance_before_0002.dump`

---

# الداشبورد (لوحة الحضور المباشرة)

السيرفر نفسه بيعرضها، فمش محتاجة CORS ولا تشغيل منفصل:

- **http://127.0.0.1:8000/dashboard** (أو `http://127.0.0.1:8000/` بيحوّل عليها)
- بتختار لوحدها **أحدث جلسة مفتوحة**. تقدر تختار جلسة تانية من القائمة فوق، أو تفتح `/dashboard?session=3`.
- بتتحدّث كل 3 ثواني من `GET /sessions/{id}/summary` (طلب واحد بدل طلب لكل طالب).
- العدد الكبير، الدائرة (نسبة الحضور)، وجوه الطلاب (بتختفي لو المادة فيها أكتر من 40 طالب)، آخر واحد سجّل، قائمة الطلاب مع فلتر (الكل / موجود / مش موجود)، سجل الوصول، تاريخ كل طالب (اضغط على اسمه)، فتح وقفل الجلسة، Export CSV (العربي سليم)، وطباعة / PDF.
- الأسماء العربي بتظهر صح هنا (بعكس شاشة الكاميرا).
- لو السيرفر وقع وهي مفتوحة: بتفضل عارضة آخر بيانات حقيقية ومكتوب "Server not reachable". البيانات التجريبية (Demo) بتظهر بس لو فتحت الملف من غير سيرفر خالص.

**تنبيه:** مفيش تسجيل دخول لسه (Milestone 5)، فأي حد يوصل للسيرفر يقدر يشوف أسماء الطلاب ويقفل الجلسات. السيرفر شغال على `127.0.0.1` (الجهاز ده بس)، **ماتشغّلوش على `0.0.0.0`** قبل ما الـ login يتعمل.

**اتجرّب:** فتحتها في المتصفح على Session 3: ظهر بيتر ومينا حاضرين و3 لسه، من غير أي errors في الـ console. والـ route عليه اختبار (59 اختبار backend نجحوا).

---

# التشغيل بضغطة واحدة (يوم العرض) - شاشة واحدة

- **دبل كليك على `Start Demo.bat`** (أو **Start Attendance Demo** على الـ Desktop).
- يفتح المتصفح على الداشبورد، و**صورة الكاميرا جوه الداشبورد نفسه** (مفيش نافذة كاميرا لوحدها).
- **تختار المادة والقاعة وتدوس `Start lecture`**: المحاضرة تتعمل وتتفتح، والكاميرا تبدأ تسجّل لها **لوحدها** خلال ثانيتين.
- أثناء المحاضرة شريط "ابدأ محاضرة" بيختفي عشان الكاميرا تاخد مساحة. لمحاضرة تانية: زرار **New lecture**. لو فيه محاضرة لسه مفتوحة بيسألك تقفلها الأول.
- **للقفل: `Stop Demo.bat`**: يقفل المحاضرات المفتوحة والكاميرا والسيرفر.

## إزاي الكاميرا بتعرف تسجّل لأي محاضرة
الكاميرا بتشتغل بـ `--follow`: كل ثانيتين بتسأل السيرفر عن المحاضرات المفتوحة، وبتسجّل لـ **آخر محاضرة اتفتحت**. قفلت المحاضرة؟ الكاميرا بتستنى ومكتوب على الصورة "No lecture open". لو حطيت `"room": "Class 204"` في `scripts\demo_settings.json` الكاميرا بتتابع محاضرات القاعة دي بس (مفيد لما يبقى فيه أكتر من قاعة).

## اللي `Start Demo` بيعمله
1. يتأكد من PostgreSQL ويحدّث الجداول.
2. يتأكد من نماذج الوش و `gallery.npz`.
3. يشغّل السيرفر (نافذة متصغّرة **Attendance Server**) لو مش شغال.
4. يقفل أي كاميرا قديمة، ويشغّل الكاميرا من غير نافذة (نافذة اللوج متصغّرة: **Attendance Camera**). الصورة على `http://127.0.0.1:8001/stream`.
5. يفتح `http://127.0.0.1:8000/dashboard`.

## الإعدادات: `scripts\demo_settings.json`
```json
{ "camera": "0", "camera_port": 8001, "room": "", "api": "http://127.0.0.1:8000" }
```
`camera`: `0` كاميرا اللابتوب، `1` كاميرا USB، أو `http://PHONE_IP:4747/video` (DroidCam).

## اتجرّب على الجهاز ده
- Start Demo: السيرفر والكاميرا والداشبورد اشتغلوا، والصورة ظهرت جوه الداشبورد ("No lecture open").
- من الداشبورد: Start lecture لـ CCE 311 في Class 204، الكاميرا اتحوّلت لها فورًا وبدأت تحدي الـ liveness لبيتر.
- اختبارات: 52 في الـ AI engine (منها سيرفر الصورة واختيار المحاضرة) و 59 في الـ backend.

## المواد الحالية
من ورقة تسجيل بيتر (الترم الأول 2026-2027): CCE 311 Operating Systems، CCE 321 Embedded Systems، CCE 312 Parallel Processing، CCE 351 Computer Networks، EPM 3EX Electrical Machines & Power Systems، GFR 3E1 Project Economics and Management. بيتر بس متسجّل فيهم. باقي الطلاب يتضافوا في `scripts\enrollments.csv` وبعدين `import_catalog.py`.

---

# GitHub والنسخ الاحتياطي ونقل المشروع

## إيه اللي على GitHub وإيه اللي لأ
- **على GitHub (repo private):** كل الكود، والداشبورد، والسكريبتات، والـ docs، والـ tests.
- **مش على GitHub عن قصد** (في `.gitignore`): أسماء الطلاب وأرقامهم (`scripts/students.csv` و `scripts/enrollments.csv`)، وصور الوشوش (`enrollment/`)، والـ embeddings (`ai_engine/data/`)، وكلمة سر الداتابيز (`backend/.env`)، ونسخ الداتابيز (`data/backups/`)، والموديلات (بتتنزل بـ `download_models.py`).

## النسخة الاحتياطية للبيانات الخاصة
```powershell
.venv\Scripts\python.exe scripts\backup_private.py              # D:\Projects\Smart-University-Attendance-private-backups\sua_private_<التاريخ>.zip
.venv\Scripts\python.exe scripts\backup_private.py --out E:\    # على فلاشة مثلًا
```
فيها الملفات الخاصة + dump كامل للداتابيز. احفظها على فلاشة أو درايف مشفّر، **مش** على GitHub أو فولدر مشترك.

## نقل المشروع لجهاز جديد
1. ثبّت Git و Python 3.12 و PostgreSQL 17 (وأعمل user و database `attendance` زي أول الـ README).
2. `git clone <رابط الـ repo>` وادخل الفولدر.
3. `powershell -ExecutionPolicy Bypass -File scripts\setup_new_machine.ps1` (venv + المكتبات + الموديلات).
4. فك الـ zip الخاص جوه فولدر المشروع، وبعدين: `pg_restore -U attendance -h localhost -d attendance --clean database\attendance_*.dump`
5. دبل كليك `Start Demo.bat`.

---

# Phase 0 (من docs/ROADMAP.md) - اللي اتعمل

- **ثغرة face-swap اتقفلت:** وش مش معروف بيبص مستقيم أثناء التحدي 3 frames = فشل. وبعد اللفّتين لازم نفس الطالب يتعرف وهو باصص مستقيم (frameين) قبل ما الحضور يتبعت. 4 tests جديدة.
- **retry storm اتصلح:** لو تحميل المحاضرة فشل، المحاولة الجاية بعد 2 ثم 4 ... لحد 60 ثانية، مش كل frame. test جديد.
- **الكاميرا أخف بكتير:**
  - `ai_engine/runtime.py`: الـ threads بتاعة OpenCV/numpy = 2 (`AI_THREADS`).
  - الـ detection على نسخة 640 (`DETECT_WIDTH`)، والـ embedding لأكبر وش بس.
  - من غير محاضرة: detection بس، 3 fps (`FPS_IDLE`)، ومفيش SFace. في المحاضرة: حد أقصى 15 fps (`FPS_LECTURE`).
  - مفيش رسم ولا JPEG لو محدش بيتفرج على الصورة.
  - `/status` بقى فيه `fps` و `frame_ms` و `cpu_cores`.
- **القياس على اللابتوب ده (بالـ CPU cycles):** قبل: حوالي 4.97 cores (الديمو وهو مستني). بعد: **0.16 core** وهو مستني، و**0.40 core** والمحاضرة مفتوحة (من غير وش قدام الكاميرا)، والذاكرة 122 MB.
- **الأسماء الحقيقية** اتشالت من الداشبورد والـ tests والأمثلة.
- **لسه:** الـ threshold 0.42 اتقاس على المسار القديم (1280). لازم يتعاد قياسه على مسار 640 بالكاميرا الحقيقية (اختبار #9 في الـ roadmap). والـ consent مسؤولية الفريق والمشرف.

---

# Phase 1 - اللي اتعمل

**السيرفر (backend):**
- ETag/304 على `/sessions` و `/sessions/{id}` و `/summary` و `/counts` و `/roster` و `/courses/{id}/students`: لو مفيش تغيير، الرد 304 فاضي.
- `GET /sessions/{id}/counts` (أرقام بس) و `GET /sessions/{id}/roster` (`[{id, student_code}]` للطلاب المتوقعين).
- `GET /sessions` بقى ≤ 3 SQL (selectinload)، و pool لـ PostgreSQL (20 connection، pre_ping).
- Validation: الـ ids من 1 لـ 2147483647، `skip` ≤ 1,000,000، `verification_score` من -1 لـ 1 من غير NaN/inf، و `event_id` **إجباري** لـ face و rfid (`EVENT_ID_REQUIRED`). أي DataError بقى 422 مش 500.
- Migration 0003: شيل index مكرر على `attendance_records.student_id`.

**الكاميرا (ai_engine):**
- **الـ loop عمره ما بيستنى الشبكة:** تحميل المحاضرة والـ roster (كل 60 ثانية بالـ ETag) بقوا في thread لوحدهم، ومعاهم الـ backoff.
- أحدث frame دايمًا (grabber thread، MJPG، buffer 1)، و motion gate وقت الانتظار (detection كل 2 ثانية لو مفيش حركة).
- الـ gallery بقت matrix جاهزة (`reduceat`)، بنفس النتايج بالظبط.
- البث: جودة 70، ≤ 10 fps، ≤ 3 مشاهدين، ومفيش encode لو محدش بيتفرج.
- `/status` فيه `fps` و `frame_ms` و `cpu_cores` و `detect_calls_per_min` و `sface_calls_per_min` و `watchers` و `last_frame_age`.

**الداشبورد:** polling بالـ ETag، قايمة الجلسات كل 30 ثانية، ويقف (ويقفل الـ stream) لما التاب يتخفى.

**القياس (CPU cycles، اللابتوب ده):** الكاميرا وهي مستنية محاضرة **0.04–0.05 core** (كانت 0.16 بعد Phase 0، و 4.97 قبلها)، والذاكرة 136 MB.

**الاختبارات:** backend 134، AI engine 106، كلها ناجحة. واتراجعت بـ 3 مراجعين (اتصلح 5 مشاكل: datetime overflow، تسريب أماكن المشاهدين في البث، release الكاميرا أثناء القراءة، والداشبورد والكاميرا يختاروا نفس المحاضرة الحية).

**لسه من Phase 1 (محتاجة ناس أو هاردوير):** قياس الـ threshold على مسار 640 بصور الكاميرا، liveness pilot، زمن الطابور، soak 8 ساعات، ESP32 + PN532.

---

# تسجيل وش طالب من الكاميرا (`Enroll Student.bat`)

أحسن من صور الموبايل: نفس الكاميرا والمسافة والإضاءة اللي هيتسجل بيها الحضور.

1. (اختياري) شغّل `Start Demo.bat` الأول: الأداة بتاخد الصور من الكاميرا الشغالة، فمش محتاج تقفل حاجة.
2. دبل كليك `Enroll Student.bat`، واختار الطالب من القايمة (رقم أو الـ ID). جنب كل طالب عدد وشوشه في الـ gallery وعدد صوره.
3. الطالب يتبع اللي مكتوب على الشاشة: **مستقيم ← يمين شوية ← شمال شوية ← مستقيم** (الشاشة زي المراية، وفيه سهم). الصور (8) بتتاخد لوحدها لما الوضع والحجم والوضوح والإضاءة يبقوا كويسين.
4. في الآخر الأداة بتتأكد إن الصور كلها لنفس الشخص، وبتحذر لو شبه طالب تاني متسجل. **Enter** يحفظ، **R** يعيد، **Esc** يخرج.
5. الصور بتتحفظ في `enrollment/<ID>/cam_*.jpg` (برا GitHub)، والوشوش بتتضاف للـ gallery، والكاميرا الشغالة بتقراها لوحدها خلال ثواني.

`--replace`: ينقل الصور القديمة لـ `enrollment/<ID>/_old/` ويشيل وشوشه القديمة من الـ gallery (مفيد عشان تبدّل صور الموبايل بصور الكاميرا).
```powershell
.venv\Scripts\python.exe -m ai_engine.capture_enroll --code 20260002 --replace
```

**بعد ما الـ 5-6 يتسجلوا من الكاميرا:** نعيد قياس الـ threshold على الصور الجديدة (اختبار #9 في الـ roadmap).

---

# الفيديو في العرض: 30 fps (`display_fps`)

- في `scripts\demo_settings.json`: `"display_fps": 30`. الفيديو في الداشبورد بيتعرض بسرعة الكاميرا (30 fps)، والتحليل (detection + SFace + liveness) بيفضل **15 fps** بس.
- بيشتغل في thread لوحده بيرسم كل frame بآخر نتيجة تحليل، فـ frame تحليل بطيء مش بيوقف الفيديو.
- **للمنتج على جهاز القاعة:** خليها `0` (الفيديو = سرعة التحليل، أقل استهلاك).

**ليه كان بطيء (اتقاس على اللاب ده):**
1. DirectShow كان بيدّي 10 fps بس (YUY2) ← بقينا نستخدم Media Foundation (30 fps).
2. Media Foundation بيبعت الـ frames **اتنين اتنين** (فرق 9 ms ثم 62 ms)، وعرض أحدث frame بس كان بيرمي النص ← دلوقتي الاتنين بيتعرضوا بالترتيب وبمسافات متساوية (تأخير ~33 ms).
3. ساعة `time.monotonic` على الويندوز دقتها ~15.6 ms ← بقينا نستخدم `perf_counter` لتوقيت الـ frames.
4. الـ OpenCV thread pool المشترك كان بيخلي الرسم يستنى موديل الوش ← `AI_THREADS=1` (كل call في الـ thread بتاعه).

**القياس:** الفيديو **30 fps** (كان 10)، والتحليل 13–15 fps، و ~1.06 core وفيه وش قدام الكاميرا ومحاضرة مفتوحة.

---

# Phase 3 (الجزء الأول): تسجيل الدخول والصلاحيات ومفتاح الكاميرا

**أول مرة بس:** دبل كليك `Create Admin.bat` واكتب username و password (الباسورد مخفي ومش بيتحفظ نص عادي، بيتخزن argon2id). بعدها `Start Demo.bat` والداشبورد هيطلب login.

**مين يقدر يعمل إيه:**

| | admin | doctor | الكاميرا (device) |
|---|---|---|---|
| الطلاب والمواد والقاعات والتسجيل: قراءة | ✓ | ✓ | ✗ |
| إضافة / تعديل / تسجيل طلاب في مواد | ✓ | ✗ | ✗ |
| بدء / فتح / قفل محاضرة | ✓ | ✓ | ✗ |
| تسجيل حضور | ✓ | ✗ | ✓ محاضرات قاعتها بس |
| المستخدمين والأجهزة | ✓ | ✗ | ✗ |

- من غير login: كل الـ API بيرجّع **401** (ما عدا `/health` و `/dashboard` و `/auth/login`). الدور الغلط: **403**.
- **الكاميرا** بتدخل بمفتاح (`dev_...`) مربوط بقاعة واحدة: بتشوف وتسجّل لمحاضرات قاعتها بس، ومتقدرش تعمل محاضرات ولا تقرا أسماء الطلاب. الـ `device_id` في السجل بييجي من المفتاح، مش من الطلب. `Start Demo` بيعمل المفتاح لوحده (`ai_engine/data/device.key`، برا GitHub).
- **5 باسوردات غلط** = الحساب يتقفل 5 دقايق. الـ token صالح 12 ساعة، و **Log out** بيلغيه فورًا. تغيير الباسورد أو تعطيل الحساب بيطلّع المستخدم من كل مكان.
- **محاضرة مفتوحة واحدة بس في كل قاعة** (`ROOM_BUSY`، ومعاها unique index في الداتابيز). "Start lecture" بيعرض يقفل محاضرة **نفس القاعة** بس، مش كل الجامعة. والمحاضرة أقصاها 8 ساعات.

**أوامر الإدارة** (`scripts\manage.py`):
```powershell
.venv\Scripts\python.exe scripts\manage.py create-admin
.venv\Scripts\python.exe scripts\manage.py create-user --role doctor
.venv\Scripts\python.exe scripts\manage.py users
.venv\Scripts\python.exe scripts\manage.py create-device --room "Class 204" --replace
.venv\Scripts\python.exe scripts\manage.py devices
```
API للـ admin: `POST /users`، `PATCH /users/{id}`، `POST /devices` (المفتاح بيظهر مرة واحدة)، `POST /devices/{id}/key` (مفتاح جديد)، `POST /devices/{id}/revoke`.

**اتجرّب:** 150 اختبار backend (منهم 15 أمان: كل route من غير login = 401، الدكتور ما يقدرش يدير، الكاميرا محبوسة في قاعتها، مفتاح ملغي/متبدل ما يشتغلش، قفل الحساب، logout) و 115 AI. وعلى السيرفر الحقيقي: admin مؤقت فتح محاضرة، الكاميرا اتحوّلت لها بمفتاحها، والـ token اترفض بعد logout، والحساب المؤقت اتمسح.

**لسه من Phase 3:** audit log، SSE بدل polling، TLS، فصل أدوار PostgreSQL، وصلاحيات الدكتور على مواده بس (محتاجة ربط الدكاترة بالمواد).
