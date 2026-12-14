/* =====================================================================
   ALHABIB AI — Data Layer
   ---------------------------------------------------------------------
   Three strictly separated data sources (never mixed):
     A. REFERENCE  – public / reference information about the complex
                     (only what was provided; marked "pending verification")
     B. REVIEWS    – patient feedback. In this build:
                       • ILLUSTRATIVE samples (written for the demo, NOT real)
                       • USER-IMPORTED CSV rows (stored locally, unverified)
                     No verified public reviews are bundled.
     C. DEMO       – simulated KPIs, operations, insurance, revenue.
   Every record carries: source, date, dataType, verification.
   No real patient data / PHI is used anywhere.
   ===================================================================== */
(function (global) {
  'use strict';

  /* ---------- deterministic PRNG so demo numbers are stable ---------- */
  function mulberry32(a) {
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const rnd = mulberry32(20261214);
  const jitter = (base, spread) => base + (rnd() * 2 - 1) * spread;
  const r1 = (n) => Math.round(n * 10) / 10;

  const DATA_TYPES = {
    REFERENCE: 'reference',
    ILLUSTRATIVE: 'illustrative',
    IMPORTED: 'imported',
    DEMO: 'demo'
  };
  const VERIFICATION = {
    PENDING: 'pending',        // reference info awaiting confirmation from the complex
    NOT_REAL: 'not_real',      // written for the demo
    UNVERIFIED: 'unverified',  // imported by the user, origin not verified by the app
    SIMULATED: 'simulated'     // generated demo numbers
  };

  const DEMO_SOURCE = 'ALHABIB AI demo generator (simulated)';
  const GENERATED_ON = '2026-12-14';

  /* =================================================================
     A. REFERENCE DATA
     ================================================================= */
  const organization = {
    nameAr: 'مجمع الحبيب الطبي ومركز جراحة اليوم الواحد',
    nameEn: 'Alhabib Medical Complex & One Day Surgery Center',
    cityAr: 'بريدة – منطقة القصيم',
    cityEn: 'Buraydah – Qassim Region',
    website: 'https://alhabibclinics.net',
    maps: 'https://maps.app.goo.gl/MUZDAoqRNffbCa486',
    source: 'Project brief (links supplied by the presenter)',
    date: GENERATED_ON,
    dataType: DATA_TYPES.REFERENCE,
    verification: VERIFICATION.PENDING,
    noteAr: 'تعذّر الوصول إلى الموقع الرسمي أثناء بناء النموذج؛ لذلك لم تُدرج أرقام هواتف أو ساعات عمل. يجب استكمالها من المجمع مباشرة.',
    noteEn: 'The official website could not be reached while building this demo, so no phone numbers or working hours are included. They must be supplied by the complex.'
  };

  // Departments: an ILLUSTRATIVE administrative grouping typical of a
  // multi-specialty complex with a day-surgery center. Must be verified
  // against the complex's published services before any real use.
  const departments = [
    { id: 'surgery',  ar: 'الجراحة العامة وجراحة اليوم الواحد', en: 'General & Day Surgery',   icon: 'scissors',
      kw: ['جراحة','عملية','منظار','فتق','مرارة','surgery','operation','hernia','gallbladder','laparoscopic'] },
    { id: 'ortho',    ar: 'العظام',                          en: 'Orthopedics',               icon: 'bone',
      kw: ['عظام','ركبة','ظهر','كسر','مفصل','كتف','bone','knee','back pain','fracture','joint','shoulder'] },
    { id: 'obgyn',    ar: 'النساء والولادة',                  en: 'Obstetrics & Gynecology',   icon: 'baby',
      kw: ['حمل','ولادة','نساء','متابعة حمل','pregnan','gyne','obstetric','prenatal'] },
    { id: 'peds',     ar: 'طب الأطفال',                       en: 'Pediatrics',                icon: 'smile',
      kw: ['طفل','أطفال','رضيع','ابني','بنتي','child','kid','baby','pediatric','infant'] },
    { id: 'derm',     ar: 'الجلدية والتجميل',                 en: 'Dermatology & Aesthetics',  icon: 'sparkles',
      kw: ['جلد','بشرة','حبوب','شعر','ليزر','تجميل','skin','acne','hair','laser','cosmetic','derma'] },
    { id: 'ent',      ar: 'الأنف والأذن والحنجرة',            en: 'ENT',                       icon: 'ear',
      kw: ['أذن','أنف','حنجرة','لوز','جيوب','ear','nose','throat','tonsil','sinus'] },
    { id: 'eye',      ar: 'العيون',                          en: 'Ophthalmology',             icon: 'eye',
      kw: ['عين','عيون','نظر','eye','vision','sight'] },
    { id: 'dental',   ar: 'الأسنان',                          en: 'Dental',                    icon: 'smile-plus',
      kw: ['سن','أسنان','ضرس','لثة','تقويم','tooth','teeth','dental','gum','braces'] },
    { id: 'internal', ar: 'الباطنية',                         en: 'Internal Medicine',         icon: 'heart-pulse',
      kw: ['باطنية','سكر','ضغط','معدة','قولون','diabetes','blood pressure','stomach','internal','colon'] },
    { id: 'diag',     ar: 'المختبر والأشعة',                  en: 'Laboratory & Radiology',    icon: 'scan-line',
      kw: ['تحليل','تحاليل','أشعة','مختبر','سونار','lab','test','x-ray','xray','radiology','ultrasound','scan'] }
  ].map(d => Object.assign(d, {
    source: 'Illustrative structure for the demo',
    date: GENERATED_ON,
    dataType: DATA_TYPES.ILLUSTRATIVE,
    verification: VERIFICATION.PENDING
  }));

  /* =================================================================
     C. DEMO DATA — monthly KPIs per department (12 months)
     ================================================================= */
  const months = [];
  for (let i = 11; i >= 0; i--) {
    const d = new Date(2026, 10 - i, 1); // ends Nov 2026
    months.push(d.toISOString().slice(0, 7));
  }

  // department profile: base values that make the story coherent
  const profile = {
    surgery:  { sat: 86, wait: 24, res: 88, ns: 7,  ret: 64, appts: 620, rev: 2400, comp: 16 },
    ortho:    { sat: 80, wait: 38, res: 81, ns: 11, ret: 58, appts: 540, rev: 620,  comp: 22 },
    obgyn:    { sat: 83, wait: 33, res: 85, ns: 9,  ret: 72, appts: 710, rev: 540,  comp: 20 },
    peds:     { sat: 78, wait: 41, res: 79, ns: 13, ret: 69, appts: 820, rev: 320,  comp: 28 },
    derm:     { sat: 84, wait: 27, res: 86, ns: 15, ret: 61, appts: 560, rev: 480,  comp: 15 },
    ent:      { sat: 81, wait: 31, res: 83, ns: 10, ret: 55, appts: 430, rev: 410,  comp: 14 },
    eye:      { sat: 85, wait: 29, res: 87, ns: 9,  ret: 57, appts: 390, rev: 450,  comp: 11 },
    dental:   { sat: 79, wait: 35, res: 80, ns: 17, ret: 63, appts: 760, rev: 380,  comp: 25 },
    internal: { sat: 77, wait: 44, res: 78, ns: 12, ret: 70, appts: 880, rev: 290,  comp: 30 },
    diag:     { sat: 82, wait: 22, res: 84, ns: 6,  ret: 50, appts: 950, rev: 210,  comp: 12 }
  };

  const monthly = []; // one record per dept × month
  departments.forEach(dep => {
    const p = profile[dep.id];
    months.forEach((m, idx) => {
      const trend = idx / 11;                    // gentle improvement over the year
      const season = Math.sin((idx / 12) * Math.PI * 2) * 1.5;
      const appts = Math.round(jitter(p.appts * (0.92 + 0.12 * trend), p.appts * 0.05));
      const noShow = r1(Math.max(3, jitter(p.ns - 1.2 * trend + season * 0.4, 1.1)));
      const attended = Math.round(appts * (1 - noShow / 100));
      monthly.push({
        dept: dep.id,
        month: m,
        satisfaction: r1(Math.min(97, jitter(p.sat + 4 * trend - season * 0.5, 1.6))),
        waitMin: r1(Math.max(10, jitter(p.wait - 5 * trend + season, 2.4))),
        resolution: r1(Math.min(99, jitter(p.res + 5 * trend, 2))),
        noShow,
        retention: r1(Math.min(95, jitter(p.ret + 3 * trend, 1.8))),
        appointments: appts,
        attended,
        capacity: Math.round(p.appts * 1.18),
        avgVisitValue: Math.round(jitter(p.rev, p.rev * 0.04)),
        complaints: Math.max(2, Math.round(jitter(p.comp - 4 * trend, 3))),
        source: DEMO_SOURCE, date: m + '-28',
        dataType: DATA_TYPES.DEMO, verification: VERIFICATION.SIMULATED
      });
    });
  });

  /* ---------- Operations: hourly demand vs capacity (typical weekday) ---------- */
  const hours = ['08','09','10','11','12','13','14','15','16','17','18','19','20','21'];
  const hourly = hours.map((h, i) => {
    const peak = Math.exp(-Math.pow(i - 2.5, 2) / 4) * 95 + Math.exp(-Math.pow(i - 10, 2) / 3) * 80;
    return {
      hour: h,
      arrivals: Math.round(30 + peak + jitter(0, 6)),
      capacity: (i >= 5 && i <= 7) ? 70 : 110,  // midday shift change dip
      registrationMin: r1(4 + peak / 22 + jitter(0, 0.6))
    };
  });

  const doctorSchedule = departments.map(d => ({
    dept: d.id,
    booked: Math.round(jitter(84, 9)),
    idleGapMin: Math.round(jitter(42, 18)),
    overrunMin: Math.round(jitter(19, 10)),
    lateStartMin: Math.round(jitter(11, 6))
  }));

  const receptionShifts = [
    { id: 'morning', ar: 'الفترة الصباحية', en: 'Morning shift', regMin: 6.8, queuePeak: 23, accuracy: 96.1, calls: 410, answered: 82 },
    { id: 'midday',  ar: 'فترة التسليم (الظهر)', en: 'Handover (midday)', regMin: 9.4, queuePeak: 31, accuracy: 92.4, calls: 260, answered: 68 },
    { id: 'evening', ar: 'الفترة المسائية', en: 'Evening shift', regMin: 7.6, queuePeak: 27, accuracy: 95.0, calls: 380, answered: 77 }
  ];

  const bottlenecks = [
    { id: 'b1', stage: 'registration', severity: 'high',
      ar: 'تكدس الاستقبال 9–11 صباحاً', en: 'Reception congestion 9–11 AM',
      causeAr: 'تزامن ذروة الوصول مع التحقق اليدوي من التأمين وتحديث البيانات.',
      causeEn: 'Arrival peak coincides with manual insurance checks and data updates.',
      fixAr: 'تسجيل مسبق رقمي قبل الموعد بـ24 ساعة + مسار سريع للمرضى المسجلين مسبقاً.',
      fixEn: 'Digital pre-registration 24h ahead + fast lane for pre-registered patients.',
      kpiAr: 'زمن التسجيل < 5 دقائق', kpiEn: 'Registration time < 5 min' },
    { id: 'b2', stage: 'waiting', severity: 'high',
      ar: 'فجوة تسليم الورديات (1–3 ظهراً)', en: 'Shift handover gap (1–3 PM)',
      causeAr: 'انخفاض السعة أثناء تغيير الورديات مع استمرار الطلب.',
      causeEn: 'Capacity drops during shift change while demand continues.',
      fixAr: 'ورديات متداخلة 30 دقيقة وجدولة مواعيد أخف في نافذة التسليم.',
      fixEn: '30-minute overlapping shifts and lighter booking in the handover window.',
      kpiAr: 'انتظار الظهيرة < 25 دقيقة', kpiEn: 'Midday wait < 25 min' },
    { id: 'b3', stage: 'consultation', severity: 'medium',
      ar: 'تجاوز مدة الكشف وتأخر بدء العيادات', en: 'Consultation overruns & late clinic starts',
      causeAr: 'قوالب مواعيد موحدة لا تميّز بين الزيارة الأولى والمتابعة.',
      causeEn: 'Uniform slot templates that do not separate new vs follow-up visits.',
      fixAr: 'قوالب مواعيد حسب نوع الزيارة ومراقبة يومية لوقت بدء العيادة.',
      fixEn: 'Visit-type slot templates and daily clinic start-time monitoring.',
      kpiAr: 'بدء العيادة في الموعد ≥ 90%', kpiEn: 'On-time clinic start ≥ 90%' },
    { id: 'b4', stage: 'payment', severity: 'medium',
      ar: 'انتظار موافقات التأمين عند الدفع', en: 'Insurance approvals pending at checkout',
      causeAr: 'طلب الموافقة بعد الكشف بدلاً من قبله للإجراءات المتوقعة.',
      causeEn: 'Approval requested after consultation instead of before for expected procedures.',
      fixAr: 'طلب موافقة استباقي للإجراءات الشائعة ولوحة متابعة للطلبات المعلقة.',
      fixEn: 'Pre-emptive approval for common procedures and a pending-request board.',
      kpiAr: 'زمن الموافقة < 30 دقيقة', kpiEn: 'Approval time < 30 min' },
    { id: 'b5', stage: 'booking', severity: 'low',
      ar: 'مكالمات حجز غير مُجابة', en: 'Unanswered booking calls',
      causeAr: 'ذروة الاتصالات تتزامن مع ذروة الاستقبال الحضوري.',
      causeEn: 'Call peaks overlap with walk-in reception peaks.',
      fixAr: 'فصل مركز الاتصال عن مكتب الاستقبال + حجز ذاتي عبر واتساب/الويب.',
      fixEn: 'Separate call handling from the front desk + WhatsApp/web self-booking.',
      kpiAr: 'نسبة الرد ≥ 90%', kpiEn: 'Answer rate ≥ 90%' }
  ];

  /* ---------- Insurance (payers anonymised as Payer A–F) ---------- */
  const payers = ['A', 'B', 'C', 'D', 'E', 'F'].map((p, i) => ({
    id: p,
    ar: 'شركة تأمين ' + ['أ','ب','ج','د','هـ','و'][i],
    en: 'Payer ' + p,
    pending: Math.round(jitter([46, 38, 27, 19, 14, 9][i], 4)),
    claims: Math.round(jitter([1200, 980, 760, 520, 410, 260][i], 40)),
    rejectionRate: r1(jitter([6.4, 9.8, 5.1, 12.3, 7.2, 4.6][i], 0.6)),
    approvalHours: r1(jitter([3.2, 5.6, 2.4, 7.9, 4.1, 2.1][i], 0.4))
  }));

  const insuranceMonthly = months.map((m, idx) => ({
    month: m,
    approvalHours: r1(Math.max(2, jitter(6.2 - idx * 0.18, 0.5))),
    rejected: Math.round(jitter(168 - idx * 4, 10)),
    pending: Math.round(jitter(170 - idx * 3, 12))
  }));

  const rejectionReasons = [
    { id: 'docs',     ar: 'نقص المستندات الطبية الداعمة', en: 'Missing supporting medical documentation', share: 28 },
    { id: 'coding',   ar: 'أخطاء الترميز (ICD/CPT)',      en: 'Coding errors (ICD/CPT)',                 share: 22 },
    { id: 'preauth',  ar: 'عدم وجود موافقة مسبقة',        en: 'No prior authorization',                  share: 19 },
    { id: 'eligible', ar: 'عدم أهلية / انتهاء الوثيقة',    en: 'Eligibility / expired policy',            share: 14 },
    { id: 'limit',    ar: 'تجاوز حد التغطية',             en: 'Coverage limit exceeded',                 share: 10 },
    { id: 'dup',      ar: 'مطالبة مكررة',                en: 'Duplicate claim',                         share: 7 }
  ];

  const insuranceBottlenecks = [
    { ar: 'التحقق اليدوي من الأهلية عند الاستقبال', en: 'Manual eligibility check at reception',
      impactAr: 'يضيف 3–5 دقائق لكل مريض مؤمَّن ويزيد التكدس.', impactEn: 'Adds 3–5 minutes per insured patient and increases queues.',
      recAr: 'التحقق الآلي من الأهلية قبل يوم من الموعد عبر منصة التأمين المعتمدة.', recEn: 'Automated eligibility check one day ahead via the approved insurance platform.', priority: 'high' },
    { ar: 'إعادة إرسال المطالبات المرفوضة يدوياً', en: 'Manual resubmission of rejected claims',
      impactAr: 'تأخر التحصيل وتراكم المطالبات المرفوضة.', impactEn: 'Delayed collection and growing rejected-claim backlog.',
      recAr: 'قائمة عمل يومية مرتبة حسب القيمة وسبب الرفض مع قوالب تصحيح جاهزة.', recEn: 'Daily worklist sorted by value and reason with ready correction templates.', priority: 'high' },
    { ar: 'جودة التوثيق الطبي والترميز', en: 'Clinical documentation & coding quality',
      impactAr: 'نصف أسباب الرفض تقريباً مرتبطة بالتوثيق والترميز.', impactEn: 'About half of rejection reasons relate to documentation and coding.',
      recAr: 'مراجعة ترميز قبل الإرسال وتدريب ربع سنوي للأطباء والمرمّزين.', recEn: 'Pre-submission coding review and quarterly training for doctors and coders.', priority: 'medium' }
  ];

  /* ---------- Patient journey ---------- */
  const journey = [
    { id: 'awareness', icon: 'megaphone', ar: 'الوعي', en: 'Awareness', friction: 32, dropoff: 0, sat: 78,
      issuesAr: ['محدودية المعلومات الواضحة عن الخدمات والأسعار التقديرية', 'ضعف الحضور في نتائج البحث المحلية'],
      issuesEn: ['Limited clear information on services and indicative prices', 'Weak presence in local search results'],
      delaysAr: ['المريض يتصل للاستفسار بدل إيجاد المعلومة رقمياً'], delaysEn: ['Patients call to ask instead of finding info online'],
      recAr: 'صفحات خدمات واضحة لكل تخصص + إدارة ملف Google Business والرد على المراجعات.',
      recEn: 'Clear per-specialty service pages + manage the Google Business profile and reply to reviews.',
      kpiAr: 'زيارات صفحات الخدمات ونسبة التحويل للحجز', kpiEn: 'Service page visits and booking conversion' },
    { id: 'booking', icon: 'calendar-check', ar: 'الحجز', en: 'Booking', friction: 64, dropoff: 18, sat: 71,
      issuesAr: ['صعوبة الوصول هاتفياً في أوقات الذروة', 'عدم وضوح المواعيد المتاحة'],
      issuesEn: ['Hard to reach by phone at peak times', 'Available slots are unclear'],
      delaysAr: ['انتظار على الهاتف', 'عدم وجود حجز ذاتي'], delaysEn: ['Phone hold times', 'No self-service booking'],
      recAr: 'حجز ذاتي عبر الويب/واتساب + معاودة اتصال آلية للمكالمات الفائتة.',
      recEn: 'Web/WhatsApp self-booking + automatic call-back for missed calls.',
      kpiAr: 'نسبة الرد على المكالمات، نسبة الحجز الرقمي', kpiEn: 'Call answer rate, digital booking share' },
    { id: 'arrival', icon: 'map-pin', ar: 'الوصول', en: 'Arrival', friction: 38, dropoff: 4, sat: 80,
      issuesAr: ['صعوبة المواقف في أوقات الذروة', 'لافتات إرشادية غير كافية'],
      issuesEn: ['Parking pressure at peak times', 'Insufficient wayfinding signs'],
      delaysAr: ['البحث عن موقف', 'السؤال عن مكان العيادة'], delaysEn: ['Searching for parking', 'Asking where the clinic is'],
      recAr: 'رسالة تذكير تتضمن رابط الموقع وإرشادات الوصول ورقم الطابق/العيادة.',
      recEn: 'Reminder message with map link, arrival tips and floor/clinic number.',
      kpiAr: 'نسبة الوصول في الموعد', kpiEn: 'On-time arrival rate' },
    { id: 'registration', icon: 'clipboard-list', ar: 'التسجيل', en: 'Registration', friction: 72, dropoff: 3, sat: 68,
      issuesAr: ['طوابير الاستقبال', 'تكرار طلب البيانات', 'تحقق يدوي من التأمين'],
      issuesEn: ['Reception queues', 'Repeated data requests', 'Manual insurance verification'],
      delaysAr: ['تسجيل ورقي/يدوي', 'نقص الكادر في الذروة'], delaysEn: ['Paper/manual registration', 'Understaffing at peak'],
      recAr: 'تسجيل مسبق رقمي وأكشاك تسجيل ذاتي وتحقق آلي من الأهلية.',
      recEn: 'Digital pre-registration, self check-in kiosks and automated eligibility checks.',
      kpiAr: 'متوسط زمن التسجيل', kpiEn: 'Average registration time' },
    { id: 'waiting', icon: 'hourglass', ar: 'الانتظار', en: 'Waiting', friction: 81, dropoff: 6, sat: 61,
      issuesAr: ['طول وقت الانتظار', 'غياب المعلومة عن الدور المتوقع'],
      issuesEn: ['Long waiting time', 'No visibility of expected turn'],
      delaysAr: ['تأخر بدء العيادة', 'تجاوز مدة الكشف', 'فجوة تسليم الورديات'], delaysEn: ['Late clinic start', 'Consultation overrun', 'Shift handover gap'],
      recAr: 'شاشة/رسالة بالدور المتوقع وإدارة ذكية للطابور وقوالب مواعيد حسب نوع الزيارة.',
      recEn: 'Expected-turn screen/SMS, smart queueing and visit-type slot templates.',
      kpiAr: 'متوسط الانتظار، نسبة من انتظر > 30 دقيقة', kpiEn: 'Average wait, share waiting > 30 min' },
    { id: 'consultation', icon: 'stethoscope', ar: 'الكشف', en: 'Consultation', friction: 29, dropoff: 0, sat: 86,
      issuesAr: ['شعور بعض المرضى بقصر وقت الشرح'], issuesEn: ['Some patients feel explanations are rushed'],
      delaysAr: ['ضغط الجدول'], delaysEn: ['Schedule pressure'],
      recAr: 'ملخص زيارة مكتوب للمريض وتعليمات واضحة بعد الكشف.',
      recEn: 'Written visit summary and clear post-visit instructions for the patient.',
      kpiAr: 'رضا المريض عن الشرح', kpiEn: 'Satisfaction with explanation' },
    { id: 'payment', icon: 'credit-card', ar: 'الدفع', en: 'Payment', friction: 57, dropoff: 2, sat: 70,
      issuesAr: ['انتظار موافقة التأمين', 'عدم وضوح التكلفة المتوقعة'],
      issuesEn: ['Waiting for insurance approval', 'Unclear expected cost'],
      delaysAr: ['طلب الموافقة بعد الكشف'], delaysEn: ['Approval requested after consultation'],
      recAr: 'موافقات استباقية وتقدير تكلفة قبل الإجراء ودفع رقمي.',
      recEn: 'Pre-emptive approvals, cost estimate before procedures and digital payment.',
      kpiAr: 'زمن الدفع والموافقة', kpiEn: 'Payment and approval time' },
    { id: 'followup', icon: 'message-circle-heart', ar: 'المتابعة', en: 'Follow-up', friction: 54, dropoff: 27, sat: 69,
      issuesAr: ['لا توجد متابعة منهجية بعد الزيارة', 'نسيان مواعيد المتابعة'],
      issuesEn: ['No systematic post-visit follow-up', 'Follow-up appointments forgotten'],
      delaysAr: ['غياب التذكير الآلي'], delaysEn: ['No automated reminders'],
      recAr: 'تذكير آلي بالمتابعة واستبيان رضا قصير بعد 48 ساعة ومعالجة فورية للتقييمات السلبية.',
      recEn: 'Automated follow-up reminders, short 48h satisfaction survey and fast response to negative feedback.',
      kpiAr: 'نسبة العودة للمتابعة، نسبة الاحتفاظ', kpiEn: 'Follow-up return rate, retention' }
  ].map(s => Object.assign(s, { source: DEMO_SOURCE, date: GENERATED_ON, dataType: DATA_TYPES.DEMO, verification: VERIFICATION.SIMULATED }));

  /* ---------- Revenue growth opportunities ---------- */
  const opportunities = [
    { id: 'noshow', icon: 'calendar-x', impact: 5, ease: 4, priority: 'high',
      ar: 'تقليل عدم الحضور', en: 'Reduce no-shows',
      descAr: 'تذكير آلي متعدد القنوات (قبل 48 و2 ساعة) مع تأكيد/إلغاء بنقرة وقائمة انتظار لملء المواعيد الملغاة.',
      descEn: 'Multi-channel automated reminders (48h & 2h) with one-tap confirm/cancel and a waitlist to refill cancelled slots.',
      problemAr: 'مواعيد مهدرة وسعة غير مستغلة.', problemEn: 'Wasted slots and unused capacity.',
      valueAr: 'استرداد جزء من الزيارات الفائتة شهرياً (انظر المحاكي).', valueEn: 'Recover part of missed visits each month (see simulator).',
      kpiAr: 'نسبة عدم الحضور', kpiEn: 'No-show rate' },
    { id: 'utilization', icon: 'gauge', impact: 4, ease: 3, priority: 'high',
      ar: 'تحسين استغلال المواعيد', en: 'Improve slot utilization',
      descAr: 'قوالب مواعيد حسب نوع الزيارة وإعادة توزيع السعة على ساعات الذروة.',
      descEn: 'Visit-type slot templates and capacity rebalancing toward peak hours.',
      problemAr: 'فجوات خاملة في جداول الأطباء مقابل ازدحام في أوقات أخرى.', problemEn: 'Idle gaps in doctor schedules vs congestion at other times.',
      valueAr: 'زيادة الزيارات دون زيادة الكادر.', valueEn: 'More visits without adding staff.',
      kpiAr: 'نسبة استغلال المواعيد', kpiEn: 'Slot utilization %' },
    { id: 'retention', icon: 'repeat', impact: 4, ease: 4, priority: 'high',
      ar: 'تحسين الاحتفاظ بالمرضى', en: 'Improve patient retention',
      descAr: 'برنامج متابعة بعد الزيارة وتذكير بمواعيد المتابعة الدورية للحالات المزمنة.',
      descEn: 'Post-visit follow-up programme and reminders for periodic chronic-care visits.',
      problemAr: 'فقدان 27% (تجريبي) من المرضى بعد الزيارة الأولى.', problemEn: '27% (demo) of patients lost after the first visit.',
      valueAr: 'زيادة القيمة الدائمة للمريض.', valueEn: 'Higher patient lifetime value.',
      kpiAr: 'نسبة الاحتفاظ لـ12 شهراً', kpiEn: '12-month retention' },
    { id: 'inquiries', icon: 'phone-incoming', impact: 3, ease: 5, priority: 'medium',
      ar: 'تحسين متابعة الاستفسارات', en: 'Improve inquiry follow-up',
      descAr: 'تسجيل كل استفسار (هاتف/واتساب/سوشيال) ومتابعته حتى الحجز خلال 24 ساعة.',
      descEn: 'Log every inquiry (phone/WhatsApp/social) and follow up to booking within 24h.',
      problemAr: 'استفسارات لا تتحول إلى حجوزات بسبب غياب المتابعة.', problemEn: 'Inquiries not converted for lack of follow-up.',
      valueAr: 'رفع معدل التحويل من الاستفسار إلى الحجز.', valueEn: 'Higher inquiry-to-booking conversion.',
      kpiAr: 'معدل تحويل الاستفسارات', kpiEn: 'Inquiry conversion rate' },
    { id: 'marketing', icon: 'target', impact: 3, ease: 3, priority: 'medium',
      ar: 'تحسين التسويق للخدمات', en: 'Smarter service marketing',
      descAr: 'حملات موجهة للخدمات ذات السعة المتاحة (مثل جراحة اليوم الواحد) بناءً على البيانات.',
      descEn: 'Data-driven campaigns for services with spare capacity (e.g., day surgery).',
      problemAr: 'تسويق عام لا يرتبط بالسعة المتاحة.', problemEn: 'Generic marketing not linked to available capacity.',
      valueAr: 'ملء السعة الفائضة بخدمات أعلى قيمة.', valueEn: 'Fill spare capacity with higher-value services.',
      kpiAr: 'تكلفة اكتساب المريض والعائد على الحملة', kpiEn: 'Cost per acquisition and campaign ROI' },
    { id: 'booking', icon: 'smartphone', impact: 4, ease: 3, priority: 'medium',
      ar: 'تطوير تجربة الحجز', en: 'Upgrade booking experience',
      descAr: 'حجز ذاتي وتسجيل مسبق رقمي وتأكيد فوري.', descEn: 'Self-booking, digital pre-registration and instant confirmation.',
      problemAr: 'صعوبة الوصول هاتفياً ومكالمات غير مُجابة.', problemEn: 'Hard to reach by phone; unanswered calls.',
      valueAr: 'تقليل الحجوزات المفقودة وتخفيف الضغط على الاستقبال.', valueEn: 'Fewer lost bookings and lighter front-desk load.',
      kpiAr: 'نسبة الحجز الرقمي ونسبة الرد', kpiEn: 'Digital booking share and answer rate' },
    { id: 'efficiency', icon: 'workflow', impact: 3, ease: 2, priority: 'low',
      ar: 'تحسين كفاءة العمليات', en: 'Operational efficiency',
      descAr: 'أتمتة الموافقات التأمينية ومراجعة الترميز قبل الإرسال.', descEn: 'Automate insurance approvals and pre-submission coding review.',
      problemAr: 'رفض المطالبات وتأخر التحصيل.', problemEn: 'Claim rejections and delayed collection.',
      valueAr: 'تقليل الرفض وتسريع التدفق النقدي.', valueEn: 'Fewer rejections and faster cash flow.',
      kpiAr: 'نسبة الرفض وزمن التحصيل', kpiEn: 'Rejection rate and days to collect' }
  ].map(o => Object.assign(o, { source: 'ALHABIB AI opportunity model (simulated)', date: GENERATED_ON, dataType: DATA_TYPES.DEMO, verification: VERIFICATION.SIMULATED }));

  /* =================================================================
     B. REVIEWS — ILLUSTRATIVE samples (written for the demo, NOT real)
     ================================================================= */
  const illustrativeReviewTexts = [
    ['ar', 'surgery',  5, 'العملية تمت بسهولة والطاقم الطبي محترم جداً، شكراً للدكتور على المتابعة'],
    ['ar', 'internal', 2, 'انتظرت أكثر من ساعة بعد موعدي، الانتظار طويل جداً'],
    ['ar', 'peds',     2, 'الحجز صعب، أتصل كثير وما أحد يرد'],
    ['ar', 'ortho',    1, 'رفض التأمين بعد ما خلصت الكشف وانتظرت الموافقة وقت طويل'],
    ['ar', 'derm',     5, 'الدكتورة ممتازة وشرحت لي كل شيء بوضوح، أنصح فيها'],
    ['ar', 'dental',   2, 'موظف الاستقبال تعامله سيء وما يرد على الأسئلة'],
    ['ar', 'obgyn',    4, 'المكان نظيف ومرتب والممرضات متعاونات'],
    ['ar', 'internal', 3, 'الدكتور جيد لكن التأخير في المواعيد مزعج'],
    ['ar', 'eye',      5, 'خدمة ممتازة وسريعة، ما انتظرت أبداً'],
    ['ar', 'peds',     1, 'تأخير كبير في العيادة والأطفال تعبوا من الانتظار'],
    ['ar', 'diag',     4, 'نتائج التحاليل طلعت بسرعة ووصلتني رسالة'],
    ['ar', 'ent',      2, 'ما أحد تواصل معي بعد العملية للمتابعة'],
    ['ar', 'surgery',  5, 'تجربة جراحة اليوم الواحد ممتازة، دخلت وطلعت نفس اليوم والتنظيم رائع'],
    ['ar', 'dental',   2, 'الأسعار غير واضحة وطلع المبلغ أكثر من المتوقع'],
    ['ar', 'ortho',    3, 'الخدمة عادية، لا سيئة ولا ممتازة'],
    ['ar', 'internal', 1, 'الموعد تأجل بدون إبلاغ مسبق، تجربة سيئة'],
    ['ar', 'obgyn',    2, 'الحمامات غير نظيفة في الدور الثاني'],
    ['ar', 'derm',     2, 'حجزت عن طريق الواتساب وما جاني تأكيد'],
    ['ar', 'peds',     5, 'طبيب الأطفال لطيف جداً مع ابني والتعامل راقي'],
    ['ar', 'dental',   4, 'الطبيب شاطر لكن المواقف زحمة'],
    ['ar', 'internal', 2, 'الاستقبال زحمة وطابور طويل عشان التسجيل'],
    ['ar', 'ortho',    2, 'مشكلة في الموافقة من شركة التأمين أخذت يومين'],
    ['ar', 'eye',      4, 'الكادر محترف والمواعيد منضبطة'],
    ['ar', 'surgery',  4, 'شرح واضح قبل العملية وبعدها، شكراً'],
    ['ar', 'ent',      3, 'الخدمة مقبولة'],
    ['ar', 'diag',     2, 'انتظرت الأشعة وقت طويل والموظف ما وضح السبب'],
    ['ar', 'obgyn',    5, 'متابعة الحمل كانت ممتازة والدكتورة متعاونة'],
    ['ar', 'peds',     2, 'ما في أحد يرد على الهاتف أبداً'],
    ['en', 'surgery',  5, 'Excellent day surgery experience, very organised and the staff were kind'],
    ['en', 'internal', 2, 'Waited almost two hours past my appointment time, very long wait'],
    ['en', 'ortho',    1, 'Insurance approval took forever and the claim was rejected'],
    ['en', 'derm',     5, 'Great doctor, explained everything clearly. Highly recommend'],
    ['en', 'dental',   2, 'The receptionist was rude and unhelpful'],
    ['en', 'peds',     2, 'Impossible to book by phone, nobody answers'],
    ['en', 'obgyn',    4, 'Clean facility and friendly nurses'],
    ['en', 'eye',      3, 'Average experience, nothing special'],
    ['en', 'ent',      2, 'No follow-up call after my procedure'],
    ['en', 'internal', 2, 'Appointment was cancelled without notice'],
    ['en', 'diag',     4, 'Quick lab results, received an SMS the same day'],
    ['en', 'dental',   2, 'Prices were not clear and the bill was higher than expected']
  ];
  const illustrativeReviews = illustrativeReviewTexts.map((r, i) => {
    const d = new Date(2026, 10, 28);
    d.setDate(d.getDate() - Math.floor(i * 8.7 + rnd() * 5));
    return {
      id: 'ILL-' + String(i + 1).padStart(3, '0'),
      lang: r[0], dept: r[1], rating: r[2], text: r[3],
      source: 'Illustrative sample (written for the demo)',
      date: d.toISOString().slice(0, 10),
      dataType: DATA_TYPES.ILLUSTRATIVE,
      verification: VERIFICATION.NOT_REAL
    };
  });

  /* ---------- complaint category knowledge base (analysis rules) ---------- */
  const categories = [
    { id: 'waiting', icon: 'hourglass', ar: 'الانتظار', en: 'Waiting',
      kw: ['انتظار','انتظرت','انتظر','تأخير','تاخير','تأخر','متأخر','ساعة','ساعتين','طابور','طويل','زحمة','wait','waited','waiting','delay','delayed','late','hour','hours','queue','long'],
      impactAr: 'يخفض الرضا مباشرة ويزيد التقييمات السلبية العامة.', impactEn: 'Directly lowers satisfaction and drives public negative reviews.',
      recAr: 'إدارة ذكية للطابور، إشعار بالدور المتوقع، وضبط وقت بدء العيادات.', recEn: 'Smart queueing, expected-turn notifications and on-time clinic starts.',
      kpiAr: 'متوسط الانتظار < 20 دقيقة', kpiEn: 'Average wait < 20 min' },
    { id: 'booking', icon: 'calendar', ar: 'الحجز', en: 'Booking',
      kw: ['حجز','حجزت','موعد','المواعيد','يرد','الهاتف','اتصل','أتصل','تأجل','تأكيد','book','booking','appointment','phone','call','answer','answers','cancelled','canceled','reschedul','confirm'],
      impactAr: 'حجوزات مفقودة وإيرادات ضائعة قبل وصول المريض.', impactEn: 'Lost bookings and revenue before the patient even arrives.',
      recAr: 'حجز ذاتي رقمي، معاودة اتصال آلية، وتأكيد فوري للحجوزات.', recEn: 'Digital self-booking, automatic call-back and instant confirmations.',
      kpiAr: 'نسبة الرد ≥ 90%', kpiEn: 'Answer rate ≥ 90%' },
    { id: 'insurance', icon: 'shield-check', ar: 'التأمين', en: 'Insurance',
      kw: ['تأمين','التأمين','موافقة','الموافقة','مطالبة','رفض','insurance','approval','claim','rejected','coverage','insurer'],
      impactAr: 'تأخر الخدمة وإحباط المريض وتأخر التحصيل.', impactEn: 'Service delays, patient frustration and delayed collection.',
      recAr: 'موافقات استباقية وتحقق آلي من الأهلية قبل الموعد.', recEn: 'Pre-emptive approvals and automated eligibility checks before visits.',
      kpiAr: 'زمن الموافقة < 30 دقيقة', kpiEn: 'Approval time < 30 min' },
    { id: 'reception', icon: 'concierge-bell', ar: 'الاستقبال', en: 'Reception',
      kw: ['استقبال','الاستقبال','موظف','الموظف','التسجيل','تسجيل','reception','receptionist','front desk','registration','check-in','staff at desk'],
      impactAr: 'الانطباع الأول عن المجمع ويؤثر على كامل التجربة.', impactEn: 'First impression of the complex; colours the whole experience.',
      recAr: 'تدريب على خدمة العملاء، تسجيل مسبق، وتوزيع الكادر حسب الذروة.', recEn: 'Customer-service training, pre-registration and peak-based staffing.',
      kpiAr: 'زمن التسجيل < 5 دقائق', kpiEn: 'Registration time < 5 min' },
    { id: 'attitude', icon: 'heart-handshake', ar: 'التعامل', en: 'Staff attitude',
      kw: ['تعامل','تعامله','سيء','وقح','محترم','لطيف','راقي','rude','unhelpful','kind','friendly','respect','attitude','polite'],
      impactAr: 'عامل حاسم في التوصية بالمجمع للآخرين.', impactEn: 'A decisive factor in whether patients recommend the complex.',
      recAr: 'برنامج تميز في الخدمة ومتابعة التقييمات حسب الفريق.', recEn: 'Service-excellence programme and feedback tracking by team.',
      kpiAr: 'مؤشر التوصية NPS', kpiEn: 'Net Promoter Score' },
    { id: 'medical', icon: 'stethoscope', ar: 'الخدمات الطبية', en: 'Medical services',
      kw: ['دكتور','الدكتور','الدكتورة','طبيب','الطبيب','عملية','العملية','علاج','كشف','شرح','الطاقم','doctor','surgery','treatment','explained','nurse','nurses','procedure','consultation','care'],
      impactAr: 'جودة الرعاية هي قلب سمعة المجمع.', impactEn: 'Quality of care is the core of the complex reputation.',
      recAr: 'ملخص زيارة مكتوب ومراجعة دورية لتجربة المريض مع الفرق الطبية.', recEn: 'Written visit summaries and periodic experience reviews with clinical teams.',
      kpiAr: 'رضا المريض عن الطبيب', kpiEn: 'Satisfaction with doctor' },
    { id: 'cleanliness', icon: 'spray-can', ar: 'النظافة', en: 'Cleanliness',
      kw: ['نظيف','نظافة','نظيفة','الحمامات','وسخ','مرتب','clean','dirty','hygiene','toilet','bathroom','tidy'],
      impactAr: 'يؤثر على الثقة ومعايير مكافحة العدوى.', impactEn: 'Affects trust and infection-control perception.',
      recAr: 'جولات نظافة مجدولة بقائمة تحقق ورمز QR للإبلاغ الفوري.', recEn: 'Scheduled cleaning rounds with checklist and QR for instant reporting.',
      kpiAr: 'درجة تدقيق النظافة ≥ 95%', kpiEn: 'Cleanliness audit ≥ 95%' },
    { id: 'communication', icon: 'messages-square', ar: 'التواصل', en: 'Communication',
      kw: ['تواصل','متابعة','المتابعة','إبلاغ','رسالة','وضح','واضح','واضحة','الأسعار','follow-up','follow up','notice','informed','sms','message','clear','unclear','prices','price','bill'],
      impactAr: 'غياب التواصل يحوّل المشكلة الصغيرة إلى شكوى علنية.', impactEn: 'Poor communication turns small issues into public complaints.',
      recAr: 'رسائل آلية في كل مرحلة وتقدير تكلفة مسبق ومتابعة بعد الزيارة.', recEn: 'Automated messages at each stage, upfront cost estimates and post-visit follow-up.',
      kpiAr: 'نسبة المتابعة بعد الزيارة', kpiEn: 'Post-visit follow-up rate' }
  ];

  const sentimentLexicon = {
    positive: ['ممتاز','ممتازة','رائع','رائعة','شكرا','شكراً','محترم','لطيف','راقي','أنصح','سريع','سريعة','بسرعة','نظيف','مرتب','متعاون','متعاونات','متعاونة','محترف','منظم','سهولة','جيد','جيدة','شاطر','منضبطة','excellent','great','kind','friendly','clean','recommend','quick','fast','professional','organised','organized','thank','helpful','good','amazing','clearly','smooth'],
    negative: ['سيء','سيئة','طويل','طويلة','صعب','رفض','تأخير','تاخير','تأخر','مزعج','تعبوا','غير','ما أحد','ما جاني','زحمة','وسخ','مشكلة','بدون','ما يرد','أبداً ما','للأسف','ما رد','ما ردوا','ما يردون','ساعتين','اكثر من ساعه','أكثر من ساعة','محبط','rude','unhelpful','long','impossible','nobody','rejected','forever','dirty','cancelled','canceled','without','not clear','higher than expected','problem','bad','worst','terrible','late','no follow-up','never','frustrating','no one','nobody answered','two hours'],
    negators: ['ما','لا','ولا','مو','غير','not','no','never',"didn't","don't"]
  };

  /* =================================================================
     Patient assistant — FAQ (administrative only, no medical advice)
     ================================================================= */
  const faq = [
    { id: 'book', ar: 'كيف أحجز موعداً؟', en: 'How do I book an appointment?',
      aAr: 'خطوات الحجز المعتادة: 1) اختر التخصص 2) تواصل مع المجمع عبر قنواته الرسمية 3) جهّز الهوية وبطاقة التأمين 4) احضر قبل الموعد بـ15 دقيقة. ملاحظة: هذا المساعد تجريبي ولا يحجز مواعيد فعلية؛ الحجز الفعلي يتطلب التكامل مع نظام المجمع.',
      aEn: 'Typical booking steps: 1) choose the specialty 2) contact the complex through its official channels 3) prepare your ID and insurance card 4) arrive 15 minutes early. Note: this demo assistant cannot book real appointments; real booking requires integration with the complex system.' },
    { id: 'insurance', ar: 'هل تقبلون التأمين؟', en: 'Do you accept insurance?',
      aAr: 'قائمة شركات التأمين المعتمدة غير متوفرة في هذا النموذج التجريبي. يُرجى التأكد من المجمع مباشرة قبل الزيارة وإحضار بطاقة التأمين سارية المفعول.',
      aEn: 'The list of accepted insurers is not available in this demo. Please confirm directly with the complex before your visit and bring a valid insurance card.' },
    { id: 'docs', ar: 'ماذا أحضر معي؟', en: 'What should I bring?',
      aAr: 'عادةً: الهوية الوطنية/الإقامة، بطاقة التأمين، التقارير أو الفحوصات السابقة، وقائمة الأدوية الحالية.',
      aEn: 'Usually: national ID/Iqama, insurance card, previous reports or test results, and a list of current medications.' },
    { id: 'hours', ar: 'ما أوقات العمل؟', en: 'What are the working hours?',
      aAr: 'لم يتم التحقق من أوقات العمل الرسمية في هذا النموذج. يُرجى مراجعة الموقع الرسمي أو التواصل مع المجمع.',
      aEn: 'Official working hours have not been verified in this demo. Please check the official website or contact the complex.' },
    { id: 'surgery', ar: 'ما هي جراحة اليوم الواحد؟', en: 'What is day surgery?',
      aAr: 'جراحة اليوم الواحد تعني إجراءات جراحية يغادر بعدها المريض في نفس اليوم دون مبيت. تحديد مناسبة الإجراء لحالتك قرار طبي يعود للطبيب المختص فقط.',
      aEn: 'Day surgery means surgical procedures after which the patient goes home the same day without an overnight stay. Whether it suits your case is a medical decision for the specialist only.' }
  ];

  const emergencyKw = ['ألم في الصدر','الم في الصدر','ضيق تنفس','ضيق في التنفس','نزيف','إغماء','اغماء','فقدان الوعي','جلطة','تشنج','حادث','انتحار','chest pain','can\'t breathe','cannot breathe','shortness of breath','bleeding','unconscious','fainted','stroke','seizure','suicide','accident'];

  /* ---------- assemble ---------- */
  const DATA = {
    meta: {
      app: 'ALHABIB AI',
      version: '1.0.0-demo',
      generatedOn: GENERATED_ON,
      DATA_TYPES, VERIFICATION
    },
    organization,
    departments,
    months,
    monthly,
    hourly,
    doctorSchedule,
    receptionShifts,
    bottlenecks,
    payers,
    insuranceMonthly,
    rejectionReasons,
    insuranceBottlenecks,
    journey,
    opportunities,
    illustrativeReviews,
    categories,
    sentimentLexicon,
    faq,
    emergencyKw,
    simulatorDefaults: { appointments: 7000, noShow: 11, visitValue: 450, improvement: 30, refillRate: 60 }
  };

  global.ALHABIB_DATA = DATA;
})(window);
