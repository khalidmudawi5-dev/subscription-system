# بوابة التوظيف الشخصية

بوابة عربية RTL تبحث عن الوظائف، وتجهز سيرة لكل وظيفة، وتتابع التقديمات والمقابلات. تعمل على جهازك أو سيرفرك، ولا تستخدم Claude أو أي خدمة ذكاء اصطناعي أثناء التشغيل.

## التقنية ولماذا

| الجزء | الاختيار | السبب |
|---|---|---|
| الويب | Python + Flask + Waitress | يعمل على Windows وLinux دون خطوة build |
| البيانات | SQLite | ملف واحد، بلا سيرفر قاعدة بيانات |
| البحث | `worker.py` | عملية مستقلة عن المتصفح، تعيد المحاولة وتسجل الأخطاء |
| PDF | Chrome أو Edge المثبت | عربية صحيحة ونص قابل للبحث |

## التشغيل على Windows

1. ثبّت Python 3.11 أو أحدث من python.org، وفعّل خيار `Add to PATH`.
2. افتح مجلد `job-portal` وشغّل `INSTALL_PORTAL.bat`. ينشئ `.env` ويطلب منك كلمة مرور للبوابة (12 حرفًا على الأقل).
3. شغّل `START_PORTAL.bat`. ستفتح البوابة على `http://127.0.0.1:8090`.
4. ليعمل البحث مع كل إقلاع دون فتح أي نافذة: أغلق نافذتي الخطوة 3، ثم اضغط يمين على `AUTOSTART_ADMIN.bat` واختر `Run as administrator`.

لإلغاء التشغيل التلقائي، من نافذة أوامر كمسؤول:

```bat
AUTOSTART_ADMIN.bat -Remove
```

**كيف تتأكد؟** أسفل القائمة تظهر «خدمة البحث تعمل»، وفي صفحة «المصادر والبحث» يظهر موعد البحث القادم. البحث يحتاج أن يكون الجهاز شغالًا؛ إذا أردته 24 ساعة فاستخدم سيرفرًا.

## التشغيل بـ Docker

```bash
cp .env.example .env && mkdir -p data
```

```bash
docker compose build
```

```bash
docker compose run --rm web python manage.py init
```

```bash
docker compose run --rm web python manage.py set-password
```

```bash
docker compose up -d
```

إذا كان رقم المستخدم على السيرفر ليس 1000، أضف `PUID` و`PGID` في `.env` (تعرفهما بالأمر `id`).

## التشغيل على سيرفر Linux دون Docker

```bash
sudo useradd --system --home /opt/job-portal jobportal
```

انسخ محتوى المجلد إلى `/opt/job-portal`، ثم:

```bash
sudo apt install -y python3-venv chromium
```

```bash
sudo chown -R jobportal: /opt/job-portal && cd /opt/job-portal
```

```bash
sudo -u jobportal python3 -m venv .venv
```

```bash
sudo -u jobportal .venv/bin/pip install -r requirements.txt
```

```bash
sudo -u jobportal .venv/bin/python manage.py init
```

```bash
sudo -u jobportal .venv/bin/python manage.py set-password
```

```bash
sudo cp deploy/job-portal-*.service /etc/systemd/system/ && sudo systemctl enable --now job-portal-web job-portal-worker
```

على Ubuntu يأتي `chromium` كحزمة snap وقد لا يعمل مع مستخدم خدمة. ثبّت Google Chrome من حزمة `.deb` الرسمية، أو استخدم Docker.

**بديل Cron:** إذا لا تريد خدمة دائمة، أوقف `job-portal-worker` وشغّل المهام المستحقة كل 10 دقائق:

```cron
*/10 * * * * cd /opt/job-portal && .venv/bin/python worker.py --once
```

الموعد محفوظ في قاعدة البيانات، فيبقى البحث كل 3 أو 4 ساعات، والملخص حوالي 9:25.

### النشر على الإنترنت

لا تفتح المنفذ 8090 مباشرة. ضع HTTPS أمامه باستخدام `deploy/Caddyfile`، ثم اضبط في `.env`:

```ini
PORTAL_HTTPS=1
PORTAL_BEHIND_PROXY=1
PORTAL_URL=https://jobs.example.com
```

## إعداد المصادر

كل الإعدادات في `.env`. بعد أي تعديل أعد تشغيل الخدمتين، ثم افحص:

```bash
python manage.py check
```

**1. تنبيهات البريد (LinkedIn وIndeed وBayt وTanqeeb وGulfTalent وNaukrigulf).** شروط هذه المواقع تمنع السحب الآلي، لذلك تقرأ البوابة رسائل التنبيه التي ترسلها لك:
- في كل موقع أنشئ Job Alert يومي بعبارات بحثك وموقع «السعودية».
- في Gmail فعّل التحقق بخطوتين، ثم أنشئ App Password من إعدادات أمان الحساب.
- في `.env`: `IMAP_HOST=imap.gmail.com` و`IMAP_USER=بريدك` و`IMAP_PASSWORD=` كلمة مرور التطبيق.
- القراءة فقط: البوابة لا تحذف رسالة ولا تغير حالتها.
- التنبيه يحتوي المسمى والشركة فقط، فتظهر الوظيفة في «تحتاج تأكيدك». افتح الرابط، والصق نص الإعلان، وأكّد أن التقديم متاح.

**2. JSearch:** اشترك في الخطة المناسبة على RapidAPI وضع المفتاح في `RAPIDAPI_KEY`. يعيد وصفًا كاملًا غالبًا.

**3. Jooble:** اطلب مفتاحًا من `https://jooble.org/api/about` وضعه في `JOOBLE_API_KEY`. يعيد مقتطفًا من الوصف.

البوابة ترسل عبارة واحدة لكل API في الجولة وتدوّر العبارات، أي حوالي 180 طلبًا شهريًا لكل منهما مع بحث كل 4 ساعات. راجع حصة خطتك قبل زيادة `API_QUERIES_PER_RUN`.

**4. مواقع الشركات:** من «المصادر والبحث» الصق رابط صفحة وظائف على Greenhouse أو Lever أو Ashby أو Workable أو SmartRecruiters أو RSS أو صفحة رسمية تنشر بيانات `JobPosting`.

**التنبيهات:** أنشئ بوتًا من `@BotFather` في Telegram، وضع `TELEGRAM_BOT_TOKEN` و`TELEGRAM_CHAT_ID`. للبريد اضبط قيم `SMTP_*` و`NOTIFY_EMAIL`.

**الترجمة العربية:** مجانًا على جهازك مع Docker:

```bash
docker compose --profile translate up -d
```

ثم `TRANSLATE_PROVIDER=libretranslate` و`LIBRETRANSLATE_URL=http://libretranslate:5000`. أو استخدم `TRANSLATE_PROVIDER=google` مع `TRANSLATE_API_KEY`. دون ترجمة يظهر النص الأصلي، ويبقى التحليل بالعربية.

## أول استخدام

1. **التقديمات > استورد سجلك السابق:** افعلها قبل البحث حتى لا تظهر وظيفة قدمت عليها.
2. **السير الذاتية:** ارفع سيرتك واختر السطور الصحيحة.
3. **ملفي وحقائقي:** أكمل التواريخ والتعليم واللغات، وراجع الحقائق غير المؤكدة. لا تدخل السيرة إلا الحقيقة المؤكدة.
4. **المصادر والبحث > ابحث الآن.**

## قواعد ثابتة في البوابة

- اشتراط الجنسية السعودية: تُستبعد ولا تُعرض، ويظهر عددها فقط. «الأفضلية للسعوديين» تظهر كشرط غير ملزم.
- أقدم من 7 أيام، أو بلا تاريخ، أو مغلقة، أو تطلب رسومًا: لا تُعرض.
- رابط لا يمكن فحصه آليًا: يبقى في «تحتاج تأكيدك» حتى تؤكده.
- المطابق لسجل التقديمات في الرابط، أو الشركة والمسمى، أو المسمى والبريد أو الهاتف: لا يظهر كجديد مهما مر الوقت.
- وظيفة مختلفة في شركة قدمت عليها: تظهر مع تنبيه، ويمكنك منعها من «إعدادات البحث».
- ServiceNow وITIL وSAP وSalesforce وOracle وDynamics والأمن السيبراني: لا تُحفظ سيرة تذكرها ما لم تؤكد حقيقة تثبتها.
- لا يُرسل أو يُسجل تقديم دون علامة موافقتك على الوظيفة نفسها. البوابة لا تملأ نماذج المواقع ولا تضغط إرسال فيها.

## النسخ الاحتياطي

- نسخة تلقائية كل ليلة في `data/backups`، وتُحفظ آخر 14.
- من صفحة «النسخ الاحتياطي» أنشئ نسخة أو نزّلها أو استعدها. الاستعادة تحفظ نسخة أمان أولًا.
- انسخ الملفات دوريًا إلى قرص آخر أو تخزين سحابي. احفظ `.env` منفصلًا، فهو لا يدخل النسخة.

```bash
python manage.py backup
```

```bash
python manage.py restore data/backups/backup-XXXX.zip
```

## التحديث

خذ نسخة احتياطية، ثم استبدل ملفات الكود مع إبقاء `.env` و`data`، ثم `pip install -r requirements.txt` وأعد تشغيل الخدمتين.

## حل المشكلات

| ما تراه | الحل |
|---|---|
| خدمة البحث متوقفة | شغّل `worker.py`، أو تأكد من المهمة `JobPortal-Worker` |
| المصدر «غير مضبوط» | أضف القيمة المذكورة بجانبه في `.env` وأعد التشغيل |
| HTTP 401 أو 403 لمصدر | المفتاح خاطئ أو انتهى الاشتراك |
| HTTP 429 | انتهت حصة المفتاح |
| فشل إنشاء PDF | ثبّت Chrome أو Edge، أو حدد `BROWSER_PATH` |
| نسيت كلمة المرور | `python manage.py set-password` ثم أعد التشغيل |

سجل الأخطاء أسفل صفحة «المصادر والبحث».

## للمطور

```bash
pip install -r requirements.txt -r requirements-dev.txt && python -m pytest -q
```

`portal/rules.py` قواعد الاستبعاد والأدوار، `portal/scoring.py` الملاءمة، `portal/dedupe.py` منع التكرار، `portal/sources/` المصادر، `portal/tasks.py` المواعيد، `portal/cv.py` السيرة، `portal/web.py` الشاشات. خط Almarai برخصة OFL داخل `static/fonts`.
