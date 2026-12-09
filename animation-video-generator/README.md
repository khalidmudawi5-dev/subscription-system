# animation-video-generator

مولّد فيديوهات أنيميشن (whiteboard ملوّن ومسطح) — يُبنى على مرحلتين.

| المرحلة | الحالة |
|---|---|
| 1. تحليل الفيديو المرجعي واستخراج الهوية البصرية | ✅ مكتملة — بانتظار الموافقة |
| 2. نظام تحويل الصوت إلى فيديو أنيميشن | ⏸️ لم تبدأ |

ابدأ من **[`reference-style.md`](reference-style.md)**.

```
animation-video-generator/
├── reference-style.md          ← الدليل الرئيسي للهوية البصرية
├── style/
│   ├── colors.md               ← جدول الألوان وقواعدها
│   ├── palette.json            ← الألوان (للبرمجة)
│   ├── palette-swatches.png    ← لوحة الألوان المرئية
│   ├── animation-rules.md      ← قواعد الحركة والانتقالات
│   └── motion.json             ← أرقام الحركة (للبرمجة)
├── prompts/
│   ├── image-prompts.md        ← قوالب توليد الصور
│   └── prompts.json
├── analysis/
│   ├── scene-breakdown.md      ← تفكيك زمني للمشاهد
│   └── audio-analysis.md       ← الصوت والمزامنة
├── assets/fonts/               ← Cairo Bold (OFL)
├── reference/                  ← الفيديو + الإطارات المستخرجة + لوحات التلامس
└── tests/visual-test/          ← سكربت الاختبار + المقارنة + النتائج
```

المتطلبات: `ffmpeg`، Python 3 مع `Pillow` (بدعم raqm) و `numpy`.
