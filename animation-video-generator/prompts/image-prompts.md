# Image Prompt Templates — قوالب توليد الصور بنفس الأسلوب

> الهدف: توليد **عناصر منفصلة** (شخصية، أيقونة، رمز) على خلفية الورق، لتُركّب لاحقاً وتُحرَّك
> بتأثير الرسم (draw-on). لا تولّد مشهداً كاملاً بصورة واحدة — الأسلوب المرجعي يبني المشهد عنصراً عنصراً.
>
> الـ prompts بالإنجليزية لأن نماذج توليد الصور تفهمها بدقة أعلى. النسخة الآلية: [`prompts.json`](prompts.json).
>
> ⚠️ لا تطلب أبداً نسخ شخصيات الفيديو المرجعي أو علامته المائية — الأسلوب فقط، والشخصيات أصلية.

## 1. كتلة الأسلوب الأساسية (تُلصق في كل prompt)

```text
STYLE_CORE:
flat 2D vector editorial illustration, hand-drawn whiteboard-animation look,
clean near-black outlines (#1E2828) of even medium weight with slightly rounded ends,
completely flat color fills, no gradients, no drop shadows, no glow, no texture, no 3D,
muted warm palette: paper off-white #F9F7F1 background, beige #F4DFC5, white #FDFDFC,
slate gray #666C72, warm orange #EA9636, skin #F0C090, greige #BAAEA8, tan brown #B49054,
single cool accent teal-blue #48849C used sparingly, small yellow #FCEA7E only if needed,
simple friendly faces with large round outlined eyes and small expressive brows,
slightly elongated body proportions (head ≈ 1/7 of height), minimal interior detail lines,
isolated single subject centered on plain #F9F7F1 background, generous empty margin,
no text, no letters, no watermark, no border
```

## 2. Negative prompt (للنماذج التي تدعمه)

```text
gradient, shading, drop shadow, 3d render, photorealistic, glossy, neon, saturated rainbow colors,
anime, chibi, thick black comic outlines, watercolor texture, paper texture, noise, grain,
text, letters, arabic text, logo, watermark, signature, frame, border, busy background, multiple scenes
```

## 3. قوالب العناصر

### 3.1 الشخصية الرئيسية (Hero character)
```text
{STYLE_CORE}
full-body standing {gender} character, {age} years old, {hair_description} in warm orange #EA9636,
wearing {outfit} in slate gray #666C72 with white shirt, {pose}, facial expression: {emotion},
three-quarter view, feet visible, character occupies ~70% of image height
```
المتغيرات:
- `{pose}`: `one arm open palm-up shrugging` · `hands on head stressed` · `pointing up with index finger` · `arms crossed`
- `{emotion}`: `worried` · `confused` · `relieved smiling` · `sad looking down` · `proud`
- **ثبّت نفس الوصف حرفياً في كل الصور** لتحافظ على ثبات الشخصية (+ نفس `seed` إن أمكن).

### 3.2 الرمز الكبير (Big metaphor symbol) — العنصر الذي يحمل العنوان
```text
{STYLE_CORE}
oversized {symbol} drawn as a bold simple shape filled with white #FDFDFC and near-black outline,
large empty flat area inside the shape reserved for a title, {angle}
```
- أمثلة `{symbol}`: `pointing hand with index finger` · `thought cloud` · `speech bubble` · `open book` · `signpost arrow` · `shield`
- `{angle}`: `tilted about 20 degrees, pointing to the lower left`

### 3.3 أيقونة صغيرة (Supporting icon)
```text
{STYLE_CORE}
single small icon of {object}, simple geometric construction, max 3 colors from the palette
plus outline, readable at 15% of frame width
```
- أمثلة: `wall clock with cream face #E4D8BA and dark brown rim #584040` · `magnifying glass with teal-blue rim #48849C` ·
  `broken heart in slate gray` · `blue heart #3084AE` · `clenched fist` · `smartphone showing a checklist` · `small downward triangle marker #C0A888`

### 3.4 مشهد مصغّر (Mini vignette) — مثال في شبكة الإنفوجرافيك
```text
{STYLE_CORE}
small vignette: {action}, {n} characters, secondary characters in muted greige #BAAEA8 and tan brown #B49054
clothing, thin lines, low detail, no ground except a minimal line or simple prop
```
- أمثلة `{action}`: `a young man helping an elderly man up the stairs` · `father playing football with his son` ·
  `man praying on a prayer mat` · `couple hugging with two small blue hearts` · `person sleeping head-down on a laptop at a desk`

### 3.5 البقعة العضوية الخلفية (Background blob)
```text
single smooth organic blob shape, irregular rounded edges like a spilled paint shape,
flat fill #F4DFC5 on #F9F7F1 background, no outline, no texture
```
> يمكن توليدها برمجياً بدلاً من نموذج صور (كما في سكربت الاختبار) — أدق وأسرع.

### 3.6 نسخة السكتش (اختيارية — لمرحلة الرسم)
```text
same subject as reference image, pencil line-art only, thin light gray (#B9B6AE) lines,
no fills, no colors, white background
```
> البديل الأفضل: استخراج السكتش برمجياً من الصورة الملونة (edge detection) — كما يفعل `render_style_test.py` بالأقنعة.

## 4. أمثلة جاهزة (تطبيق كامل للقوالب)

| # | الهدف | Prompt مختصر (بعد STYLE_CORE) |
|---|---|---|
| 1 | موظف قلِق من المواعيد | `full-body standing man, 35, curly hair and short beard in warm orange, slate gray suit, both hands on head, worried` |
| 2 | رمز «الضغط» | `oversized white thought cloud, empty inside, tilted 15 degrees` |
| 3 | إنجاز صغير | `smartphone showing a checklist with three ticked boxes` |
| 4 | الوقت | `wall clock, cream face, dark brown rim, hands at ten past ten` |
| 5 | الدعم | `young woman handing a cup of tea to a tired colleague at a desk, greige and tan clothing` |
| 6 | الرؤية الضيقة | `teal-blue magnifying glass showing a small crouched sad man inside the lens` |
| 7 | الامتنان | `two small blue hearts floating` |
| 8 | نتيجة إيجابية | `same hero man, relieved smiling, one arm open palm-up` |

## 5. ملاحظات التشغيل للمرحلة الثانية

1. **النص لا يُولَّد بالصورة أبداً** — يُكتب برمجياً بالخط (Cairo Bold) لضمان صحة العربية واتجاهها.
2. ولّد على خلفية `#F9F7F1` ثم أزل الخلفية (أو اطلب PNG شفاف) قبل التركيب.
3. بعد التوليد: طبّق **Palette snap** (تقريب كل بكسل لأقرب لون في `palette.json`) لضمان الثبات اللوني.
4. تحقق آلياً بـ `tests/visual-test/compare_with_reference.py` (نسبة المطابقة اللونية يجب ≥ 95%).
