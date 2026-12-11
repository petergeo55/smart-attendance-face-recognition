# خارطة طريق Smart University Attendance: من الديمو الشغال لمنتج كامل وخفيف على الموارد

> **تاريخ الكتابة:** 2026-11-15 (النسخة المراجَعة بعد ملاحظات المراجعين).
> **الأساس:** الخطة المرشحة رقم 2، "roadmap from working demo to a complete, resource-lean product". خدت أعلى مجموع من المحكّمين الاتنين (43 من 50 عند كل واحد فيهم).
> **اللي اتضاف عليها من الخطط التانية:**
> - smoke test كشرط merge، وtags باسم `demo-stable-N`.
> - توزيع الشغل على أدوار (P1 لـ P5). **عدد الفريق لسه ما اتأكدش.**
> - تقسيم `attend.py` بدري.
> - تجربة الكاميرا الموجودة قبل الشراء.
> - طلب قطع RFID من الأسبوع الأول.
> - شروط الإرجاع وفحص الأجهزة الـ renewed.
> - قياس تكلفة الـ kiosk قبل شراء الشاشة.
> - تسجيل نسخة الموديل والـ threshold مع كل حضور.
> - SSE والـ time zone كمهام صريحة.
> - أهداف مقترحة يتفق عليها الفريق مع المشرف.
> - الـ consent وسياسة الاحتفاظ بالبيانات كبوابة إجبارية من المرحلة 0.
>
> **قاعدة الأرقام:** كل رقم هنا جاي من واحد من 3 مصادر:
> 1. قياس على اللابتوب، وملفاته في (local measurement folder, not in the repo).
> 2. سعر من بائع، مكتوب معاه التاريخ.
> 3. مصدر منشور ليه رابط.
>
> أي رقم مكتوب جنبه "هدف مقترح" ده هدف وليس قياس. وأي حاجة مكتوب جنبها "يُقاس" لسه ما اتقاستش. و"محسوب" يعني حساب من أرقام مقاسة أو من قيم في الكود، مش قياس.

---

## 1. الوضع الحالي، وإيه اللي اتقاس

### اللي شغال النهارده

| الجزء | الحالة |
|---|---|
| `backend/` | شغال: FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL 17، و59 test. فيه event_id idempotency، وunique على (student, session)، والأوقات UTC. **مفيش auth**: `core/security.py` لسه stub. |
| `ai_engine/` | شغال: YuNet + SFace (cv2.dnn، OpenCV 5.0)، وhead-turn liveness، و`--follow` و`--serve 8001`، و52 test. |
| `dashboard/index.html` | صفحة static واحدة بتعمل polling كل 3 ثواني. |
| `scripts/demo.py` + `Start Demo.bat` | الديمو بيقوم بضغطة واحدة. |
| البيانات | 14 طالب، 6 مواد، قاعة واحدة. 5 طلاب بس ليهم صور (31 embedding)، و**ما فيش consent مكتوب مسجل ليهم** (الـ README بيقول بس إن الـ consent مطلوب). match threshold = 0.42. liveness thresholds مش متعايرة. APCER و BPCER ما اتقاسوش. |

### أهم القياسات

ظروف القياس: Ryzen 7 7735HS. الديمو الحي ووكلاء تانيين كانوا شغالين في نفس الوقت، فالتذبذب حوالي ±30–50%. القيم الأساسية من `results_micro_run2.json`.

| البند | القيمة | ملاحظة / مصدر |
|---|---|---|
| CPU بتاع عملية الكاميرا في الديمو (unthrottled، غالبًا idle) | **4.97 logical cores** لما يتحسب بالـ cycles (`QueryProcessCycleTime`)، والمدى 2.2–5.7 cores على نوافذ القياس | عدادات الـ ticks في Get-Process و Task Manager بتبيّن 0.63–0.95 core بس. يعني بتقلل الرقم 4–6 مرات، وما ينفعش نحدد مقاس الهاردوير منها. |
| ذاكرة عملية الديمو | 208–252 MB working set، و716–727 MB private، و55 thread | |
| bench loop الحالي متظبط على 15 fps (detect 1280 + embed، 16 threads) | **411.7%** من core واحد (439.2% مع الرسم والـ JPEG) | `results_loops.json`. ده loop متحدد بـ 15 fps، مش الديمو الحقيقي اللي شغال unthrottled. |
| loop خفيف (detect 640 + embed على الصورة الكاملة، thread واحد، 15 fps) | **66.5%** من core واحد، ومفيش deadlines فايتة، و46.7 ms work للفريم | **خلفية رمادية مسطحة ووش واحد بالظبط.** مع خلفية صورة مموهة اتلقط وش تاني، والـ max fps على thread واحد نزل من 21.3 لـ 12.7. يعني 66.5% ده best case لحد ما نقيس على frames الكاميرا الحقيقية. |
| ميزانية الفريم عند 15 fps | 66.7 ms (محسوب: 1000 ÷ 15) | الـ loop الخفيف بياخد 46.7 ms منها على thread واحد على اللابتوب |
| frames فيها landmarks بس (اللي الـ liveness محتاجها) عند 640 و15 fps | 26.4% من core واحد | |
| YuNet عند 1280x720 | 61.6 ms wall / 57.1 ms CPU على thread واحد. 24.7 ms wall / 216.6 ms CPU على 16 thread | السبب busy-wait في ConcRT |
| YuNet عند 640x360، thread واحد | 12.5 ms wall / 13.9 ms CPU | الـ resize بياخد 0.107 ms |
| SFace لكل وش | 30.2 ms على thread واحد، و5.6 ms على 16 thread | |
| `observe()` لكل frame (16 thread، بيعمل embed لكل وش) | 36.2 ms لوش واحد، 72.2 ms (603 ms CPU) لـ 6 وشوش، 98.9 لـ 10 وشوش | التكلفة بتزيد خطيًا مع عدد الوشوش |
| imdecode لـ JPEG بمقاس 1280 | 2.38 ms | proxy لتكلفة فك MJPEG من الكاميرا |
| جودة الـ detection عند 640 | وشوش 60 px أو أكبر: 31/31 detected و31/31 leave-one-out صح، و0 قبول غلط. عند 40 px: 25/31 | الـ cosine مقارنة بالمسار الكامل: median 0.9575، وأقل قيمة 0.611، فلازم نعيد قياس الـ threshold. صور نضيفة لـ 5 أشخاص بس. |
| `Gallery.top_two` | 4.25 ms عند 5,000 vector. matmul+argmax على matrix محسوبة مسبقًا: 0.096 ms، بس **من غير تجميع لكل طالب ومن غير top-two** | نسخة الإصلاح الكاملة (matrix + `np.maximum.reduceat` + top-two): 6.27 → **0.133 ms** عند 6,000 vector (ai_engine audit) |
| JPEG q80 | 1280: حوالي 78,254 B للفريم = 9.39 Mbit/s عند 15 fps. 640: حوالي 28,503 B = 3.42 Mbit/s | محتوى صناعي |
| committed memory بعد `import numpy, cv2` | **الأدلة متعارضة.** الـ audit: 502.8 MiB افتراضيًا، و20.5 MiB مع `OPENBLAS_NUM_THREADS=1`، وبينسب حوالي 480 MiB لـ numpy/OpenBLAS. الـ benchmark: حوالي 506 MB committed بعد `import cv2` لوحده | الـ 20.5 MiB على الأغلب رقم numpy لوحده. يعني الـ cap بيوفر حصة OpenBLAS بس، وحصة cv2 تفضل. ده commit مش resident. يُقاس الاتنين مع بعض على الجهاز. |
| Backend: 10 قاعات + 5 boards ومفيش حد بيسجل | 21.0 req/s، و526 KiB/s، والـ API بياخد 16% من core | `bench_load.py`. **الـ CPU هنا tick-based** (`GetProcessTimes`)، فممكن يكون أقل من الحقيقة. الـ bytes و req/s مش متأثرين. |
| نفس الحمل على prototype فيه ETag/304 و`/counts` وselectinload وclassroom filter | 12.8 req/s، و**17 KiB/s**، و2.7% API + 1.0% Postgres (tick-based) | `bench_opt.py`. من غير SSE، وأثر SSE لسه يُقاس. الـ CPU يتعاد بالـ cycles قبل قرار مقاس السيرفر. |
| `GET /sessions?limit=50` | 51 SQL، و33.4 ms. مع selectinload بقى 11.6 ms | |
| تحديث الـ roster على كل جهاز | 9 requests و505,796 B كل 30 ثانية، عند 4,000 طالب | |
| قاعدة بيانات ترم صناعي (4,000 طالب، 198,893 سجل) | 65 MB، وكل الـ queries المهمة أقل من 1 ms | |
| DB pool | 4 clients: 537 req في 6 ثواني و5 connections جديدة. 16 client: 430 req و71 connection جديدة | |
| تقارير | تقرير مادة (220 × 28): 121 ms. استعلام "أقل من 75%" على مستوى الجامعة: 281 ms | |

### Bugs ومشاكل اتأكدنا منها

- **ثغرة face-swap في الـ liveness** (`tracker.py:153`): لو وش غير معروف كمّل لفّات الرأس بعد ما الطالب B اتعرف عليه 3 frames، بيتسجل حضور لـ B. اتعملت لها repro.
- **retry storm** (`attend.py:509`): 30 API call في 30 frame لما المحاضرة تفشل تتحمّل.
- **الـ API بيقبل أي حاجة:** request فيه `device_id='anything-i-want'` و`verification_score=-999` اتقبل (201). و`student_id=2**63` بيرجّع 500.
- **الجهاز يقدر يفتح محاضرات:** `attend.py:456` بينادي `client.start_session`.
- **"Start lecture" بيقفل كل المحاضرات المفتوحة في الجامعة.** واتقبلت 3 sessions مفتوحة في نفس القاعة.
- **التقارير القديمة بتتغير:** الغيّاب في session مقفولة نزل من 47 لـ 46 بعد ما طالب اتشال من المادة.

### اللي ما اتقاسش لسه

- استهلاك الكهرباء على أي جهاز.
- أي حاجة على ARM أو Linux، ومنها دقة عدادات الـ CPU على Linux.
- الـ fps والـ format الحقيقيين للكاميرا، والـ latency الحالية.
- تشغيل 8 ساعات متواصلة.
- APCER و BPCER و FAR و FRR على frames حقيقية من الكاميرا.
- تكلفة passive anti-spoof model.
- تكلفة الـ kiosk UI.
- CPU الـ backend بالـ cycles.
- زمن تسجيل الطالب الواحد على الباب، وزمن الطابور لأكبر مادة.

---

## 2. المبادئ

1. **خفيف على الموارد (resource-light).**
   - بنحدد مقاس الجهاز على الـ pipeline الخفيف (66.5% من core، best case بخلفية مسطحة ووش واحد)، مش على الحالي (الديمو 4.97 cores unthrottled).
   - ما فيش GPU ولا NPU، لأن cv2.dnn في OpenCV 5.0 طبع `Targets are not supported by the new graph engine for now`.
   - فلوس الهاردوير تروح لجهاز القاعة، مش للسيرفر. حمل السيرفر بعد الإصلاحات بضعة % من core، بس الرقم ده tick-based وممكن يكون أقل من الحقيقة، فيتعاد بالـ cycles قبل القرار النهائي.
2. **ما نشتغلش لو مفيش حاجة بتحصل.** مفيش محاضرة يبقى مفيش SFace، والكاميرا تتقفل افتراضيًا. مفيش مشاهد يبقى مفيش رسم ولا JPEG. والـ roster بيتنزل للطلاب المسجلين بس، ولما يتغير بس.
3. **الترتيب: الفحص الرخيص الأول.** motion gate (0.7–1.4 ms)، بعدين YuNet على نسخة 640x360، بعدين SFace بس لما الـ tracker يحتاج هوية.
4. **مبني على الأحداث (event-driven).** push بـ SSE، مع ETag/304 و`/counts` كـ fallback كل 15–30 ثانية. ومفيش أي network I/O جوه الـ frame loop، والـ retries كلها بـ backoff.
5. **offline-first.** كل event يتكتب في SQLite outbox قبل ما يتبعت، وما يتمسحش إلا بعد ack من السيرفر. والـ event_id نفسه من أول الطريق لآخره.
6. **الخصوصية والثقة قبل الـ LAN.**
   - **بوابة إجبارية:** مفيش تصوير وشوش جديدة، ولا liveness trials، ولا enrollment، قبل ما يبقى فيه سجلات consent مكتوبة من كل مشارك وموافقة مؤسسية. لو المشرف قرر إن اختبارات الفريق الداخلية بأعضاء الفريق نفسهم محتاجة موافقته هو بس، القرار ده يتسجل مكتوب.
   - سياسة احتفاظ مكتوبة قبل أي enrollment جديد.
   - ما نفتحش أي حاجة برا `127.0.0.1` قبل auth و device keys و TLS. والـ API الحقيقي والـ MJPEG ما يطلعوش على الـ LAN قبل ما شروط خروج المرحلة 3 تعدّي.
   - الـ gallery متشفرة، وفيها codes بس من غير أسماء.
   - مفيش تسجيل فيديو، ومفيش CORS `*`. البث البعيد (remote stream) flag للديمو بس، مقفول افتراضيًا في المنتج.
   - ما نستخدمش DroidCam على Wi-Fi مشترك لاختبارات القاعة، لأنه بيبعت فيديو الطلاب من غير تشفير.
   - مفيش أسماء حقيقية في صفحات static أو test data، ومفيش صور طلاب على أي جهاز عرض أو جهاز هيترجع للبائع.
7. **نقيس قبل ما نشتري، وبعد كل تغيير.**
   - **الصرف قبل البوابة:** قبل ما الـ benchmark يعدّي، أقصى صرف هو 1,573 جنيه أطراف وعداد كهرباء، ووحدة واحدة 9,600 بشرط إرجاع. المجموع 11,173. والـ C920 (4,020) بس لو الكاميرا الموجودة فشلت في اختبار #8 في المرحلة 0.
   - **طريقة قياس الـ CPU:** على Windows بالـ cycles (`QueryProcessCycleTime`). على Linux بـ `perf stat -e cycles`، أو `/proc/<pid>/stat` (utime + stime) بعد ما نتحقق منه بـ single-thread duty-cycle check زي اللي اتعمل على اللابتوب. دقة عدادات Linux مقارنة بالـ cycles لسه تُقاس.
8. **الديمو يفضل شغال.** smoke test مدته 10 دقايق قبل كل merge، وtag باسم `demo-stable-N` في آخر كل مرحلة، والسلوك الجديد ورا config flag. وطريق `Start Demo` على اللابتوب لوحده يفضل احتياطي ليوم المناقشة.
9. **نلتزم بالـ scope.**
   - قاعة واحدة وكاميرا واحدة. ربط الجهاز بالقاعة مجرد تجهيز معماري.
   - ممنوع: multi-camera، وattendance prediction، وstudent dashboard، وAI SQL حر.
   - multi-face (5.1) والـ assistant (5.2) والـ touchscreen (5.3) scope معتمد، بييجوا بعد ما الأساس يستقر.
   - **مفيش حذف ولا إضافة لأي خاصية من غير موافقة مكتوبة من المشرف**، والموافقة تتسجل في جدول القرارات (القسم 7).

---

## 3. الهاردوير المقترح

كل الأسعار اتقرت يوم 2026-11-14 (عداد الكهرباء يوم 2026-11-15)، ولازم تتراجع تاني يوم الشراء. ملاحظات على المصادر:
- صفحات منتجات RAM Electronics بتكتب "Not Available For Sale" حتى على حاجات شكلها متوفرة. المخزون مش واضح إلا لو الـ listing كاتب "Out of stock" صراحة، فاتصل بيهم وأكّد.
- أسعار Future Electronics جاية من search snippets بس (الموقع رد بـ HTTP 429)، فهي مش متأكدة.
- أسعار Amazon EG متقرية من خلال Pricena.

### 3.1 الجدول

| الجهاز | ليه | السعر (EGP): البائع، التاريخ | البدائل |
|---|---|---|---|
| **جهاز القاعة (edge):** Renewed Lenovo ThinkCentre M710Q Tiny، i5-6500T 4C/4T، 8 GB، 256 GB SSD، معاه case و PSU. نشغّل عليه **Ubuntu LTS** | <ul><li>أرخص جهاز x86 كامل لقيناه، وأرخص من Pi 5 8GB من غير أي إضافات.</li><li>بيشغّل نفس wheel بتاع opencv-python 5.0 ونفس الكود، فمفيش port لـ ARM.</li><li>i5-6500T: 4C/4T، من 2.5 لـ 3.1 GHz، و35 W TDP (Intel ARK).</li><li>**الـ pipeline الخفيف مثبت على 1–2 thread، فالسرعة لكل core هي اللي بتحسم.** Geekbench 6 single-core: Pi 5 = 789 (CNX، من قاعدة Geekbench مش تشغيل CNX نفسه)، N100 = 1,213 (CNX). i5-6500T حوالي 1,044 (صفحة المعالج على Geekbench Browser، من search snippet، والصفحة ردت 403، فالرقم **مش متأكد منه**). الأرقام دي ما بتتنبأش بأداء YuNet/SFace. **الرقم الحاسم** هو work لكل فريم على thread واحد على الوحدة نفسها، ومرجعه 46.7 ms على اللابتوب (Zen 3+ بـ boost فوق 3.2 GHz).</li><li>الـ working set المقاس 153–210 MB، فالـ 8 GB زيادة عن الحاجة.</li><li>**ليه Ubuntu:** Microsoft أنهت دعم Windows 10 في 2025-10-14، والجيل السادس من Intel مش في قايمة معالجات Windows 11 المدعومة (القايمة بتبدأ من الجيل التامن). الاتنين اتأكدوا يوم 2026-11-15 (الروابط في القسم 8). وكمان Linux بيدينا systemd `Restart`/`WatchdogSec`.</li><li>لو فشل كجهاز edge، نستخدمه سيرفر ثابت، فالفلوس ما تضيعش.</li></ul> | **9,600**: noon عن طريق Pricena، 2026-11-14 (العرض كان عمره حوالي 21 ساعة، والإعلان بيذكر ضمان 24 شهر لما noon يكون هو البائع). **مدة الإرجاع مش معروفة**، وتتأكد وتتسجل قبل الطلب. | <ul><li>**M720q Tiny** (جيل 9 i5) بـ 13,000 من noon، 2026-11-14، لو الفريق لازم يفضل على Windows 11 (الجيل التاسع في قايمة Windows 11) أو محتاج headroom أكتر (اتأكد من الـ CPU بالظبط).</li><li>**GMKtec G3 Plus N150** بـ 22,850 + 21 شحن، Amazon EG عن طريق Pricena. كهرباء الـ N150 **مش معروفة**، فلو السبب هو الكهرباء لازم تتقاس على وحدة N150 قبل التحويل.</li><li>Pi 5 8GB بـ 15,500 من غير إضافات (RAM، المخزون مش واضح).</li></ul> |
| **السيرفر:** لابتوب الفريق (Ryzen 7 7735HS) | الحمل المقاس صغير: 2.7% API + 1.0% PG لـ 10 قاعات في الـ prototype (tick-based، يتعاد بالـ cycles)، والقاعدة 65 MB للترم. في الديمو يتظبط إنه ما ينامش وهو على الكهرباء. | **0** (موجود) | M710Q تاني بـ 9,600، أو M720q بـ 13,000، بس بعد الـ pilot ولو التشغيل 24/7 مطلوب |
| **الكاميرا:** نجرب الموجودة الأول في المرحلة 0 (webcam اللابتوب أو USB webcam، **مش DroidCam على Wi-Fi مشترك**). لو فشلت، Logitech C920 في المرحلة 0/1 | UVC وما تحتاجش drivers. نصوّر 1280x720 MJPG ونعمل detect على نسخة 640x360. الكاميرا تتحسم قبل المعايرة النهائية. | الموجودة: **0**. C920: **3,999 + 21 شحن**، Amazon EG عن طريق Pricena، 2026-11-14 (noon بـ 5,773.90) | Lenovo 300 FHD بـ 2,499 (2B)، Manhattan 1080p بـ 1,499 (2B)، C270 720p بـ 1,149 (2B، للمسافات القريبة بس). أي كاميرا تتعاير لوحدها، لأن الـ 0.42 اتقاس على صور enrollment. |
| **قارئ RFID:** PN532 13.56 MHz | ده القارئ اللي الـ spec سماه. بيدعم ISO14443A/B وبيقرا NFC الموبايل. | **235**: Makers، متوفر، 2026-11-14 | RC522 بـ 60–75 (Makers)، ينفع للـ prototype بس |
| **متحكم الأطراف:** ESP32 30-pin CP2102 USB-C | للأطراف بس (RFID وbuzzer وLEDs)، ومش للرؤية. بيتكلم مع الجهاز على USB-serial. | **280**: Makers، متوفر، 2026-11-14 | ESP32-S3 N16R8 بـ 525 (Makers). أو Elecrow CrowPanel 7.0 ESP32-S3 بـ 4,200 (Makers، متوفر)، وده شاشة و ESP32 وعلبة في قطعة واحدة بس محتاج LVGL UI |
| **كروت** MIFARE PVC × 14 | استخدام الـ UID لوحده قابل للنسخ (القسم 7، خطر #16) | **10 للكارت = 140**: RAM، 2026-11-14 | المخزون متقطع، وما لقيناش مورّد بالجملة. كروت بـ authenticated sectors أو DESFire: اختيارية، وسعرها ما اتبحثش. |
| **Buzzer** SFM 95 dB | | **25**: RAM | buzzer 5V بـ 8 (RAM) |
| **LEDs** 5 mm متوصلة جاهزة × 3 | أخضر = حاضر، أحمر = مرفوض | **6 للواحدة = 18**: Makers | LED 5 mm أخضر بـ 0.50 (RAM) |
| **علبة** XU-230X150 (230x150x60 mm) | | **345**: RAM | XU-360 بـ 165 (RAM) |
| **الشاشة** (المرحلة 6 بس، بعد قياس تكلفة الـ kiosk) | HDMI، فما بتربطناش بنوع الجهاز | 5 بوصة HDMI 800x480 touch: **2,950**، RAM. **المخزون مش متأكد** (صفحات RAM مش موثوقة)، اتصل وأكّد | 7 بوصة 1024x600: 3,950 (RAM، **مش متوفرة**) + حامل 550. أو CrowPanel بـ 4,200 |
| **عداد كهرباء** (wall plug) للـ benchmark | بيقيس W و kWh (المدى المكتوب 1–3680 W)، والـ plug EU حسب tags الصفحة | **875**: UNI-T UT230B-EU، Makers، "In Stock"، 2026-11-15 | Fruugo Egypt بـ 799 + 619.99 شحن (search snippet، مش متأكد) |

**حاجات مش موصى بيها دلوقتي:**
- **Jetson Orin Nano Super** بـ 40,000 (RAM). الـ GPU مش شغال مع cv2.dnn في OpenCV 5.0، وده كتير على كاميرا واحدة.
- **Pi 5 + AI HAT+ 2** حوالي 28,000. الـ HAT بـ 12,500 وعليه backorder. ومحتاج نغيّر الموديل ونعمل re-enroll.
- **OAK-1** بـ 12,750 و **Pi AI Camera** بـ 7,950. فيهم مخاطرة في تحويل الموديل، وما لقيناش نتائج YuNet/SFace عليهم.
- **Orange Pi 5 / RK3588**: مش موجود عند أي بائع في مصر.
- **Pi 4B 8GB** بـ 10,500 (Makers، متوفر). SFace المنشور عليه 68.82 ms للوش، يعني حوالي 14 embedding في الثانية كحد أقصى.

### 3.2 التكلفة (مجموع أسعار القوائم، مش عروض أسعار)

**الصرف على مراحل:**

| امتى | إيه | المبلغ | التراكمي |
|---|---|---|---|
| الأسبوع 1 | PN532 235 + ESP32 280 + 14 كارت 140 + buzzer 25 + 3 LEDs 18 + عداد كهرباء 875 | **1,573** | 1,573 |
| المرحلة 0/1، بس لو الكاميرا الموجودة فشلت في اختبار #8 | C920 بـ 4,020، أو Lenovo 300 FHD بـ 2,499 | 4,020 / 2,499 | 5,593 / 4,072 |
| الأسبوع 6 (بوابة الـ benchmark) | جهاز M710Q واحد، بعد ما مدة الإرجاع تتأكد | **9,600** | 11,173 (من غير كاميرا جديدة) |
| بعد تركيب الـ RFID | علبة XU-230X150 | **345** | **11,518** |
| المرحلة 6 | شاشة 5 بوصة | 2,950 | 18,488 (مع C920) |

**الإجماليات:**

| السيناريو | الإجمالي (EGP) |
|---|---|
| الحد الأدنى (الكاميرا الموجودة نجحت، من غير شاشة) | **11,518** |
| الأساسي مع C920 | **15,538** |
| الأساسي مع Lenovo 300 FHD | 14,017 |
| الأساسي مع C920 + شاشة 5 بوصة | 18,488 |
| الأساسي مع C920 + شاشة 7 بوصة وحامل (3,950 + 550)، لما ترجع للسوق | 20,038 |
| بديل M720q مكان M710Q (+3,400)، مع C920 | 18,938 |
| بديل N150 (22,871) مكان M710Q، مع C920 | 28,809 |
| للمقارنة: Pi 5 8GB من قطع القوائم (board 15,500 + PSU 1,750 + cooler 550 + case 185 + كاميرا 1,750 أو 4,950) | 19,735–22,935، **قبل** الـ storage والـ RFID |
| سيرفر ثابت اختياري بعدين | +9,600 أو +13,000 |

**حاجات ما اتسعّرتش:** UPS، كابلات Ethernet و HDMI و USB، front panel مطبوع 3D، travel router أو private router لو شبكة الجامعة بتعزل الأجهزة، وسيلة تخزين مشفرة للـ backups (القسم 6، المرحلة 6).

**قرار للفريق:** الـ spec بيقول بس إن الميزانية "أكتر من 10,000". لازم المشرف يأكد إن 11,518–15,538 مقبول قبل ما نطلب الجهاز.

### 3.3 الـ benchmark قبل الشراء، وأرقام النجاح والفشل

**إزاي:** نشغّل `bench_pipeline.py` و`bench_ai.py` من مجلد الـ scratchpad على **وحدة M710Q واحدة** (وحدة عرض من البائع، أو شراء واحدة بشرط إرجاع)، بعد تغييرات المرحلة 1 وتحت Ubuntu LTS. ونخلّص الاختبارات جوه مدة الإرجاع المسجلة.

**قبلها:**
- الـ CPU والذاكرة في السكريبت يتنقلوا من Windows ctypes لـ `perf stat -e cycles`، أو لـ `/proc/<pid>/stat` بعد التحقق بـ duty-cycle check (المبدأ 7).
- **مدخلات الـ benchmark:** السكريبتات النهارده بتستخدم الـ 33 صورة enrollment. لازم تتغير لوشوش صناعية، أو صور عضو فريق إداها موافقة مكتوبة للغرض ده. **ممنوع** gallery الطلاب أو صور الـ enrollment أو `.env` على أي وحدة عرض أو وحدة هترجع.
- نقيس على اللابتوب في المرحلة 1: موديل أو اتنين من الـ passive anti-spoof ONNX المرشحين، وصفحة kiosk على Chromium، بالـ cycles. وبعدين يدخلوا في اختبارات #1 و #5 على الـ M710Q.

**تنبيه:** حدود الـ Pass والـ Fail دي **أهداف مقترحة** يتفق عليها الفريق مع المشرف. أما عمود "المرجع" فمقاس على اللابتوب أو محسوب. والـ CPU كله cycle-based.

| # | الاختبار | Pass | Fail، ونعمل إيه | المرجع |
|---|---|---|---|---|
| 1 | detect 640 + embed على الصورة الكاملة، وش واحد، 15 fps، `cv2.setNumThreads` = 1 و 2، لمدة 10 دقايق. ونسجل work لكل فريم على thread واحد | ≥ 15 fps ثابتة، deadlines فايتة ≤ 1%، CPU ≤ **100% من core** (من 4) | **قاعدة متسجلة مسبقًا:** لو work الفريم على thread واحد أكتر من حوالي 60 ms، نشتغل بـ 2 threads ونعيد فحص الـ CPU مقابل الحد ده. 100–200%: نقلل معدل الـ embedding ونعيد. أكتر من 200% أو أقل من 15 fps: Fail، فنجرب M720q وبعده N150، والـ M710Q يبقى سيرفر | لابتوب 66.5% و46.7 ms work (خلفية مسطحة ووش واحد، best case)، والميزانية 66.7 ms |
| 2 | 6 وشوش في الكادر، بـ pipeline المرحلة 1: **embed لأكبر وش بس وحسب الـ phase** | ≥ 15 fps، والحد الأقصى للـ CPU **يتحدد من قياس نفس الإعداد ده على اللابتوب في المرحلة 1** قبل ما يتستخدم كبوابة | زي #1 | thread واحد، المسار الخفيف بيعمل embed لكل وش: وش تاني واحد نزّل الـ max fps لـ 12.7. 16 thread بـ embed لكل الوشوش: 72.2 ms و603 ms CPU لـ 6 وشوش |
| 2b | نفس الـ 6 وشوش بـ embed لكل وش | **للمعلومة بس، من غير Pass/Fail** | | SFace 30.2 ms للوش على thread واحد، يعني حوالي 181 ms للـ 6 (محسوب)، أكتر من ميزانية الفريم |
| 3 | frames فيها landmarks بس (الـ liveness) | ≤ 50% من core | نراجع عدد الـ threads | 26.4% |
| 4 | IDLE (مفيش محاضرة). **الافتراضي: الكاميرا تتقفل.** لو فضلت مفتوحة، الميزانية تشمل capture و decode بمعدل الكاميرا الحقيقي (من #8) والـ motion gate، ونقلل `CAP_PROP_FPS` في الـ IDLE | الكاميرا مقفولة: ≤ 10% من core و0 SFace calls. الكاميرا مفتوحة: القيمة المقاسة تتسجل، وتبقى ≤ 10% | Fail لو الـ SFace شغال، أو لو الكاميرا المفتوحة عدّت الحد | detection لوحده: 13.9 ms CPU × 2 fps ≈ 2.8% (محسوب). imdecode 2.38 ms × 30 fps مفترضة ≈ 7.1% من core اللابتوب للـ decode لوحده (محسوب). يتقاس على اللابتوب بالكاميرا الحقيقية في المرحلة 1 |
| 5 | Headroom للـ passive anti-spoof model (الموديلات المرشحة من المرحلة 1) وصفحة الـ kiosk | #1 + الموديل + الـ kiosk ≤ 200% من core، وفاضل core كامل على الأقل للـ outbox والـ RFID | M720q | قياسات اللابتوب من المرحلة 1 |
| 6 | Soak لمدة 8 ساعات: RSS و threads و fps و CPU وسرعة الـ clock كل دقيقة | مفيش crash، الـ RSS ما يزيدش أكتر من 50 MB، الـ threads ثابتة، الـ fps ≥ 15 في فترات المحاضرة، ومفيش throttling | ندوّر على leak ونصلح، والجهاز ما يتكررش لحد ما ده يتحل | اللابتوب زاد 13 MB و 2 threads في حوالي 10 دقايق، والمدة دي قصيرة على حكم |
| 7 | الكهرباء بالعداد (UNI-T UT230B): idle والكاميرا مقفولة، idle مع motion gate بس، وفي محاضرة | الأرقام الـ 3 تتسجل في الـ ADR. **للمعلومة بس**، إلا لو المشرف حدد حد بالـ W قبل الاختبار (قرار في القسم 7) | لو فيه حد واتعدّى: نقيس الـ N150 على وحدة حقيقية قبل أي تحويل، لأن كهربته مش معروفة | CNX (مش نفس الأجهزة): Pi 5 idle 3.0–3.6 W، N100 mini PC idle 7.5–10 W. تحت stress (من رد الكاتب في التعليقات): Pi 5 8.8 W، و MINIX Z100 (N100) 17.2–19.8 W |
| 8 | **في المرحلة 0:** الكاميرا الموجودة في القاعة الحقيقية: الـ fps الفعلي لـ MJPG عند 1280x720، والـ latency مع newest-frame grabber، والإضاءة الضعيفة. بأعضاء فريق موافقين، وعلامة خصوصية جنب الكاميرا | ≥ 15 fps فعلية، وعرض الوش عند الباب **≥ 60 px** في كادر 1280 | لو الكاميرا الموجودة فشلت: C920 في المرحلة 0/1. لو الوش أصغر من 60 px: نقرّب الكاميرا أو نعمل pass تاني لـ YuNet على crop | عند 640، وشوش 40 px نزلت لـ 25/31 |
| 9 | إعادة معايرة الـ threshold على مسار 640، **على الكاميرا النهائية**، بصور ناس موافقين بس | leave-one-out 31/31 عند ≥ 60 px مع 0 قبول غلط، والـ threshold الجديد يتوثق. والـ FRR على frames حقيقية: **يُقاس** | نضيف pass تاني للـ landmarks | median cosine 0.9575، أقل قيمة 0.611 |
| 10 | PN532 من ورا الـ front panel | 100 لمسة: 0 ضايعة و0 events مكررة | نغيّر مكان الـ antenna أو نخفف سُمك الـ panel | المدى المنشور لحد 50 mm (Makers)، ومن ورا الـ panel: **يُقاس** |
| 11 | شبكة القاعة: **connectivity probe بس** على endpoint وهمي من غير بيانات، أو سيرفر مؤقت ببيانات صناعية. الـ API الحقيقي والـ MJPEG ما يطلعوش على الـ LAN قبل خروج المرحلة 3 | الجهاز يوصل من غير captive portal ومن غير client isolation | travel router أو private router (ما اتسعّرش) أو كابل | ما اتختبرش |
| 12 | فحص الوحدة الـ renewed أول ما توصل | الـ CPU هو i5-6500T فعلًا، SSD SMART سليم، صوت المروحة مقبول، **وجود TPM يتشيك** (صفحة Intel ARK للمعالج ما فيهاش خانة TPM/PTT، فمش متأكدين)، شروط الضمان والإرجاع مكتوبة ومدة الإرجاع متسجلة | نرجّعها | |
| 13 | إعادة فحص السعر والمخزون بالتليفون قبل الشراء بأسبوع أو أقل | | | الأسعار بتتغير (تقارير TechRadar و BGR عن أزمة DRAM 2025–26، من غير رابط) |
| 14 | نضافة البيانات على وحدة الاختبار | مفيش غير وشوش صناعية أو صور فريق موافق. قبل أي إرجاع: secure wipe للديسك، وتسجيل إنه اتعمل (مين وامتى وإزاي) | ما ترجعش الوحدة من غير wipe متسجل | |

لو الـ Pi 5 رجع في الحسابات: لازم wheel لـ opencv-python 5.0 على aarch64، ونفس الـ benchmark بالظبط، لأن مفيش رقم منشور لـ YuNet أو SFace على Pi 5. التقدير اللي بيقول 23–34 ms للوش مش متأكد منه.

---

## 4. تحسينات استهلاك الموارد

| التغيير | الملف | الأثر المتوقع | الدليل |
|---|---|---|---|
| حالة **IDLE** صريحة: من غير محاضرة مفيش SFace ولا رسم ولا JPEG. **الافتراضي إننا نقفل الكاميرا** ونفتحها على `lecture.opened`. البديل: detect 640 بمعدل 1–2 fps لو فيه مشاهد بس، مع تقليل `CAP_PROP_FPS`. ونعرض "waiting for lecture" | `ai_engine/attend.py:518` (`observe()` بيشتغل قبل الفحص في السطور 369–370) | الكاميرا مقفولة: حوالي 0. مفتوحة: detection حوالي 2.8% من core عند 2 fps (محسوب)، **زائد** capture و decode بمعدل الكاميرا (حوالي 7.1% عند 30 fps مفترضة، محسوب) والـ motion gate. يُقاس بالكاميرا الحقيقية | الديمو 4.97 cores بالـ cycles وهو غالبًا idle |
| حد للـ threads: `OPENBLAS_NUM_THREADS=1` و`OMP_NUM_THREADS=1` قبل `import numpy`، و`cv2.setNumThreads(N)` مع N = 1–2 حسب الـ benchmark. **في module مشترك** (مثلًا `ai_engine/runtime.py`) كل entry point يعمله import الأول (`attend.py` و`enroll.py` و`demo.py` و`liveness_eval` والـ tests)، أو في environment الـ systemd unit | `ai_engine/runtime.py` جديد، ومكانه في `attend.py` قبل السطر 33 (`import cv2`) | CPU للـ detect يقل حوالي 4 مرات. الـ commit ينزل بحصة OpenBLAS بس (حوالي 480 MiB حسب الـ audit)، وحصة cv2 (حوالي 506 MB حسب الـ benchmark) تفضل. يُقاس الاتنين مع بعض على الجهاز | 57.1 مقابل 216.6 ms CPU لكل detect |
| Detect على نسخة 640x360 بـ `INTER_AREA`، الـ landmarks تتضرب × 2، والـ alignCrop والـ SFace على الصورة الكاملة | `ai_engine/detector.py:35` (`setInputSize`) | 61.6 → 12.5 ms على thread واحد | 31/31 عند ≥ 60 px. أقل cosine 0.611، فلازم نعيد الـ threshold |
| **track-then-recognize:** أكبر وش بس، فلتر `MIN_FACE_WIDTH` قبل الـ embed. في SEARCHING و CONFIRMING كل frame. في CHALLENGE الـ frames الأمامية بس، كل تاني أو تالت frame. ومفيش embed في COOLDOWN ولا للمسجلين خلاص. والهوية تتخزن مؤقتًا لكل IoU track لمدة 1–2 ثانية | `attend.py:68`، `tracker.py` | حوالي 80% أقل embedding لو فيه 5 أشخاص (تقدير) | SFace 30.2 ms للوش. `observe` من 36.2 لـ 98.9 ms مع عدد الوشوش |
| حد للـ fps (10–15) بـ limiter زمني، و newest-frame grabber، و MJPG FOURCC، و`CONFIRM_FRAMES` والـ timeouts تبقى بالثواني | `ai_engine/camera.py:26–33` (`open_capture`، و`CAP_DSHOW` في السطر 30) | الـ CPU يمشي مع الـ fps اللي اخترناه مش مع معدل الكاميرا، وتعليمات الـ liveness ترد على الفريم الحالي | من غير حد: 26.2 fps بـ 759%. بحد 15 fps: 411.7%. على جهاز بيعالج حوالي 3 fps بس مع V4L2 queue فيها 4 frames، الـ latency ممكن توصل حوالي 1 ثانية (تقدير الـ audit). الـ latency الحالية على اللابتوب: ما اتقاستش (اختبار #8) |
| Motion gate: absdiff رمادي على 160x90، ولو مفيش حركة detection بس كل نص ثانية (heartbeat 2 fps) | `attend.py` (الـ pipeline module بعد التقسيم) | الباب الفاضي ياخد حوالي 1 ms للفريم بدل 12.5 ms | الـ audit قاس 0.7–1.4 ms |
| البث: **الـ remote stream flag للديمو بس، مقفول افتراضيًا في المنتج**، والـ preview محلي على الـ kiosk. في الديمو: عداد clients في `FrameHub`، و640 px و q70 و ≤ 10 fps و ≤ 3 clients، و`cv2.convertScaleAbs` للـ bars، والداشبورد يحط `img.src=''` لما التاب يتخفى | `attend.py:534`، `ai_engine/stream.py:50` (CORS)، `dashboard/index.html` | 0 encode لو مفيش مشاهد. حوالي 9.39 → 3.42 Mbit/s لكل مشاهد عند 640 q80 15 fps، وأقل من كده عند q70 و10 fps (يُقاس) | الرسم 2.68 ms والـ encode 1.62 ms عند 1280 |
| `GET /sessions/{id}/counts` وweak ETag/304 على `/summary` وselectinload وفلتر `classroom_id`، والـ picker يتحدث كل 30 ثانية بس | `backend/app/api/sessions.py`، `ai_engine/session_monitor.py:52–96` (الـ interval 3.0 في السطر 53)، الداشبورد | 526 → 17 KiB/s. الـ API CPU من 16% لـ 2.7% (tick-based، يتعاد بالـ cycles) | الـ prototype `optapp.py` (من غير SSE) |
| **SSE** `/sessions/{id}/stream` (`attendance.created`، `session.opened/closed`، `roster.changed`). **endpoint async من غير `Depends(get_db)`**، بيقرا من pub/sub جوه الـ process بيتغذى من مسار الكتابة (أو LISTEN/NOTIFY على connection واحدة مخصوصة)، وعليه حد أقصى لعدد الـ streams. ومعاه ETag poll كل 15–30 ثانية كـ fallback | backend endpoint جديد، `ai_engine/lecture.py`، `session_monitor.py`، الداشبورد | عدد الـ requests يمشي مع الأحداث الحقيقية بدل كل 2–3 ثواني. **الأثر يُقاس**. لو اتعمل sync بـ `get_db`، كل stream هيمسك thread و connection من الـ pool طول عمره، والـ 20 connection هيخلصوا عند حوالي 20 board وجهاز | `get_db()` في `backend/app/database/session.py` بيفتح Session لكل request. النهارده 14,400 + لحد 9,600 request لكل جهاز في 8 ساعات (محسوب من الكود) |
| Roster للمسجلين بس: `GET /sessions/{id}/roster` بيرجّع `[{id, student_code}]` مع ETag، في background thread كل 5 دقايق أو على `roster.changed` | `attend.py:347`، `api_client.py` (`student_ids_by_code`) | 505,796 B كل 30 ثانية تبقى 304 واحد لو مفيش تغيير، ومفيش تهنيج للـ loop لحد 5 ثواني | backend audit |
| Keep-alive: connection واحدة لكل thread (`http.client` أو `httpx`) | `api_client.py` (`urllib_transport`) | مفيش handshake لكل poll، ومفيش تراكم TIME_WAIT | 65–79 socket في TIME_WAIT |
| Gallery كـ matrix float32 محسوبة مرة واحدة ومترتبة حسب الطالب + `np.maximum.reduceat` + argpartition للـ top-two | `ai_engine/gallery.py:51–55` (`top_two` و`np.stack`) | 6.27 → 0.133 ms عند 6,000 vector | ai_engine audit (نسخة reduceat الكاملة). الـ 0.096 ms في الـ benchmark لـ matmul+argmax بس |
| DB pool: `pool_size=20, max_overflow=0, pool_pre_ping=True, pool_recycle=1800` | `backend/app/database/session.py` | مفيش churn في الـ connections، والـ throughput ما يقعش مع زيادة الـ clients | 16 client: 430 req و71 connection جديدة |
| Backoff وتحميل المحاضرة في الخلفية: من 2 ثانية بتتضاعف لحد 60 ثانية | `attend.py:509` | من 30 call في 30 frame لـ call واحدة في كل نافذة backoff | `repro_logic.py` |
| Batch sync مع backoff وjitter (3–120 ثانية) | `backend/app/api/attendance.py`، `api_client.py:188` | call واحدة بدل N بعد انقطاع، **الأثر يُقاس** | 7 SQL وحوالي 12.5 ms للـ event الواحد |
| نضافة القاعدة: نشيل `ix_attendance_records_student_id` المكرر، والـ absent query يبدأ من الـ roster بـ NOT EXISTS | migration جديدة، `backend/app/services/attendance.py` | inserts أرخص، والـ query يكبر مع الـ roster مش مع الجامعة كلها | الـ indexes 28 MB من 54 MB |
| حد للذاكرة: `finished_challenges` في eval mode بس، ونمسح الـ events بعد ما الـ outbox يأكدها، وعداد pending شغال | `tracker.py:173`، `api_client.py` | ذاكرة ثابتة (نتأكد في الـ soak) | 239.2 → 252.2 MB في حوالي 10 دقايق |
| Telemetry: ms لكل مرحلة، و fps الفعلي، وطول الـ queue، و`last_frame_age`، وCPU بالـ cycles في `/status` وفي الـ heartbeat، و`--bench` | `attend.py:503`، `stream.py` | كل تحسين يتتأكد منه بالأرقام، والتراجع يبان. والـ CPU دايمًا يتعرض جنب الـ fps | عدادات الـ ticks بتقلل 4–6 مرات |
| Kiosk: نقيس صفحة kiosk على Chromium على اللابتوب في المرحلة 1، وبعدها browser kiosk مقابل native مقابل CrowPanel على الجهاز قبل شراء الشاشة، والشاشة تخفت في الـ idle | المرحلة 1 و 6 | الشاشة ما تبقاش حمل ثابت بين المحاضرات (يُقاس) | ما اتقاسش |

---

## 5. الخواص اللي هتتضاف

### داخل الـ master plan

| الخاصية | في الـ master plan؟ | الأولوية | ليه |
|---|---|---|---|
| Login وأدوار (admin، doctor، device) وRBAC بدل الـ stub. ومعاه session management: tokens قصيرة + refresh + logout/revocation، و login throttling و lockout، وقرار MFA للـ admin | نعم | must | Sec 12 و 13. النهارده أي حد يسجل حضور ويقفل محاضرات |
| فصل أدوار PostgreSQL: migration owner، و app role بـ DML بس، و read-only role للتقارير والـ assistant بعدين | نعم (DB access control) | must | Sec 12 |
| Device registry: مفتاح hashed لكل جهاز، ربط بقاعة، heartbeat، و`device_id` جاي من الـ credential، و**allowlist** للجهاز (POST attendance و batch، قراءة roster وsession قاعته، heartbeat بس)، وإلغاء مفتاح الجهاز | نعم | must | Sec 4.1F و 13. `device_id` مزيف اتقبل، والجهاز بيفتح sessions (`attend.py:456`) |
| صفحة إدارة الأجهزة وحالة الـ sync: online/offline، fps، latency، queue، clock offset، آخر sync، pending events | نعم (4.1E sync status monitoring، 4.1F manage devices) | must | Sec 4.1E و F و 17 |
| محاضرة مفتوحة واحدة لكل قاعة: partial unique index، نشيل الـ close-all، ونتحقق من النافذة الزمنية | نعم | must | Sec 17 (ربط الحضور بالـ session الصح) |
| إصلاح face-swap + re-verification أمامية في الآخر | نعم | must | Sec 4.1B. فيه ثغرة اتعمل لها repro |
| Liveness thresholds متعايرة + APCER/BPCER/ACER لكل نوع هجوم (بعد بوابة الـ consent) | نعم | must | Sec 4.1B و M3 و 17. ولا trial اتسجلت لحد دلوقتي |
| Passive anti-spoof على الـ CHALLENGE frames بس | نعم | should | فيديو متسجل ممكن نظريًا يعدّي حوالي 50% من المرات، لأن الترتيب بتاع لفّتين بس هو العشوائي. ده **مش مقاس** (0 trials متسجلة). نعتمده بس لو تكلفته المقاسة في حدود الجهاز |
| SQLite outbox وcache للـ roster والـ session وbatch sync بنتيجة لكل item | نعم | must | Sec 4.1E و 11 و M6. الـ events في الـ RAM بتضيع |
| حارس الساعة: NTP/chrony، offset من header الـ `Date`، و`device_sent_at`، ورفض التسجيل لو الفرق أكتر من 60 ثانية | نعم (Sec 11: فروق الساعة) | must | الـ skew بيعمل رفض دائم أو يقلب present/late |
| `UNIVERSITY_TZ=Africa/Cairo`، والسيرفر هو اللي يحدد وقت البداية، وexports بـ ISO 8601 | نعم | must | مصر UTC+3 من 24 أبريل لـ 29 أكتوبر 2026، والـ docs بتقول +02:00 |
| RFID: PN532 + ESP32، و`rfid_cards` بـ HMAC للـ UID، وبحث على السيرفر، وassign/replace/revoke، و**سياسة استخدام** (قرار في القسم 7)، والحضور بالكارت عليه علامة في التقارير ويبان للدكتور للمراجعة | نعم | must | Sec 4.1C و M4. الـ UID لوحده قابل للنسخ |
| Audit log (كل التعديلات، وكمان القراءات الحساسة: تصدير التقارير وتاريخ الطالب وقراءة البيانات البيومترية) + corrections بين present و late و absent بس، بسبب إجباري | نعم | must | Sec 4.1D و 12. وحالة "excused" مش جزء من الحالات المعتمدة في Sec 10 (شوف الإضافات المقترحة) |
| Terms و course offerings و doctors و session_roster snapshot | جزئيًا (doctors و schedules موجودين، terms لأ) | must | التقارير القديمة بتتغير (47 → 46) |
| Timetable أسبوعي، وربط المحاضرات بالـ schedules والدكاترة، وauto-open/close، وcancel | نعم (4.1D و 4.1F) | must | المحاضرة اللي محدش يقفلها بتفضل مفتوحة على طول. **ما تتشالش أبدًا** |
| صفحات admin + doctor dashboard محدود بمواده، بتتحدث بـ SSE | نعم | must | Sec 4.1F و G و 14 |
| تقارير PDF و Excel على السيرفر بنسب الحضور، وقايمة الحضور الضعيف (الحد الجامعة تأكده) | نعم | must | Sec 4.1H و 4.1F (statistics) |
| البيانات البيومترية: Face Embeddings table متشفر at rest (أو vectors متشفرة والمفتاح برا القاعدة)، وصفحة admin بس لـ enrollment status و consent و re-enroll و delete، وكل حاجة فيها audit. ومفيش أي دور تاني (doctor أو device أو assistant) يقرا الـ vectors | نعم (4.1A، Sec 9) | must | الـ spec بيطلب إن الـ admins المصرّح ليهم بس يديروا الـ facial data |
| Gallery مشفرة على الجهاز (المفتاح مش على الديسك بشكل مقروء)، وcodes بس على الجهاز، و consent table، وسياسة احتفاظ، وworkflow حذف موثّق بيوصل لكل النسخ | نعم | must | Sec 9 و 12 |
| TLS وbackups مشفرة مع اختبار restore وJSON logs بـ request id و`/health/ready` | نعم | must | Sec 12 و Sec 10 خطوة 11 |
| Enrollment من الكاميرا بفحص جودة وإضافة تدريجية وsync للـ embeddings بتاعة القاعة بس، **جوه session admin متوثّقة بس ومع فحص الـ consent** | نعم | should | 5 من 14 بس مسجلين، وبـ CLI بيعيد بناء الـ gallery كلها |
| تسجيل نسخة الموديل والـ threshold مع كل حضور face | نعم ضمنيًا (4.1D: verification result و audit info) | should | الـ scores تفضل مفهومة بعد إعادة المعايرة |
| تشغيل كـ services: systemd أو NSSM/WinSW، وreconnect للكاميرا، وwatchdog | تشغيلي (بيخدم الاعتمادية، مش feature جديدة) | should | سلك USB مفكوك بيوقف الحضور طول اليوم |
| تحسين الـ import: dedupe و`--update` و`--deactivate-missing` و`--term` و`--dry-run` | نعم (add/edit/deactivate) | should | صف مكرر واحد بيوقع الـ import كله |
| Kiosk touchscreen بيخفت في الـ idle، وبيعرض أقل قدر من البيانات (قرار في القسم 7) | نعم (5.3) | معتمد، بعد ما الأساس يستقر (المرحلة 6) | Sec 5.3 و M8 |
| Multi-face من frame واحد (كاميرا واحدة) | نعم (5.1) | معتمد، بعد الأساس والـ passive liveness (المرحلة 8) | Sec 5.1 و M7 |
| AI assistant بأدوات read-only محددة مسبقًا وlogging، ومن غير SQL حر | نعم (5.2) | معتمد، بعد ما الحضور والتقارير يشتغلوا (المرحلة 8) | Sec 5.2 و M9 |

### إضافات مقترحة على الـ scope (برا الـ master plan)

**ما فيش شغل يبدأ على أي واحدة فيهم قبل موافقة مكتوبة من المشرف متسجلة في جدول القرارات.**

| الإضافة المقترحة | السبب |
|---|---|
| Recognition profile لكل جهاز أو كاميرا (threshold و margin) | يخلي الكاميرات الأرخص آمنة بعد ما تتعاير |
| مشاهدة بعيدة للكاميرا أو snapshot للـ admin | مش موجودة في أي صفحة في Sec 14، وليها أثر على الخصوصية. لو اتوافق عليها: من خلال الـ backend المتوثّق على TLS بس، للـ admin بس، بمعدل منخفض، وعليها audit |
| تحديث software وموديل للأجهزة بـ pull، signed، والنسخة تظهر في الـ heartbeat | الإصلاحات توصل لكل جهاز من غير زيارة |
| تنبيه للدكتور بالحضور الضعيف (من البيانات المسجلة، **مش توقع**) | القايمة نفسها جزء من التقارير، التنبيه هو الإضافة. الحد لازم الجامعة تأكده |
| واجهة عربي/إنجليزي | strings بس |
| حالة "excused" في الـ corrections | تغيير في قواعد الحضور (Sec 10 بيعرّف Present/Late/Absent)، فمحتاج تأكيد من الجامعة. لحد ده، الـ corrections بين present و late و absent بس، والسبب يتسجل |

---

## 6. المراحل

### الفريق

**عدد الفريق مش معروف.** الخطة متكتبة على 5 أدوار (P1 لـ P5) كافتراض، ولازم الفريق أو المشرف يأكد العدد وعدد الساعات المتاحة لكل واحد في الأسبوع. لو العدد مختلف، الأدوار تتوزع تاني والجدول يتعاد حسابه من مجموع الـ person-weeks تحت.

| الدور | المسؤولية | فرق الـ spec |
|---|---|---|
| **P1** | AI pipeline، والـ edge client (offline، sync client، SSE)، والـ port لـ Linux | A + جزء من F |
| **P2** | Liveness والمقاييس والتقييم، واختبارات الأمان | B |
| **P3** | Embedded/RFID وجهاز الـ edge والـ kiosk hardware والتشغيل و TLS | C |
| **P4** | Backend والـ sync على السيرفر | D |
| **P5** | Frontend والتوثيق والديمو، والـ time zone والـ exports | E + G |

- **مسؤول الاختبار بيتغير كل أسبوع:** بيشغّل الـ smoke test والـ soak.
- **اصطلاح الـ effort (تقديري، مش قياس):** S حوالي 1–3 أيام (بنحسبه 0.5 person-week)، M حوالي 1–2 أسبوع (1.5)، L أكتر من أسبوعين (3). الـ person-week هنا = أسبوع شغل كامل، واعتبرناه 40 ساعة كاصطلاح. لو الشخص بيدي h ساعة في الأسبوع، كل مدة تتضرب في 40/h.

### الحمل لكل شخص (person-weeks بالاصطلاح ده)

| المرحلة (الأسابيع) | P1 | P2 | P3 | P4 | P5 | السعة لكل شخص |
|---|---|---|---|---|---|---|
| 0 (1–2) | 2.0 | 1.5 | 1.5 | 1.0 | 2.0 | 2 |
| 1 (3–5) | 3.0 | 3.0 | 2.0 | 3.0 | 1.5 | 3 |
| 2 (6–7) | 2.0 | 0.5 | 2.0 | (في المرحلة 3) | 0.5 | 2 |
| 3 (6–10؛ P1 و P3 من 8) | 3.0 | 3.0 | 2.5 | 5.0 | 2.5 | 3 لـ P1 و P3، و 5 للباقي |
| 4 (11–15) | 4.5 | 3.75 | 3.0 | 5.0 (منها 1.5 بداية الـ timetable) | 3.75 | 5 |
| 5 + 6 (16–20) | 4.0 | 3.0 | 4.75 | 4.5 | 3.5 | 5 |
| 7 (21–23) | حوالي 1.6 لكل واحد | | | | | 3 |
| **المجموع** | **حوالي 20** | **حوالي 16** | **حوالي 17** | **حوالي 20** | **حوالي 15** | **حوالي 89 person-week** |

المرحلة 8 (الـ advanced scope المعتمد) مش داخلة في المجموع: multi-face L (P1 + P2)، و assistant L (P4 + P5).

### الجدول الزمني

المدة الحرجة حوالي **23 أسبوع** بدوام كامل و 5 أشخاص، ومحسوبة من الحمل لكل شخص فوق. الحمل الأكبر على P4 و P1 (حوالي 20 person-week لكل واحد). لو الساعات أقل من دوام كامل، المدة تكبر بنفس النسبة.

| المرحلة | الأسابيع | المدة |
|---|---|---|
| 0: شبكة الأمان والـ consent | 1–2 | 2 |
| 1: Pipeline خفيف وقراءات سيرفر رخيصة | 3–5 | 3 |
| 2: بوابة الهاردوير | 6–7 | 2 |
| 3: الثقة والصحة متعددة القاعات (P4 من 6، و P1 و P3 من 8) | 6–10 | 5 |
| 4: Offline + RFID | 11–15 | 5 |
| 5: Dashboards وتقارير وenrollment (P5 من 11، و P4 و P1 و P2 من 16) | 11–20 | 10 |
| 6: Kiosk وتشغيل | 16–20 | 5 |
| 7: تكامل و pilot وتقرير نهائي | 21–23 | 3 |
| 8: الـ advanced scope المعتمد (multi-face، assistant) | بعد 23، بعد ما الأساس يستقر | |

**الـ deadline مش معروف.** لو الوقت مش كفاية، **مفيش حاجة تتشال من غير موافقة المشرف المكتوبة**، وكل حذف يتسجل كصف في جدول القرارات. المرشحين للتأجيل (اقتراح بس): أي إضافة مقترحة لسه ما اتوافقش عليها، وبعدين تحسينات التلميع (front panel مطبوع 3D، خفوت الـ kiosk، flags الـ import الزيادة). أما auth و offline و RFID وتقييم الـ liveness والـ timetable وربط المحاضرات بالـ schedules وإدارة الأجهزة وحالة الـ sync وحارس الساعة والـ consent والبيانات البيومترية، فما يتشالوش أبدًا.

---

### المرحلة 0: شبكة الأمان والـ consent (الأسابيع 1–2)

**الهدف:** المشروع يدخل Git من غير بيانات شخصية، والديمو يبقى محمي، والـ bugs الاتنين يتصلحوا، والقياس يبقى جاهز، وبوابة الـ consent تتحط.

| المهمة | المسؤول | الجهد |
|---|---|---|
| نبدّل مصفوفة `DEMO` في `dashboard/index.html` (السطور 215–221) بأسماء صناعية، بعدين `git init` وremote private وقواعد branches/PR، ونتأكد إن `.env` والـ gallery و`enrollment/` والـ CSVs مش متتبعين | P5 | S |
| Smoke test مدته 10 دقايق (Start Demo، بدء محاضرة، تسجيل بوش عضو فريق موافق، summary، Stop) كشرط merge، وtag `demo-stable-0`، وقاعدة config flags | P5 | S |
| تقسيم `attend.py` لـ capture و pipeline و lecture control و HUD/stream، **من غير تغيير في السلوك**، ونتأكد بالـ 52 test والـ smoke | P1 | M |
| إصلاح الـ retry storm (`attend.py:509`): backoff من 2 لـ 60 ثانية وتحميل في الخلفية | P1 | S |
| إصلاح ثغرة face-swap (`tracker.py:153`): الوش الأمامي غير المعروف يفشّل الـ challenge بعد k frames، ونضيف re-verification أمامية في الآخر، و`repro_logic.py` يتحول test في `tests/test_tracker.py` | P2 | S |
| Telemetry لكل مرحلة، و`--bench`، وhelper للـ CPU بالـ cycles، ونسجل الـ baseline | P2 | S |
| **بوابة الـ consent:** نبدأ إجراءات الـ consent والموافقة المؤسسية، ونكتب **سياسة الاحتفاظ** (القسم 7)، ونحط علامة خصوصية جنب الكاميرا، ونسأل الشؤون القانونية لو قانون حماية البيانات الشخصية المصري (القانون 151 لسنة 2020، المعلومة من خطة مرشحة ومن غير رابط) بينطبق | P2 + المشرف | S |
| **الـ 5 طلاب المسجلين:** ناخد منهم consent مكتوب، أو نمسح صورهم الـ 33 والـ embeddings بتاعتهم، ونسجل اللي اتعمل | P2 + المشرف | (جوه المهمة اللي فوق) |
| جدول consent (student، purpose، date، version، withdrawal) بـ migration | P4 | S |
| الـ tests على PostgreSQL من خلال `TEST_DATABASE_URL`، و`core/config.py` يستخدم مسار `env_file` مطلق ويرفض SQLite في production | P4 | S |
| نطلب قطع RFID وعداد الكهرباء (1,573 جنيه) ونجهز الـ toolchain بتاع ESP32 | P3 | S |
| **اختبار #8** بالكاميرا الموجودة في القاعة (webcam اللابتوب أو USB webcam، مش DroidCam على Wi-Fi مشترك)، بأعضاء فريق موافقين: عرض الوش عند الباب والإضاءة والـ fps الفعلي. ونشوف الشبكة (isolation أو captive portal) بـ probe من غير بيانات | P3 | S |
| لو الكاميرا الموجودة فشلت: نشتري C920 (أو Lenovo 300 FHD) ونعيد #8، عشان المعايرة النهائية تبقى على الكاميرا النهائية | P3 | S |
| ADR لاختيار stack الـ frontend (React+TS زي ما الـ spec بيقترح، أو vanilla مع تبرير) | P5 | S |
| تحديث الـ README: حالة الـ milestones، 59 test، `LIVENESS_CENTER_RATIO` = 0.15، و UTC+3 في الصيف | P5 | S |

**شروط الخروج:**
- أول commit ما فيهوش `.env` ولا gallery ولا صور ولا CSVs ولا أسماء حقيقية.
- الـ 59 test بتاعة الـ backend بتعدّي على SQLite و PostgreSQL 17، والـ 52 test بتاعة الـ ai_engine بتعدّي.
- الـ test بتاع face-swap بيفشل مع الـ tracker القديم وبيعدّي مع الجديد.
- لو تحميل المحاضرة فشل، بيحصل call واحدة بس لكل نافذة backoff.
- `/status` بيعرض ms لكل مرحلة والـ fps الفعلي والـ CPU بالـ cycles جنب بعض.
- **الـ baseline متسجل:** عملية الديمو unthrottled حوالي 4.97 cores بالـ cycles (المدى 2.2–5.7)، ومعاه الـ fps الفعلي. ولوحده: الـ bench loop عند 15 fps = 411.7% / 439.2%.
- سياسة الاحتفاظ مكتوبة والمشرف وافق على المسودة. وحالة الـ 5 طلاب اتحسمت (consent أو حذف متسجل).
- حالة بوابة الـ consent متوثقة: إيه المسموح دلوقتي (اختبارات الفريق الموافق؟) وإيه المستني الموافقة المؤسسية.
- الكاميرا اتحسمت (الموجودة عدّت #8، أو البديلة اتطلبت).
- الـ smoke test بيعدّي من `demo-stable-0`.

### المرحلة 1: Pipeline خفيف وقراءات رخيصة من السيرفر (الأسابيع 3–5)

**الهدف:** عملية الكاميرا تنزل لأقل من core في المحاضرة، وقريب من الصفر بين المحاضرات. والسيرفر يبعت بس اللي اتغير. ونقيس كل حاجة محتاجينها قبل الشراء.

| المهمة | المسؤول | الجهد |
|---|---|---|
| Thread caps في `ai_engine/runtime.py` المشترك، وحالة IDLE (الكاميرا تتقفل افتراضيًا)، وdetect 640، وmotion gate | P1 | M |
| Embedding حسب الـ phase (أكبر وش بس)، وnewest-frame grabber و MJPG وحد 10–15 fps، والقواعد بالثواني | P1 | M |
| Gallery matrix بـ reduceat، والـ roster في الخلفية (على endpoint بتاع P4) | P4 | S |
| `/counts`، وETag/304، و`/sessions/{id}/roster`، وselectinload، وفلتر `classroom_id`، وpool sizing | P4 | M |
| Validation: الـ ids من 1 لـ 2147483647، و`skip` ليه حد، والـ score من -1 لـ 1 ومن غير NaN، و`event_id` إجباري لـ face و rfid، و DataError يرجّع 422 | P4 | S |
| إعادة قياس `bench_load.py` و`bench_opt.py` بـ `QueryProcessCycleTime` (نفس helper بتاع `bench_pipeline.py`) | P4 | S |
| بث بس لو فيه مشاهد في وضع الديمو (عداد clients، 640 و q70 و ≤ 10 fps و ≤ 3 clients)، والـ remote stream flag مقفول افتراضيًا | P5 | S |
| الداشبورد: polling واعي بالـ ETag، والقاعة المختارة بس، والـ picker كل 30 ثانية، ووقفة لما التاب يتخفى | P5 | S |
| تغيير مدخلات الـ benchmarks لوشوش صناعية أو صور فريق موافق | P2 | S |
| إعادة قياس `MATCH_COSINE` ونسب الـ liveness على مسار 640. الـ leave-one-out على الـ 31 صورة بس لو الـ 5 طلاب وافقوا، وإلا على صور فريق موافق | P2 | S |
| **Liveness pilot بأعضاء الفريق الموافقين بس:** trials لكل نوع (genuine و print و screen و video) بـ `attend.py --eval` و `liveness_eval.py`. النتايج داخلية، **مش APCER رسمي** | P2 | M |
| Shortlist لـ 1–2 passive anti-spoof ONNX (الـ licence والحجم) | P2 | S |
| قياس الموديلات المرشحة وصفحة kiosk على Chromium على اللابتوب بالـ cycles | P3 | S |
| **زمن الطابور على الباب:** median و p90 لزمن تسجيل الطالب الواحد بالكاميرا الحقيقية مع متطوعين موافقين، وحساب زمن الطابور لأكبر مادة حقيقية | P3 | S |
| قياس الـ IDLE على اللابتوب بالكاميرا الحقيقية (مش صور ثابتة)، في الحالتين: الكاميرا مقفولة ومفتوحة | P3 | S |
| تشغيل ESP32 + PN532: قراءة UID، و debounce، و buzzer و LED | P3 | S |
| Soak لمدة 8 ساعات على اللابتوب، و`bench_load.py` يبقى regression script | مسؤول الاختبار (P5 الأسبوع ده) | S |

**شروط الخروج** (الأرقام أهداف مقترحة، والـ CPU بالـ cycles على اللابتوب):
- IDLE والكاميرا مقفولة: ≤ 10% من core، و0 SFace calls. والقيمة والكاميرا مفتوحة متسجلة.
- محاضرة بوش واحد عند 15 fps: ≤ 100% من core (الـ prototype كان 66.5% بخلفية مسطحة، best case).
- 6 وشوش بـ pipeline المرحلة 1: القيمة المقاسة متسجلة، وهي اللي هتحدد حد اختبار #2.
- 0 JPEG encode لو مفيش مشاهدين.
- `bench_load` على 10 قاعات + 5 boards: ≤ 30 KiB/s. والـ API CPU متقاس بالـ cycles، وحده الأقصى يتحدد بعد القياس ده (مش من رقم الـ ticks).
- `/sessions?limit=50`: ≤ 3 SQL. والمدخلات الغلط ترجّع 422 مش 500.
- leave-one-out 31/31 و0 قبول غلط مع الـ threshold الجديد.
- **test بـ fake transport بيعمل block** يثبت إن الـ frame loop عمره ما بيستنى الشبكة.
- نتايج الـ liveness pilot متسجلة ومعاها عدد الـ trials، ومكتوب عليها إنها pilot داخلي.
- تكلفة الموديلات المرشحة وصفحة الـ kiosk على اللابتوب متسجلة.
- **زمن الطابور:** أكبر مادة تخلص في أقل من X دقيقة، و X يتفق عليها مع المشرف. للمرجع، الحد الأعلى المحسوب من الكود: `CONFIRM_FRAMES`=3، و`LIVENESS_TIMEOUT_SECONDS`=6.0، و`cooldown_seconds`=1.5، يعني حوالي 7.5 ثانية للطالب، و220 × 7.5 ثانية ≈ 27.5 دقيقة. ده أطول من قاعدة الـ 15 دقيقة (placeholder). لو فشل: نقرر بدري بين RFID كحارة موازية، أو timing أقصر للـ challenge، أو حساب التأخير من وقت دخول الطابور.
- tag `demo-stable-1`.

### المرحلة 2: بوابة الهاردوير (الأسابيع 6–7)

**الهدف:** نختار جهاز القاعة بقياسات على وحدة حقيقية، ونشتري kit واحد بس، من غير ما بيانات أي طالب تخرج.

| المهمة | المسؤول | الجهد |
|---|---|---|
| نأكد ونسجل مدة الإرجاع والضمان، وبعدين نشتري M710Q واحد (9,600)، ونعمل فحص #12 (الـ CPU و SMART والمروحة و TPM والضمان) | P3 | S |
| نقل `bench_pipeline.py` و`bench_ai.py` لـ Linux (`perf stat` أو `/proc` مع duty-cycle check) | P2 | S |
| **Port للـ ai_engine على Ubuntu:** V4L2 backend و MJPG FOURCC، والمسارات، وتشغيل الـ 52 test على Linux في CI، وسكريبت تشغيل cross-platform، ومسودة systemd unit. وطريق Windows على اللابتوب يفضل شغال كاحتياطي للديمو | P1 | M |
| تشغيل اختبارات القسم 3.3: #1 و#2 و#3 و#4 و#5 (مبدئي، بالموديلات المرشحة) و#6، وقياس الكهرباء (#7) | P3 + P1 | M |
| اختبار #11: connectivity probe بس، و#14: نضافة البيانات | P3 | S |
| ADR فيه جدول مقاس (M710Q مقابل M720q و N150 و Pi 5) وأسعار متراجعة، ويشرح **ليه الجهاز مش أكبر من اللازم** | P5 | S |
| لو فشل: الـ M710Q يبقى سيرفر، ونعمل benchmark لـ M720q وبعده N150 قبل أي شراء تاني. ولو الوحدة هترجع: secure wipe متسجل قبلها | P3 | (جوه المهام اللي فوق) |

**شروط الخروج:**
- اختبارات #1 و#2 و#3 و#4 و#6 عدّت على الوحدة نفسها، و#5 المبدئي متسجل، والأرقام كلها في الـ ADR.
- قيم الكهرباء التلاتة متسجلة (للمعلومة، إلا لو المشرف حدد حد).
- `attend.py --follow` شغال على الـ M710Q تحت Ubuntu وبيعدّي الـ smoke test، والـ 52 test بتعدّي على Linux في CI.
- الاختبارات خلصت جوه مدة الإرجاع المسجلة.
- مفيش صور طلاب ولا gallery ولا `.env` اتحطوا على الوحدة، ولو اترجعت فيه سجل wipe.
- kit واحد بس اتشرى، ومفيش شراء لأكتر من قاعة.

### المرحلة 3: الثقة والصحة لأكتر من قاعة (الأسابيع 6–10)

**الهدف:** السيستم يبقى آمن إنه يطلع على الـ LAN. **ولحد ما شروط الخروج دي تعدّي، مفيش API حقيقي ولا stream على الـ LAN.**

| المهمة | المسؤول | الجهد |
|---|---|---|
| Auth MVP: جدول users (admin و doctor)، و argon2id، و access tokens قصيرة + refresh + logout/revocation، و`require_role` بدل الـ stub | P4 | M |
| Login throttling و lockout | P4 | S |
| جدول devices: مفاتيح hashed مربوطة بقاعة، و`POST /devices/heartbeat`، و`GET /devices/me/current-session`، وإلغاء المفتاح. ومعاه **allowlist مكتوبة**: POST attendance و batch، وقراءة roster و session قاعته، و heartbeat بس. وإنشاء الـ sessions يتشال من الجهاز (`attend.py:456`) | P4 | M |
| Partial unique index لمحاضرة مفتوحة واحدة لكل قاعة، وتحقق من النافذة (≤ 8 ساعات)، والسيرفر يحدد وقت البداية | P4 | S |
| نشيل الـ close-all من الداشبورد (`index.html:490–495`) | P5 | S |
| `audit_log` في نفس الـ transaction (التعديلات + تصدير التقارير + قراءة البيانات البيومترية)، و`session_roster` snapshot، و Authorization إجباري على كل الـ mutations (يقفل CSRF)، ونشيل الـ index المكرر | P4 | M |
| JSON logs بـ request id، و`/health/ready` | P3 | S |
| فصل أدوار PostgreSQL (migration owner، app role بـ DML بس، read-only role) | P3 | S |
| `UNIVERSITY_TZ=Africa/Cairo`، و exports بـ ISO 8601 من السيرفر | P5 | S |
| SSE async من غير `get_db`، بـ pub/sub جوه الـ process، وحد أقصى للـ streams، مع ETag poll كـ fallback، والجهاز والداشبورد يشتركوا فيه | P1 | M |
| الـ edge client: مفتاح الجهاز، و HTTPS persistent، و offset من header الـ `Date`، و`device_sent_at`، ورفض لو الفرق أكتر من 60 ثانية. ومفتاح الـ gallery يتجاب من السيرفر بعد device auth ويفضل في الذاكرة بس | P1 | M |
| chrony، و ACLs على `.env` والـ backups، و full-disk encryption (LUKS) والمفتاح sealed على الـ TPM لو الـ M710Q فيه TPM (اتشيك في #12) | P3 | S |
| قفل الـ stream: الـ remote stream flag مقفول افتراضيًا، token لكل boot، و CORS للـ origin بتاع الداشبورد بس، و ≤ 3 clients، ومن غير أسماء في `/status` | P3 | S |
| TLS reverse proxy (Caddy) بعد الـ auth بس | P3 | S |
| صفحة login وboard محدود بالقاعة | P5 | M |
| Security tests: route enumeration (401 من غير token و403 للدور الغلط)، و forged `device_id`، و CSRF، و multi-room، ومفتاح جهاز بياخد 403 على إنشاء session وعلى الـ endpoints البيومترية، و token بعد logout بيترفض، و throttling | P2 | M |
| **Trials الـ liveness الرسمية** على الكاميرا النهائية، 20–30 trial أو أكتر لكل نوع بأكتر من شخص وفي إضاءة القاعة، بس لما بوابة الـ consent تفتح. ونطلع APCER لكل هجوم و BPCER و ACER. لو البوابة ما فتحتش لحد تاريخ احتياطي يتفق عليه مع المشرف، ننشر نتايج الـ pilot ومكتوب عليها بوضوح إنها pilot | P2 | M |

**شروط الخروج:**
- 100% من الـ mutating routes بترجّع 401 أو 403 حسب الحالة، ومفتاح جهاز في قاعة A ما يسجلش في قاعة B.
- مفتاح الجهاز بياخد 403 على إنشاء session وعلى أي endpoint بيومتري.
- `device_id` اللي في الـ body ما بيتاخدش بيه، والقيمة بتيجي من الـ credential.
- token بعد logout أو revocation بيترفض، والـ login throttling شغال.
- الـ app role في PostgreSQL ما يقدرش يعمل DDL.
- تصدير التقارير بيكتب entry في الـ audit.
- فتح محاضرة في B ما بيقفلش A، ومحاضرة تانية مفتوحة في نفس القاعة بتترفض.
- الـ gallery ما تتقريش من غير المفتاح، والمفتاح مش متخزن على الديسك بشكل مقروء.
- جهاز ساعته فرقها أكتر من 60 ثانية بيرفض يسجل ويقول السبب.
- **SSE:** 30 client SSE في نفس الوقت + `bench_load`، من غير pool timeouts ومن غير تراجع في latency بتاع `POST /attendance`.
- كل الـ LAN traffic على TLS، والـ remote stream مقفول افتراضيًا (ولو اتوافق عليه بعدين، بيعدّي من الـ backend المتوثّق بس).
- الـ summary بتاع محاضرة مقفولة ما بيتغيرش بعد unenroll.
- tag `demo-stable-2`.

### المرحلة 4: Offline + RFID (الأسابيع 11–15)

**الهدف:** ولا event يضيع، والكارت يشتغل كبديل بسياسة واضحة، والـ ESP32 للأطراف بس.

| المهمة | المسؤول | الجهد |
|---|---|---|
| SQLite WAL outbox: نكتب قبل ما نبعت، ونمسح بعد created أو already_recorded أو 4xx نهائي، مع backoff وjitter، و batch، و flush على SIGTERM. و Stop Demo يعمل soft stop قبل `/F` | P1 | L |
| Cache على الديسك للـ roster والـ session، عشان الجهاز يقوم والسيرفر واقع | P1 | M |
| `POST /attendance/batch` (لحد حوالي 500، savepoint لكل item)، و`last_sync_at` و`pending_count` لكل جهاز | P4 | M |
| `rfid_cards` (HMAC للـ UID، وكارت active واحد لكل طالب)، و`POST /attendance/rfid`، و assign/replace/revoke، وسياسة التعارض: الأقدم يكسب. وتطبيق سياسة استخدام الـ RFID اللي اتقررت (rate check لكل جهاز أو session، وعلامة على الحضور بالكارت في التقارير) | P4 | M |
| Auto-close للـ sessions عند `scheduled_end` + مهلة | P4 | S |
| بداية terms و course_offerings و timetable (في الأسابيع الفاضية 14–15) | P4 | (جزء من L في المرحلة 5) |
| Firmware للـ ESP32: protocol serial مُأطّر (seq + checksum) وqueue محلية، وbridge للـ outbox، وتركيب في العلبة، واختبار #10 | P3 | M |
| Reconnect للكاميرا (1–30 ثانية)، و watchdog على `last_frame_age`، و systemd `Restart=always` و `WatchdogSec` | P3 | M |
| دمج الـ passive model على الـ CHALLENGE frames، ونطلع APCER/BPCER/ACER لـ challenge لوحده و passive لوحده والاتنين مع بعض | P2 | L |
| Fault injection: نقطع الشبكة، ونوقف السيرفر 30 دقيقة، ونقطع كهرباء الجهاز، ونعيد إرسال مكررات | P2 + P5 | M |
| صفحات admin (بداية) | P5 | L |

**شروط الخروج:**
- بعد الانقطاع وقطع الكهرباء: 0 events ضايعة و0 مكررة، ونتيجة لكل item، والـ recovery time مقاس.
- الكارت الملغي بيترفض مع LED أحمر وentry في الـ audit، والكارت البديل بيشتغل على طول.
- سياسة استخدام الـ RFID متطبقة، والحضور بالكارت بيبان بعلامة في التقارير.
- الـ UIDs الخام ما بتظهرش في أي response.
- الـ passive model يتعتمد بس لو اختبار #5 عدّى على الجهاز.
- **هدف مقترح يتفق عليه مع المشرف:** worst-attack APCER ≤ 10% و BPCER ≤ 10%. ولو ما اتحققش، الأرقام المقاسة تتنشر زي ما هي، ومنقولش إن الـ liveness "آمن".
- tag `demo-stable-3`.

### المرحلة 5: Dashboards وتقارير وenrollment (الأسابيع 11–20)

**الهدف:** منتجات الـ admin والدكتور فوق API موثوق.

| المهمة | المسؤول | الجهد |
|---|---|---|
| صفحات admin: students و doctors و courses و enrollments و classrooms و sessions و devices (مع حالة الـ sync) و RFID و users و audit و settings (من ضمنها قاعدة التأخير) | P5 | L (بدأت في المرحلة 4) |
| صفحة "Biometric data" للـ admin بس: enrollment status و consent و re-enroll و delete، وكل حاجة فيها audit | P5 | S |
| Doctor dashboard محدود بالـ offerings بتاعته | P5 | M |
| Tests لصحة التقارير وحدود الدكتور و E2E للـ UI | P5 + مسؤول الاختبار | M |
| terms و course_offerings و doctors و timetable أسبوعي وربط المحاضرات بالـ schedules و cancel (الباقي من اللي بدأ في المرحلة 4) | P4 | L |
| حدود الدكتور على الـ backend (scoping على كل endpoint) | P4 | M |
| Face Embeddings table متشفر at rest، و API بيومتري للـ admin بس، و workflow حذف بيمسح من السيرفر ومن cache الأجهزة ويعيد sync للـ galleries ويكتب audit ويطلّع نتيجة يتتأكد منها | P4 | M |
| Corrections: الدكتور بتاع الـ offering أو الـ admin، بين present و late و absent بس، بسبب إجباري، ومهلة زمنية، و audit فيه before و after | P1 | M |
| Enrollment من الكاميرا جوه session admin متوثّقة بس، مع فحص الـ consent، وفحص جودة، وإضافة وحذف تدريجي، وsync للـ embeddings بتاعة القاعة بس. والجهاز لوحده عمره ما بيبقى عنده صلاحية enrollment | P1 | M |
| تسجيل نسخة الموديل والـ threshold مع كل حضور | P1 | S |
| تحسين الـ import scripts | P1 | S |
| تقارير xlsx و PDF لكل session و offering و طالب بنسب الحضور وقايمة الحضور الضعيف، من الـ snapshot، مع cache وصلاحيات و audit للتصدير | P2 | M |
| FAR و FRR و precision و recall و latency على frames الكاميرا لكل الطلاب الموافقين في إضاءتين على الأقل، ومقارنة SFace بموديل بديل | P2 | M |

**شروط الخروج:**
- token دكتور بياخد 403 على offering مش بتاعه.
- التقارير مطابقة للـ SQL وما بتتغيرش بعد add/drop.
- correction من غير سبب بيترفض، وأي status برا present و late و absent بيترفض.
- طالب متسجل من الكاميرا بيتعرف عليه من غير restart، و enrollment من غير consent بيترفض.
- حذف بيانات طالب بيختفي من السيرفر ومن cache الجهاز، ومعاه entry في الـ audit.
- مفيش دور غير الـ admin يقدر يقرا الـ vectors.
- FAR و FRR منشورين ومعاهم حجم العينة.

### المرحلة 6: Kiosk وتشغيل (الأسابيع 16–20)

| المهمة | المسؤول | الجهد |
|---|---|---|
| قياس تكلفة الـ kiosk (browser kiosk مقابل native مقابل CrowPanel) على الجهاز، وبعدها نشتري الشاشة | P3 | M |
| شاشات Sec 14: welcome و camera و recognition و RFID و unknown و offline و sync و error، وإعدادات بـ PIN، وخفوت في الـ idle. **بأقل قدر من البيانات** حسب القرار في القسم 7 (مثلًا الاسم الأول أو الحروف الأولى + علامة صح)، ومن غير أسماء على الجهاز إلا لو الشاشة محتاجاها | P3 + P5 | M |
| الـ API و Postgres كـ services (NSSM/WinSW على اللابتوب)، و logs بتلف، و Stop في `demo.py` يقفل بس الـ sessions اللي هو فتحها | P3 | S |
| `pg_dump` مشفر كل ليلة على **جهاز تحت سيطرة الجامعة أو وسيلة تخزين مشفرة يحتفظ بيها المشرف، مش جهاز شخصي**. نحدد مين ماسك مفتاح التشفير وفين نسخته الاحتياطية. الـ rotation (7 يومي و 4 أسبوعي و 6 شهري) لازم تتوافق مع سياسة الاحتفاظ، يعني البيانات المحذوفة ممكن تفضل في الـ backups لحد حوالي 6 شهور إلا لو استخدمنا crypto-shredding. و restore test كل شهر | P3 (P4 يراجع) | S |
| Front panel للكاميرا والشاشة والـ antenna (ما اتسعّرش) | P3 | M |

**شروط الخروج:**
- تكلفة الـ kiosk مقاسة، والمجموع في حدود #5.
- الـ kiosk بيعرض حالة الـ offline صح وقت الـ fault tests، وبيعرض البيانات اللي اتقررت بس.
- مكان الـ backup ومين ماسك المفتاح متوثقين، والـ restore بيطابق عدد الصفوف.
- بعد reboot للجهازين، الحضور بيرجع من غير أي تدخل.

### المرحلة 7: تكامل و pilot وتقرير نهائي (الأسابيع 21–23)

| المهمة | المسؤول | الجهد |
|---|---|---|
| سيناريو E2E: timetable، ووش، ومحاولة spoof مرفوضة، و RFID، وقطع شبكة و re-sync، وتقرير دكتور | مسؤول الاختبار | M |
| Soak لمدة 8 ساعات على الجهاز مع قياس الكهرباء | P3 | S |
| Security tests: من غير auth، ودور غلط، و spoof للجهاز، و CSRF، و stream، و ACLs، و TLS، و token revocation، و throttling، وأدوار القاعدة، و audit القراءات، و**جهاز مسروق** (نلغي مفتاحه ونتأكد إن الـ gallery بتاعته ما بقتش تتقري ولا بتتحدث) | P2 + P4 | M |
| Pilot في قاعة حقيقية بطلاب موافقين، وعلامة الخصوصية جنب الكاميرا | الكل | M |
| إعدام مواد هجمات الـ liveness (صور مطبوعة وفيديوهات موبايل للمشاركين) بعد التقييم، وتسجيل إنه اتعمل | P2 | S |
| التقرير النهائي (مقاس بس، ومعاه الطريقة والجهاز وحجم العينة)، و ADRs، و BOM بأسعار متراجعة، و runbook | P5 | M |
| بروفة الديمو مع احتياطي: اللابتوب لوحده وكاميرا زيادة | P5 | S |

**شروط الخروج:**
- الـ E2E عدّى 3 مرات ورا بعض على الهاردوير النهائي.
- الـ soak: مفيش crash، و0 events ضايعة، والذاكرة ثابتة.
- اختبار الجهاز المسروق عدّى.
- مواد الهجمات اتعدمت ومتسجلة.
- كل الـ must اتعمل، والباقي مكتوب في الـ README، وأي حذف معاه موافقة المشرف المكتوبة.

### المرحلة 8: الـ advanced scope المعتمد (بعد ما الأساس يستقر)

| المهمة | المسؤول | الجهد |
|---|---|---|
| Multi-face بـ per-identity tracks (بعد الـ passive liveness)، Sec 5.1 | P1 + P2 | L |
| Assistant بأدوات read-only و RBAC و logging، ومن غير SQL حر، على الـ read-only DB role، Sec 5.2 | P4 + P5 | L |

أي إضافة مقترحة (زي remote update) تدخل هنا بس لو المشرف وافق عليها كتابة.

**شرط الخروج:** مفيش أي تراجع في FAR أو FRR أو APCER، وأي خاصية جديدة معاها tests وتكلفتها مقاسة.

---

## 7. المخاطر، والقرارات اللي محتاجة الفريق

### المخاطر

1. **مفيش benchmark منشور** لـ YuNet/SFace على i5-6500T أو N100/N150 أو Pi 5، والـ 66.5% اتقاسوا على Ryzen بـ boost وبخلفية مسطحة ووش واحد. الـ pipeline الخفيف بيعتمد على سرعة core واحد، وفرق السرعة لكل core بين Zen 3+ و Skylake بـ 2.5–3.1 GHz ما اتقاسش. عشان كده بنشتري وحدة واحدة بشرط إرجاع، وعندنا قاعدة متسجلة مسبقًا (أكتر من حوالي 60 ms على thread واحد = 2 threads)، والبدائل M720q ثم N150.
2. **الـ M710Q قديم:**
   - Intel كاتبة إن End of Servicing Updates للـ i5-6500T كان 2022-09-30 (Intel ARK).
   - الحالة بتختلف من وحدة لوحدة، وفيه مروحة.
   - الكهرباء في الـ idle مش معروفة (الـ 35 W TDP ده سقف بس).
   - وجود TPM مش متأكد منه.
   - محتاج Linux، يعني systemd و port للـ ai_engine كله، ودي مهارة زيادة على الفريق.
3. **الأسعار والمخزون بيتغيروا:**
   - أزمة DRAM 2025–26 (تقارير من غير رابط).
   - Pi 5 وكل شاشات الـ 7 بوصة مش متوفرة.
   - صفحات RAM مش بتبيّن المخزون بشكل موثوق.
   - أسعار Future جاية من snippets، وفيها تعارض في سعر الـ Jetson (28,500 مقابل 42,000).
   - مدة الإرجاع عند noon للأجهزة الـ renewed مش معروفة.
4. **الـ liveness ضعيف النهارده:**
   - ثغرة face-swap.
   - فيديو متسجل ممكن نظريًا يعدّي حوالي 50% من المرات، لأن الترتيب بتاع لفّتين بس هو العشوائي. **ما اتقاسش** (0 trials متسجلة).
   - الـ thresholds مش متعايرة.
   - تكلفة الـ passive model مش معروفة.
   - الـ IR بيساعد ضد الشاشات، بس فيه طرق معروفة بتعدّيه (NIR displays وصور laser مطبوعة).
5. **تقييم التعرف صغير جدًا:** 5 أشخاص و31 صورة نضيفة. الـ FAR الحقيقي مع مئات الطلاب والشبه بينهم مش معروف. ومسار 640 أقل cosine فيه 0.611.
6. **غلط في القياس:** Task Manager و Get-Process بيقللوا 4–6 مرات، وفيه تذبذب ±30–50%. أرقام CPU الـ backend لحد دلوقتي tick-based. ودقة عدادات Linux مش معروفة. نقارن دايمًا قبل وبعد على نفس الجهاز وبالـ cycles.
7. **الساعة والـ time zone:** الـ skew بيعمل رفض دائم، و `+02:00` غلط في الصيف.
8. **الـ consent والموافقة المؤسسية** بوابة إجبارية، وممكن تأخر الـ trials الرسمية والـ enrollment والـ pilot. عشان كده بتبدأ في المرحلة 0، وفيه تاريخ احتياطي للـ APCER المنشور.
9. **SSE** ممكن يتقطع من ورا الـ proxy أو على uvicorn في Windows، فالـ ETag poll لازم يفضل موجود. ولو اتعمل sync هيخلّص الـ DB pool.
10. **التنسيق والسعة:** `attend.py` بيلمسه 4 مسارات، والتقسيم في المرحلة 0 شرط أساسي. عدد الفريق وساعاته مش متأكدين، والحمل الأكبر على P4 و P1 (حوالي 20 person-week لكل واحد).
11. **شبكة الجامعة** ممكن تعزل الأجهزة، ودي ما اتختبرتش.
12. **اللابتوب كسيرفر** ممكن ينام أو يسافر مع حد يوم الديمو.
13. **مفيش UPS في الميزانية:** الـ events محمية بالـ outbox من المرحلة 4 بس.
14. **مفيش GPU acceleration** مع OpenCV 5.0، فأي GPU أو NPU محتاج runtime تاني و re-enroll.
15. **الطابور على الباب:** تسجيل طالب واحد في المرة مع لفّ الرأس. الحد الأعلى المحسوب لمادة فيها 220 طالب حوالي 27.5 دقيقة، أطول من قاعدة التأخير الـ placeholder (15 دقيقة). الزمن الحقيقي ما اتقاسش (مهمة في المرحلة 1). ده ممكن يبطّل تصميم الكاميرا الواحدة بغض النظر عن الهاردوير.
16. **نسخ كروت الـ RFID:** الكروت MIFARE بالـ UID بس قابلة للنسخ، والكارت المنسوخ أو المتسلف أسهل طريقة لتسجيل صاحب، ومن غير وش ولا liveness. عشان كده سياسة الاستخدام والعلامة في التقارير إجباريين.
17. **سرقة جهاز القاعة:** الجهاز ممكن يتشال من القاعة. لو المفتاح على نفس الديسك، التشفير مش بيحمي حاجة. عشان كده LUKS + TPM أو مفتاح في الذاكرة بس، وإلغاء مفتاح الجهاز من صفحة الأجهزة.

### قرارات محتاجة الفريق والمشرف

| القرار | الخيارات | التوصية |
|---|---|---|
| عدد الفريق والساعات لكل واحد في الأسبوع | | الفريق يأكد في الأسبوع 1، والجدول يتعاد حسابه من الـ person-weeks |
| ميزانية الـ kit الأول | 11,518 (الكاميرا الموجودة)، 15,538 (C920)، 18,488 (+شاشة) | نأكد قبل الأسبوع 6 |
| نظام تشغيل جهاز القاعة | Ubuntu على M710Q (9,600)، أو Windows 11 على M720q (13,000) | Ubuntu، إلا لو الفريق مش هيقدر يشتغل Linux |
| stack الـ frontend | React+TS أو vanilla | ADR في المرحلة 0 حسب مهارات P5 |
| قاعدة التأخير | 15 دقيقة ولا غيرها | الجامعة تأكد (النهارده placeholder) |
| حد زمن الطابور (X دقيقة لأكبر مادة) | | المشرف يحدده قبل نهاية المرحلة 1 |
| حد الحضور الضعيف | مثلًا 75% | الجامعة تأكد |
| أهداف الـ liveness والأداء | APCER و BPCER ≤ 10%، و15 fps على ≤ 1 core | المشرف يوافق، والأرقام المقاسة تتنشر زي ما هي |
| حد الكهرباء لاختبار #7 | حد بالـ W، أو للمعلومة بس | يتقرر قبل المرحلة 2، وإلا يفضل للمعلومة |
| مستوى الموافقة لاختبارات الفريق الداخلية | موافقة المشرف، أو الموافقة المؤسسية | المشرف يقرر كتابة في المرحلة 0 |
| تاريخ احتياطي لنشر APCER/BPCER لو الـ consent اتأخر | | المشرف يحدده |
| مين يبدأ المحاضرة | الدكتور، أو الـ timetable أوتوماتيك | الاتنين، والـ auto-close إجباري |
| سياسة الاحتفاظ (شرط قبل أي enrollment جديد) | مهلة مسح صور الـ enrollment، ومدة الـ embeddings بعد خروج الطالب أو سحب الـ consent، والـ backups (rotation أو crypto-shredding)، ومدة الـ logs والـ audit، وإعدام مواد الهجمات | مكتوبة في المرحلة 0، والمدد تحددها الجامعة |
| سياسة استخدام الـ RFID | مثلًا: بعد فشل محاولة الوش بس، أو للطلاب اللي رفضوا الوش، مع rate check ومراجعة الدكتور | قرار للفريق والمشرف قبل المرحلة 4 |
| مين يصرّح بالـ RFID بدل الوش | الطالب، أو الإدارة | قرار مؤسسي |
| MFA للـ admin | نعم أو لأ | يتقرر في المرحلة 3 |
| البيانات اللي تظهر على الـ kiosk | الاسم الأول أو الحروف الأولى + علامة صح، أو الاسم الكامل | أقل قدر، والقرار يتسجل كقرار خصوصية |
| مكان الـ backups ومين ماسك المفتاح | جهاز تحت سيطرة الجامعة، أو وسيلة مشفرة مع المشرف | مش جهاز شخصي لأي حد في الفريق |
| الإضافات المقترحة (القسم 5) | موافقة أو رفض لكل واحدة | ما فيش شغل قبل الموافقة المكتوبة |
| حالة "excused" | نضيفها أو لأ | الجامعة تأكد. لحد ده مش موجودة |
| أي حذف أو تأجيل لخاصية معتمدة بسبب الوقت | | المشرف يوافق كتابة على كل واحدة، وتتسجل هنا |
| السيرفر بعد الـ pilot | اللابتوب، أو M710Q تاني، أو VM من الجامعة | بعد الـ pilot بس، وبعد قياس CPU الـ backend بالـ cycles |

---

## 8. المصادر

كل الروابط دي اتقرت يوم 2026-11-14، إلا لو مكتوب غير كده.

### قياسات محلية

ملفات القياس كلها تحت (local measurement folder, not in the repo)، واتعملت يومي 2026-11-14 و 15:

| النوع | الملفات |
|---|---|
| Benchmarks الـ AI | `bench_pipeline.py`، `bench_ai.py`، `bench_mem.py`، `bench_inputsize.py`، `bench_laptop.py`، `bench_160.py` |
| نتائج | `results_micro_run1_tickcpu.json`، `results_micro_run2.json`، `results_loops.json`، `results_loops_extra.json`، `bench_laptop_out.txt` |
| repro الـ bugs | `repro_logic.py`، `repro.txt` |
| Backend (CPU فيها بـ `GetProcessTimes`، tick-based) | `bench_setup.py`، `bench_endpoints.py`، `bench_load.py`، `optapp.py`، `bench_opt.py`، `churn.py` |

قيم من الكود (اتقرت يوم 2026-11-15): `ai_engine/config.py` (`CONFIRM_FRAMES` = 3، `LIVENESS_TIMEOUT_SECONDS` = 6.0، `MIN_FACE_WIDTH` = 60)، `ai_engine/tracker.py` (`cooldown_seconds` = 1.5)، `backend/app/database/session.py` (`get_db`).

### Benchmarks ومواصفات منشورة

- OpenCV Zoo benchmark: https://github.com/opencv/opencv_zoo/blob/main/benchmark/README.md و https://raw.githubusercontent.com/opencv/opencv_zoo/main/benchmark/README.md
- Raspberry Pi 5 (أسرع 2–3 مرات من Pi 4): https://www.raspberrypi.com/news/introducing-raspberry-pi-5
- Raspberry Pi docs (PSU و USB current): https://www.raspberrypi.com/documentation/computers/raspberry-pi.html
- CNX Software، 2024-04-29 (Geekbench 6 لـ Pi 5 و N100، وكهرباء الـ idle، وأرقام الـ stress في رد الكاتب في التعليقات): https://www.cnx-software.com/2024/04/29/raspberry-pi-5-intel-n100-mini-pc-comparison-features-benchmarks-price/ (اتقرت 2026-11-15)
- Intel ARK، i5-6500T (35 W، 2.5–3.1 GHz، 4C/4T، End of Servicing Updates 2022-09-30، ومفيش خانة TPM/PTT): https://www.intel.com/content/www/us/en/products/sku/88183/intel-core-i56500t-processor-6m-cache-up-to-3-10-ghz/specifications.html (اتقرت 2026-11-15)
- Geekbench Browser، i5-6500T (single-core حوالي 1,044): https://browser.geekbench.com/processors/intel-core-i5-6500t (من search snippet، والصفحة ردت 403، **مش متأكد**)
- Intel ARK، N100 (6 W): **مفيش رابط**.
- tinycomputers.io (RKNN، 2025-11-07): مفيش رابط مباشر.
- arXiv 1907.12400 (NIR ضد screen replay): https://arxiv.org/abs/1907.12400
- USENIX Security 2025 "Red Bleed": مفيش رابط.

### أسعار

**أجهزة وبوردات:**
- Pi 5 8GB، RAM: https://www.ram-e-shop.com/shop/rpi5-board-8gb-raspberry-pi-5-8gb-8883
- Pi 5، Makers: https://makerselectronics.com/product/raspberry-pi-5-computer/
- Pi 5، Flux: https://fluxelectronix.com/?p=82250
- بحث Pi 5، RAM: https://www.ram-e-shop.com/shop?search=raspberry+pi+5
- Pi 4B، Makers: https://makerselectronics.com/product/raspberry-pi-4-computer-model-b/
- AI HAT+ 2، Makers: https://makerselectronics.com/product/raspberry-pi-ai-hat2-board-module/
- Orange Pi 5 Plus، Ubuy: https://www.ubuy.com.eg/en/product/EXH1W8WT4-orange-pi-5-plus-16gb-lpddr4-4x-rockchip-rk3588-8-core-64-bit-single-board-computer-with-emmc-socket-development-board-run-orange
- GMKtec G3 Plus N150، Pricena: https://eg.pricena.com/en/product/gmktec-g3-plus-intel-twin-lake-n150-upgrade-n100-8gb-ram-3200mhz-256gb-ssd-m-2-nvme-ssd-support-pcie-3-0-mini-desktop-usb-3-2-x-4-2-x-hdmi-4k-60hz-2-5g-lan-micro-computer-price-in-Egypt-36800046
- M710Q، Pricena: https://eg.pricena.com/en/product/renewed-thinkcentre-m710q-mini-business-desktop-pc-intel-core-i5-6th-gen-quad-core-8gb-ram-256gb-ssd-windows-10-pro-black-price-in-Egypt-36479588
- M720q، Pricena: https://eg.pricena.com/en/product/lenovo-renewed-thinkcentre-m720q-tiny-desktop-computer-intel-9th-gen-core-i5-8gb-ddr4-ram-256gb-nvme-ssd-usb-c-displayport-hdmi-wi-fi-bluetooth-windows-11-pro-black-black-price-in-Egypt-36831509
- Jetson، RAM: https://www.ram-e-shop.com/shop/nvidia-jetson-orin-nano-8gb-developer-kit-p3766-9812
- Jetson، Future (snippet، مش متأكد): https://store.fut-electronics.com/products/nvidia-jetson-orin-nano-super-developer-kit-8gb-brand

**كاميرات:**
- Camera Module 3، RAM: https://www.ram-e-shop.com/shop/rpi-v3-camera-raspberry-pi-camera-module-v3-official-12-mp-and-autofocus-imx708-official-8737
- بحث كاميرات، RAM: https://www.ram-e-shop.com/shop?search=camera
- NoIR V2، Makers: https://makerselectronics.com/product/raspberry-pi-noir-camera-board-v2-8mp/
- IR camera، Future (snippet): https://store.fut-electronics.com/products/raspberry-pi-professional-infrared-camera-module
- C920، Pricena: https://eg.pricena.com/en/product/logitech-c920-price-in-egypt
- Webcams، 2B: https://2b.com.eg/en/computers/computer-accessories/web-cams.html
- C270، Pricena: https://eg.pricena.com/en/product/logitech-c270-price-in-egypt
- OAK، Makers: https://makerselectronics.com/product-category/cameras/oak-cameras/

**RFID و ESP32:**
- RC522، Makers: https://makerselectronics.com/?s=rc522&post_type=product
- PN532، Makers: https://makerselectronics.com/product/nfc-module-pn532-13-56-mhz
- RFID، RAM: https://www.ram-e-shop.com/shop?search=rfid
- ESP32، Makers: https://makerselectronics.com/?s=esp32&post_type=product

**شاشات:**
- شاشات 7 بوصة، RAM: https://www.ram-e-shop.com/shop?search=7+inch
- شاشات 7 بوصة، Makers: https://makerselectronics.com/product/lcd-7-inch-hdmi-touchscreen-1024x600/
- CrowPanel، Makers: https://makerselectronics.com/product/elecrow-crowpanel-7-0-hmi-esp32-display-800x480-rgb-tft-lcd-touch-screen-with-acrylic-case/

**عداد الكهرباء:**
- UNI-T UT230B-EU، Makers (875، In Stock، 2026-11-15): https://makerselectronics.com/product/ut230b-eu-power-socket
- عداد بديل، Fruugo Egypt (snippet، مش متأكد): https://www.fruugo.eg/power-energy-consumption-watt-meter-electricity-usage-monitor-equipment-240v/p-194680147-415207219

**إضافات Pi:**
- PSU 27W، RAM: https://www.ram-e-shop.com/shop/rpi5-adaptor-27w-raspberry-pi-5-27w-usb-c-power-supply-9502
- Cooler، Makers: https://makerselectronics.com/product/raspberry-pi-active-cooler-heatsink-fan-for-raspberry-pi-5
- microSD، Makers: https://makerselectronics.com/product/sandisk-64gb-micro-sd-memory-card-with-sd-adapter-170mb-s/

**Buzzer و LED وعلب، RAM:**
- https://www.ram-e-shop.com/shop?search=buzzer
- https://www.ram-e-shop.com/shop?search=led+5mm
- https://www.ram-e-shop.com/shop?search=plastic+box

### وقت ونظم تشغيل

- التوقيت الصيفي في مصر 2026: https://www.timeanddate.com/time/change/egypt?year=2026
- انتهاء دعم Windows 10 في 2025-10-14: https://support.microsoft.com/kb/5056949 (اتأكد يوم 2026-11-15)
- قايمة معالجات Intel المدعومة في Windows 11 (بتبدأ من Core الجيل التامن، والجيل السادس مش فيها، والجيل التاسع فيها): https://learn.microsoft.com/en-us/windows-hardware/design/minimum/supported/windows-11-supported-intel-processors (اتأكد يوم 2026-11-15)
- ما اعتمدناش أي تاريخ لانتهاء Windows 10 ESU.

### مراجع إضافية

- القانون المصري لحماية البيانات الشخصية رقم 151 لسنة 2020: ذكرته خطة مرشحة **من غير رابط**، ومش معتمدين عليه كحقيقة. الشؤون القانونية في الجامعة لازم تأكد إنه بينطبق.
- ارتفاع أسعار Pi بسبب DRAM: TechRadar و BGR، ومفيش رابط في الأدلة.