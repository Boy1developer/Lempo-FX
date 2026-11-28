# بنية مشروع Lempo Particle Editor

> وصف للبنية الموجودة حاليًا. واجهة المحرر الأساسية ما زالت Dear PyGui؛ يبدأ مضيف الـviewport عبر `LEMPO_VIEWPORT=web` افتراضيًا، ويمكن اختيار `legacy` لتشغيل المعاينة المضمنة أثناء إزالتها. يبدأ وضع web بـ`ViewportBridge` ويرسل التأثير الحالي، ثم يجمع فروق JSON Pointer ويرسل patches بمعدل أقصى 30 رسالة/ثانية، مع إعادة تحميل كاملة عند التغييرات البنيوية. يستقبل `preview/main.ts` رسائل setEffect/patch/setView/transport عبر الحدث ولا يشغّل polling لـ`last_effect.json` في وضع bridge؛ يظل الملف يُحدّث عند اختيار وضع legacy. يوفر الشريط السفلي Play/Pause وRestart للمحاكيين معًا. ترسل صفحة الـviewport أحداث لوحة المفاتيح إلى المحرر للتنقل والاختصارات، وتفرغ المفاتيح المضغوطة عند فقدان التركيز؛ الحقول القابلة للتحرير داخل صفحة الويب تحتفظ بالكتابة. تجميع undo/redo يحتفظ بحد 100 حالة ويثبّت تعديل السحب بعد إفلات زر الفأرة. عند إغلاق نافذة الـviewport من قبل المستخدم، يُعرض خيار إعادة الفتح عبر زر "Reopen viewport". اكتمل تكامل bridge في Phase 3 وتوافق Phase 4. اكتملت بوابات Phase 5: اختبار دورة حياة Chromium/WebGL، مقارنات صور golden، تحقق سجلات Python/C++/TypeScript، و27 قياس أداء عبر القوالب و6× CPU وSwiftShader؛ حد الجودة المنخفضة 200 جسيم وثمانية مسارات trails بثمانية مقاطع. Phase 6 بدأ بتحويل الوضع الافتراضي إلى web، وجاري تدقيق مسارات الرسم القديمة قبل حذفها.

## 1) شجرة المشروع

```text
Lempo-FX/
├── editor/
│   ├── studio_imgui.py          # المحرر الرئيسي: Dear PyGui والـviewport ثنائي/ثلاثي الأبعاد
│   ├── viewport_bridge.py       # إدارة عملية viewport-host ورسائل JSON Lines وأحداثه
│   ├── particle_studio.py       # منطق مشترك ومحرك Python وواجهة Tk الاحتياطية
│   ├── raster_view.py           # يربط رندر OpenGL بصورة GPU داخل DPG عند كثافة الجسيمات
│   ├── mesh_cache.py            # قراءة وتحضير النماذج المخصصة
│   ├── viewport_host.py         # مضيف pywebview: يعرض صفحة المعاينة ويرحّل JSON Lines
│   ├── trail_render.py          # حسابات رسم شرائط trails
│   ├── trail_widgets.py         # محررات منحنيات وتدرجات trails
│   └── trail_templates_ui.py    # واجهة قوالب trails
├── core/
│   ├── particle_core.cpp        # نواة محاكاة C++
│   ├── trail_templates.h        # تسجيل/دمج/بحث قوالب trails
│   ├── build_core.py            # بناء امتداد Python الأصلي
│   ├── test_parity.py           # مطابقة نتائج C++ وPython
│   └── test_behavior.py         # اختبارات السلوك والأداء للنواة
├── render/
│   └── gl_view.py               # رندر OpenGL 3.3 خارج الشاشة باستخدام GLFW وctypes
├── preview/
│   ├── preview.ts / preview.js  # واجهة إعادة تصدير لمحرك lempo-runtime
│   ├── canvas_renderer.ts / .js # fallback للرسم على Canvas، منفصل عن المحاكاة
│   ├── main.ts / main.js        # بدء المعاينة ومزامنة التأثير
│   ├── three_scene.ts / .js     # مشهد 3D باستخدام Three.js
│   ├── pixi_scene.ts / .js      # مشهد 2D باستخدام PixiJS
│   ├── viewport/
│   │   ├── Viewport.ts / .js             # العقد المشترك للـviewport والأحداث والبيانات
│   │   ├── ViewportController.ts / .js    # تبديل الـviewport وامتلاك حلقة الرسم
│   │   ├── QualityManager.ts / .js       # درجات الجودة ومقياس الرسم التكيفي
│   │   ├── StatsHUD.ts / .js              # عرض إحصاءات الأداء بمعدل محدود
│   │   ├── Transport.ts / .js             # JSON Lines وWebSocket وHTTP polling
│   │   ├── pixi/
│   │   │   └── PixiViewport.ts / .js       # Pixi ParticleContainer، تحريك/تكبير، gizmo وtrails
│   │   └── three/
│   │       └── ThreeViewport.ts / .js     # WebGL وOrbitControls وTransformControls وViewHelper
│   ├── preview.html             # قالب صفحة المعاينة
│   ├── live_bundle.js           # حزمة JavaScript للمعاينة
│   ├── live_effect.html         # صفحة معاينة مستقلة مضمّنة الموارد
│   ├── last_effect.json         # آخر تأثير يكتبه المحرر للمزامنة الحية
│   └── test_*.mjs / test_server.py
├── lempo-runtime/
│   ├── src/                     # محمّل التأثير ومحرك محاكاة TS ورياضيات trails
│   └── test_loader.mjs          # اختبار محمّل runtime
├── contracts/
│   ├── contracts.json           # مصدر العقود المشترك
│   └── gen/                     # ملفات Python/C++/TypeScript المولّدة
├── tests/                       # اختبارات المحرر والعقود والمحاكاة وtrails
├── bench/
│   ├── bench_cores.py           # قياس نواة المحاكاة
│   ├── bench_preview.py         # قياسات مراحل العرض الحالية
│   ├── bench_current_viewport.py # قياس مشاهد الـviewport الفعلية
│   ├── baseline-viewport.json   # خط أساس Explosion/Fire/Rain/Snow في 2D و3D
│   └── BASELINE.md              # خطوط أساس أقدم للنواة والمعاينة
├── tools/
│   ├── rebuild_app.py           # بناء التطبيق وإجراء smoke boot وإعادة إنشاء الاختصار
│   ├── spike_viewport_bridge.py # Spike A: DPG + pywebview وقياس JSON Lines
│   ├── build_preview.py         # إنشاء حزمة المعاينة
│   ├── generate_contracts.py    # توليد وفحص العقود
│   ├── make_icon.py             # إعداد الأيقونات
│   └── patch_*.py               # أدوات ترقية/تعديل الإكستنشن
├── packaging/
│   └── LempoParticleEditor.spec # إعداد PyInstaller للنسخة one-file
├── assets/                      # الأيقونات وقوالب trails المضمّنة
├── presets/                     # أمثلة تأثيرات trails بصيغة التصدير
├── AdvancedParticleEmitter.json # إكستنشن GDevelop
├── sample_*.json                # أمثلة التأثيرات
├── README.md                    # استخدام التطبيق وخصائصه
├── PROGRESS.md                  # سجل العمل ونتائج المراحل
└── LEMPO_VIEWPORT_MIGRATION_PLAN.md
```

توجد مخرجات محلية مثل `particle_core.pyd` و`dist/` و`node_modules/` أثناء البناء، لكنها مخرجات وليست مصادر المشروع.

## 2) المكونات ومسؤولياتها

| المكوّن | المسؤولية الحالية |
|---|---|
| `editor/studio_imgui.py` | واجهة Dear PyGui، المحرر والـinspector، اختيار وضع 2D/3D، عرض الجسيمات، تفاعل الفأرة والاختصارات، undo/redo، والتصدير. يبدأ `ViewportBridge` افتراضيًا مع `LEMPO_VIEWPORT=web`؛ يظل `legacy` متاحًا مؤقتًا كخيار. يستقبل تحريك gizmo من المضيف ويحدّث موضع المعاينة في `APP.emitter2d` أو `APP.emitter_pos` ويعرضه تحت قسم Emitter؛ الموضع للمعاينة ولا يدخل في JSON التصدير. يوفّر Play/Pause وRestart للمحاكيين، ويضم أحداث لوحة المفاتيح القادمة من viewport إلى معالجة التنقل والاختصارات، مع حفظ حالة الإيقاف عند إعادة فتح المضيف. يمرّر `--viewport-host` للمضيف كعملية فرعية. |
| `editor/viewport_bridge.py` | يدير عملية viewport-host وأنابيب JSON Lines، ويرسل setEffect/patch/transport/tool/view/quality بأرقام تسلسلية، ويتضمن خيار `trailOnly` في إعداد العرض. يرحّل أيضًا keyDown/keyUp من صفحة viewport إلى المحرر. يتيح callbacks لأحداث ready وemitterMoved وpick وstats وerror وخروج العملية. يستدعيه `studio_imgui.py` خلف `LEMPO_VIEWPORT=web`؛ patches التجميعية محدودة بـ30 رسالة/ثانية. |
| `editor/viewport_host.py` | يحمّل `preview/live_effect.html` داخل pywebview، يمرر رسائل المحرر إلى حدث JavaScript `lempo-viewport-message`، ويكتب رسائل الصفحة القادمة عبر `window.pywebview.api.send_message` إلى stdout بصيغة JSON Lines. يراقب EOF على stdin ويغلق النافذة عند انتهاء عملية المحرر. |
| `editor/particle_studio.py` | القيم الافتراضية والقوالب والتحقق ومحاكاة Python، والمنطق الذي تستخدمه واجهة Tk الاحتياطية. |
| `editor/raster_view.py` و`render/gl_view.py` | يقدّمان مسار raster اختياريًا: GLFW/OpenGL يرسم خارج الشاشة ثم تُرفع صورة إلى DPG. يبقى رسم الخلفيات والأدلة والتفاعل في طبقة DPG. عند تعذر المسار أو عدم انطباقه يستمر الرسم بالـdrawlist. |
| `core/particle_core.cpp` | تنفيذ C++ اختياري لمحاكاة الجسيمات. يستخدمه المحرر متى توفرت الوحدة الأصلية؛ توجد محاكاة Python كمسار احتياطي. |
| `preview/` | معاينة المتصفح مع محوّلات Three.js وPixiJS وCanvas. `preview.ts` يعيد تصدير محرك المحاكاة من `lempo-runtime`، والمحرك يسلّم بيانات الجسيمات عبر typed arrays معاد استخدامها؛ `canvas_renderer.ts` يعزل fallback الرسم على Canvas. `viewport/` يضم العقد والمتحكم ومدير الجودة وHUD ووسائط النقل، إضافة إلى محوّلي `ThreeViewport` و`PixiViewport`. محوّل Three.js يستخدم Orbit/TransformControls وViewHelper وInstancedMesh buckets كسولة ومخازن trails معاد استخدامها. محوّل Pixi يستخدم `ParticleContainer` لكل شكل، pan/zoom وgizmo وأدلة zone/cone ثنائية الأبعاد يعاد رسمها عند تغير الإعدادات أو الموضع أو الحجم، إضافة إلى quad meshes ديناميكية للـtrails. `ViewportController` يملك حلقة الرسم الواحدة ويبدل المحوّلات. صفحة `live_effect.html` مجمعة دون جلب مكتبات عبر الشبكة؛ في وضع `?transport=bridge` يركّب `main.ts` المحوّل المناسب عبر المتحكم ويطبّق رسائل setEffect/patch/view/transport عليه، ويرسل إحداثيات gizmo وأحداث لوحة المفاتيح إلى المحرر؛ أما المعاينة العادية فتحتفظ بمسار ThreeScene/PixiScene وpolling لـ`last_effect.json`.
| `AdvancedParticleEmitter.json` | تنفيذ الإكستنشن داخل GDevelop، ويستهلك التأثيرات المصدرة. يتطلب الإصدار الحالي GDevelop 5.6.284 أو أحدث لعرض 3D بالمقياس الصحيح. |
| `lempo-runtime/` | مصدر TypeScript مشترك: تحميل/تحقق التأثير، محرك المحاكاة النقي `src/engine.ts`، وحسابات trails النقية `src/trails.ts`. لا يعتمد المحرك على Three.js أو PixiJS؛ الإكستنشن داخل GDevelop ما زال تنفيذًا منفصلًا ولم تكتمل مطابقته. |
| `contracts/` | تعريف مشترك لشكل سجل الجسيمات والأشكال ونسخة التصدير وقيم easing وblend modes؛ الملفات داخل `contracts/gen/` مولّدة. |

### مسار رسم الـviewport الحالي

1. `studio_imgui.py` يحدّث المحاكاة لكل إطار، باستخدام C++ عند توفره أو Python كبديل.
2. إذا كان raster متاحًا وينطبق على المشهد، يرسم `raster_view.py` طبقة الجسيمات في صورة OpenGL؛ ثم يرسم DPG الأدلة وواجهات التحكم فوقها.
3. عند عدم استخدام raster، يرسم DPG الجسيمات ومكونات المشهد عبر drawlist مباشرة. trails تظهر في طبقة الـviewport ولا تستخدم مسار raster نفسه.
4. واجهة Dear PyGui تحتوي مؤقتًا على مسارات عرض قديمة لأغراض الرجوع. الوضع `LEMPO_VIEWPORT=web` أصبح الافتراضي ويبدأ `studio_imgui.py` المضيف كعملية فرعية ويرسل التعديلات إليه عبر `ViewportBridge`؛ يستقبل المضيف رسائل الصفحة ويرحّلها عبر JSON Lines. عند إغلاق نافذة المضيف يظهر خيار إعادة فتحها. اكتمل تكامل bridge في Phase 3، وتوافق المحرر في Phase 4، وبوابات الأداء والتكافؤ في Phase 5. Phase 6 تزيل مسارات العرض القديمة بعد التحقق من الاعتماديات. الـvignette تحسين اختياري غير مطبق. تفاصيل الأداء في `docs/viewport-performance.md`.

## 3) الإصدارات والعقود

- `contracts/contracts.json` يحدد صيغة التصدير `1.2`، وحقول سجل الجسيمات (22 حقلًا)، وترتيب الأشكال الاثني عشر، ونافذة morph من `0.25` إلى `0.75`.
- يستخدم `package.json` الآن `three 0.185.1` لمعاينة المتصفح لمطابقة GDevelop 5.6.284، مع `pixi.js ^8.21.0` وTypeScript وesbuild. نسخة Pixi للمعاينة ما زالت مختلفة عن GDevelop (7.4.2) لحين قرار توافق مستقل.
- الحد الأدنى المدعوم من الإكستنشن هو GDevelop 5.6.284؛ إصدار GDJS هذا يستخدم Three.js runtime `0.185.1` وPixiJS `7.4.2`. نتيجة الفحص والمصادر الرسمية مسجلة في `docs/viewport-migration-notes.md`.
- `lempo-runtime/` (إصدار الحزمة `1.0.0`) يحتوي الآن محمّلًا typed ومحرك محاكاة TypeScript مشتركًا للمعاينة، مع رياضيات trails. المحاكاة داخل `AdvancedParticleEmitter.json` ما زالت منفصلة؛ مطابقتها ومشاركة التنفيذ معها ما زالت ضمن أعمال Phase 1 اللاحقة. المحمّل نفسه لا يحفظ حاليًا كل حقول runtime مثل seed وfields وtrails.

## 4) البناء والتشغيل

### التطوير

```powershell
python editor/studio_imgui.py
```

### بناء Windows

```powershell
python tools/rebuild_app.py
```

يبني السكربت نواة C++ عند الحاجة، ثم يحزم التطبيق بواسطة `packaging/LempoParticleEditor.spec`، ويجري smoke boot، ويعيد إنشاء اختصار Windows. الحزمة تتضمن ملفات المعاينة والأصول و`render/` ومكتبتي Three.js وPixiJS وملفات GLFW المتاحة. إعداد PyInstaller يتضمن `viewport_host` و`webview` لاختبار `--viewport-host`.

لاستخدام مسار `--viewport-host` في بيئة بناء جديدة، يجب تثبيت اعتماد pywebview قبل البناء. على Windows، Spike B يجبر EdgeChromium ويحتاج WebView2 Runtime و.NET Framework 4.6.2 أو أحدث. فتح `preview/live_effect.html` في المتصفح الافتراضي عند تعذر WebView2 موثق كـfallback، لكن تشغيله تلقائيًا لم يُنفذ بعد.

## 5) القياس وخطة ترحيل الـviewport

- `tools/spike_viewport_bridge.py`: تشغيل DPG مع عملية pywebview فرعية وقياس round-trip JSON Lines. نتيجة Spike A: وسيط `0.259 ms` وp95 `31.046 ms` من 100 عينة.
- `editor/viewport_host.py`: مضيف EdgeChromium عبر `--viewport-host`، يعرض صفحة المعاينة ويرحّل رسائل JSON Lines ثنائي الاتجاه؛ يتطلب WebView2 على Windows.
- `bench/bench_current_viewport.py`: يعيد قياس القوالب الأربعة في وضعَي 2D و3D، ويكتب إلى `bench/baseline-viewport.json`. خط الأساس الحالي: p50 للإطار `16.528–16.560 ms` وp95 `16.814–17.077 ms` على الجهاز المسجل داخل ملف JSON.
- Dear PyGui لا يوفّر عداد GPU draw calls؛ لذلك `draw_calls` في خط الأساس `null` وعدد drawlist commands مجرد proxy موضح في التقرير.
- مراحل نقل الـviewport والتوافق والأداء المتبقية موثقة في `LEMPO_VIEWPORT_MIGRATION_PLAN.md`، ونتائج الاستكشاف في `docs/viewport-migration-notes.md`.

## 6) تدفق البيانات المبسّط

```text
contracts/contracts.json ──generate_contracts.py──> contracts/gen/*
core/particle_core.cpp ──build_core.py──> particle_core.pyd
                                                │
editor/studio_imgui.py ──step()─────────────────┤
  ├─ Dear PyGui drawlist                         ├─ render/raster_view.py + render/gl_view.py (اختياري)
  ├─ preview/last_effect.json ──> preview/live_effect.html
  └─ export JSON ──> AdvancedParticleEmitter.json ──> GDevelop

editor/ + core/ + render/ + preview/ + assets/ + presets/
    └── packaging/LempoParticleEditor.spec ──PyInstaller──> dist/LempoParticleEditor.exe
```
