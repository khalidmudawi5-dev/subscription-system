# animation-video-generator

منظومة **Claude Skills** لتحويل تسجيل صوتي (عربي/إنجليزي) إلى فيديو أنيميشن بأسلوب السبورة الملوّنة:
ورق كريمي، إطار بيج، يد واقعية بقلم رصاص ترسم فعلياً (سكتش ثم ألوان)، كتابة عربية من اليمين لليسار،
وانتقال Slide-up بين المشاهد.

| المرحلة | الحالة |
|---|---|
| 1. تحليل الفيديو المرجعي واستخراج الهوية البصرية | ✅ معتمدة |
| 2. بناء منظومة المهارات (Skills) + المحرك + بوابات الجودة + واجهة الاستخدام | ✅ مبنية ومختبرة |
| 3. اختبار إنتاج فيديو كامل بالمنظومة | 🔄 جارٍ (ببوابات المراجعة) |

## المهارات (`skills/`، ومسجّلة لـ Claude Code في `../.claude/skills/`)

| # | المهارة | الوظيفة |
|---|---|---|
| — | `animation-video-generator` | **المنسّق**: الترتيب، بوابات المراجعة، عقود البيانات، الأدوات |
| 0 | `avg-style-identity` | استخراج/حفظ/اختيار الهوية البصرية |
| 1 | `avg-audio-transcription` | تجهيز الصوت (-16 LUFS بدون تغيير الصوت) + تفريغ بتوقيت كل كلمة |
| 2 | `avg-scene-segmentation` | تقسيم المشاهد حسب المعنى وليس الوقفات فقط |
| 3 | `avg-visual-script` | السيناريو البصري: العنوان، الشخصية، الرسومات وتوقيتها (Claude هو المخرج) |
| 4 | `avg-image-prompts` | Prompts للصور (اختياري — لا خدمة مدفوعة دون موافقتك) |
| 5 | `avg-quality-review` | **بوابة مراجعة المحتوى** (إلزامية قبل الإنتاج) + مراجعة الفيديو النهائي |
| 6 | `avg-illustration` | الرسومات والتكوين + صور ثابتة للمراجعة |
| 7 | `avg-hand-animation` | تحريك اليد والقلم والرسم التدريجي والانتقالات |
| 8 | `avg-audio-sync` | مزامنة الرسومات مع الكلمات وتشخيص التأخير |
| 9 | `avg-assembly-export` | تجميع المشاهد مع الصوت وتصدير MP4 |

ابدأ من [`skills/animation-video-generator/SKILL.md`](skills/animation-video-generator/SKILL.md).

## الاستخدام

```bash
bash setup.sh                      # مرة واحدة: أدوات وموديلات مجانية مفتوحة المصدر
python3 -m avg.doctor              # فحص الجاهزية لكل مهارة
python3 tests/test_skills.py       # التحقق من بنية المهارات وروابطها
python3 tests/test_workflow.py     # اختبار سلسلة العمل وبوابة الجودة (بدون إنتاج فيديو)
python3 tests/test_sentence_split.py  # قواعد تقسيم الجمل
python3 tests/test_layout_hand.py [--render]  # تكيّف أحجام الرسومات + حدود اليد
python3 webui/app.py               # الواجهة: http://127.0.0.1:8090
python3 tools/package_skills.py    # حزم المهارات والمحرك + الملف المجمّع animation-video-generator-skills.md
```

## هيكل المجلد

```
animation-video-generator/
├── skills/                     ← المهارات (SKILL.md لكل مهارة + references للمنسّق)
├── avg/                        ← المحرك الذي تستدعيه المهارات
│   ├── pipeline.py             ← create / analyze / plan / prepare / render / export / produce
│   ├── tools.py                ← words / sentences / icon-search / resolve / prompts / still
│   ├── qa.py                   ← بوابة المحتوى + مراجعة الفيديو
│   ├── doctor.py               ← فحص البيئة
│   ├── audio.py transcribe.py  ← الصوت والتفريغ
│   ├── nlp.py planner.py align.py ← المعنى، تقسيم المشاهد، مطابقة الاقتباس بالتوقيت
│   ├── characters.py library.py text.py scene.py ← الشخصيات، الأيقونات، النص العربي، التكوين
│   ├── drawing.py hand.py render.py ← الرسم التدريجي، اليد، الإخراج
│   └── director.py             ← (اختياري، معطّل افتراضياً) مخرج LLM محلي للعمل بدون Claude
├── schemas/storyboard.schema.json
├── style/                      ← الهوية البصرية (ألوان، حركة، شخصيات، وضعيات، مفاهيم)
├── prompts/                    ← قوالب الـ Prompts
├── assets/                     ← الخطوط + اليد والقلم
├── webui/                      ← واجهة Flask
├── tests/                      ← اختبارات المهارات والسلسلة + الاختبار البصري للمرحلة 1
├── tools/                      ← react-peeps + سكربت الحزم
├── reference-style.md analysis/ reference/   ← مخرجات المرحلة 1
├── setup.sh  CREDITS.md
└── projects/                   ← مشاريع الفيديو (غير محفوظة في git)
```
