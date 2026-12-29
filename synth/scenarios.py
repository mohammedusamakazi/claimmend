"""Visit scenarios for the synthetic clinics, in English and Arabic.

Each scenario is a typical outpatient visit: a diagnosis, the services billed and the wording a doctor
might use for each required documentation element. The generator varies the wording, drops elements
on purpose for the note evals, and mixes languages. Everything here is fictional teaching material,
not clinical guidance.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Text:
    en: tuple[str, ...]
    ar: tuple[str, ...]


@dataclass(frozen=True)
class Scenario:
    key: str
    specialty: str  # NPHIES practice code
    diagnosis: str
    consult: str  # service code of the consultation
    extras: tuple[str, ...]  # other services commonly billed with it
    complaint_snomed: str
    complaint: Text
    hpi: Text
    history: Text
    exam: Text
    plan: Text
    investigation: str = "INP"  # IRA = results available, INP = not performed
    tags: tuple[str, ...] = field(default_factory=tuple)


FAMILY = "06.00"
DERMATOLOGY = "03.00"

SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        key="urti",
        specialty=FAMILY,
        diagnosis="J06.9",
        consult="DEMO-CONS-GP",
        extras=(),
        complaint_snomed="162397003",
        complaint=Text(
            en=(
                "Sore throat and runny nose for 3 days",
                "Throat pain with nasal congestion since 3 days",
            ),
            ar=(
                "ألم في الحلق وسيلان في الأنف منذ ثلاثة أيام",
                "التهاب الحلق مع انسداد الأنف منذ ٣ أيام",
            ),
        ),
        hpi=Text(
            en=(
                "Started 3 days ago with sore throat, mild fever at home, no shortness of breath.",
                "Gradual onset of throat pain and rhinorrhoea, low-grade fever, eating and drinking well.",
            ),
            ar=(
                "بدأت الأعراض قبل ثلاثة أيام بألم في الحلق وحرارة خفيفة، لا يوجد ضيق في التنفس.",
                "ألم تدريجي في الحلق مع سيلان الأنف وحرارة بسيطة، يأكل ويشرب بشكل طبيعي.",
            ),
        ),
        history=Text(
            en=(
                "No chronic illness. No known drug allergy.",
                "Healthy, no previous admissions, NKDA.",
            ),
            ar=(
                "لا توجد أمراض مزمنة ولا حساسية معروفة للأدوية.",
                "سليم صحياً، لا دخول سابق للمستشفى.",
            ),
        ),
        exam=Text(
            en=(
                "Throat congested, tonsils not enlarged, chest clear on auscultation.",
                "Mild pharyngeal erythema, no exudate, lungs clear bilaterally.",
            ),
            ar=(
                "احمرار في الحلق، اللوزتان غير متضخمتين، الصدر سليم بالسماعة.",
                "احمرار بسيط في البلعوم، الرئتان سليمتان.",
            ),
        ),
        plan=Text(
            en=(
                "Paracetamol, fluids and rest; review if fever lasts more than 3 days.",
                "Symptomatic treatment with paracetamol and saline spray, return if worse.",
            ),
            ar=(
                "باراسيتامول مع السوائل والراحة، مراجعة إذا استمرت الحرارة أكثر من ثلاثة أيام.",
                "علاج الأعراض ومراجعة عند الحاجة.",
            ),
        ),
    ),
    Scenario(
        key="hypertension",
        specialty=FAMILY,
        diagnosis="I10",
        consult="DEMO-CONS-GP",
        extras=("DEMO-ECG", "DEMO-LAB-LIPID"),
        complaint_snomed="25064002",
        complaint=Text(
            en=(
                "Headache and high blood pressure readings at home",
                "Occipital headache, home BP readings high",
            ),
            ar=("صداع وارتفاع في قراءات ضغط الدم في المنزل", "صداع في مؤخرة الرأس مع ارتفاع الضغط"),
        ),
        hpi=Text(
            en=(
                "Two weeks of morning headaches, home readings around 150/95, no chest pain.",
                "Intermittent headache for 2 weeks with elevated home blood pressure, no visual symptoms.",
            ),
            ar=(
                "صداع صباحي منذ أسبوعين وقراءات الضغط حوالي ١٥٠/٩٥، لا يوجد ألم في الصدر.",
                "صداع متقطع منذ أسبوعين مع ارتفاع الضغط.",
            ),
        ),
        history=Text(
            en=(
                "Father has hypertension. Smoker, 10 cigarettes a day.",
                "Family history of hypertension, no diabetes.",
            ),
            ar=("الأب مصاب بارتفاع ضغط الدم. مدخن.", "تاريخ عائلي لارتفاع الضغط، لا يوجد سكري."),
        ),
        exam=Text(
            en=(
                "BP 152/96 repeated, heart sounds normal, no oedema.",
                "Repeated BP elevated, normal cardiovascular examination.",
            ),
            ar=(
                "الضغط ١٥٢/٩٦ عند الإعادة، أصوات القلب طبيعية.",
                "ارتفاع الضغط عند الإعادة، فحص القلب طبيعي.",
            ),
        ),
        plan=Text(
            en=(
                "Start amlodipine 5 mg daily, low-salt diet, ECG and lipid profile today.",
                "Lifestyle advice, amlodipine 5 mg, ECG and lipids, follow up in 4 weeks.",
            ),
            ar=(
                "البدء بأملوديبين ٥ ملغ يومياً، تقليل الملح، تخطيط قلب وفحص دهون.",
                "نصائح لنمط الحياة وأملوديبين ومتابعة بعد ٤ أسابيع.",
            ),
        ),
        investigation="IRA",
        tags=("chronic",),
    ),
    Scenario(
        key="diabetes",
        specialty=FAMILY,
        diagnosis="E11.9",
        consult="DEMO-CONS-GP",
        extras=("DEMO-LAB-HBA1C",),
        complaint_snomed="28442001",
        complaint=Text(
            en=("Frequent urination and thirst", "Polyuria and increased thirst for one month"),
            ar=("كثرة التبول والعطش", "كثرة التبول والعطش منذ شهر"),
        ),
        hpi=Text(
            en=(
                "One month of polyuria and thirst, weight loss of 3 kg, no abdominal pain.",
                "Increasing thirst and urination over 4 weeks, random glucose 14 mmol/L at a pharmacy.",
            ),
            ar=(
                "كثرة التبول والعطش منذ شهر مع نقص في الوزن ٣ كغ.",
                "عطش متزايد وكثرة تبول منذ ٤ أسابيع.",
            ),
        ),
        history=Text(
            en=(
                "Mother has type 2 diabetes. No previous surgery.",
                "Obesity, family history of diabetes.",
            ),
            ar=("الأم مصابة بالسكري من النوع الثاني.", "سمنة وتاريخ عائلي للسكري."),
        ),
        exam=Text(
            en=(
                "Overweight, BMI 31, feet sensation intact.",
                "No acanthosis, normal foot examination.",
            ),
            ar=("زيادة في الوزن، الإحساس في القدمين سليم.", "فحص القدمين طبيعي."),
        ),
        plan=Text(
            en=(
                "HbA1c today, start metformin 500 mg twice daily, diet referral.",
                "Metformin, HbA1c, dietitian, review in 3 months.",
            ),
            ar=(
                "فحص السكر التراكمي، البدء بالميتفورمين ٥٠٠ ملغ مرتين يومياً.",
                "ميتفورمين وفحص تراكمي ومراجعة بعد ٣ أشهر.",
            ),
        ),
        investigation="IRA",
        tags=("chronic",),
    ),
    Scenario(
        key="uti",
        specialty=FAMILY,
        diagnosis="N39.0",
        consult="DEMO-CONS-GP",
        extras=("DEMO-LAB-UA",),
        complaint_snomed="49650001",
        complaint=Text(
            en=("Burning on urination for 2 days", "Painful urination and frequency"),
            ar=("حرقة أثناء التبول منذ يومين", "ألم أثناء التبول مع تكرار"),
        ),
        hpi=Text(
            en=(
                "Two days of dysuria and frequency, no fever, no flank pain.",
                "Dysuria and urgency since 2 days, no haematuria.",
            ),
            ar=(
                "حرقة وتكرار في التبول منذ يومين، لا حرارة ولا ألم في الخاصرة.",
                "ألم في التبول منذ يومين.",
            ),
        ),
        history=Text(
            en=(
                "One similar episode last year. No chronic disease.",
                "No diabetes, no kidney disease.",
            ),
            ar=("نوبة مشابهة في العام الماضي.", "لا يوجد سكري أو مرض كلوي."),
        ),
        exam=Text(
            en=(
                "Suprapubic tenderness, no costovertebral angle tenderness.",
                "Afebrile, mild suprapubic tenderness.",
            ),
            ar=("ألم عند الضغط فوق العانة.", "لا حرارة، ألم بسيط فوق العانة."),
        ),
        plan=Text(
            en=(
                "Urinalysis, nitrofurantoin for 5 days, fluids.",
                "Urine test, antibiotic course, return if fever.",
            ),
            ar=(
                "تحليل بول ومضاد حيوي لمدة خمسة أيام.",
                "تحليل بول ومضاد حيوي ومراجعة عند الحرارة.",
            ),
        ),
        investigation="IRA",
    ),
    Scenario(
        key="gord",
        specialty=FAMILY,
        diagnosis="K21.9",
        consult="DEMO-CONS-GP",
        extras=(),
        complaint_snomed="16331000",
        complaint=Text(
            en=("Heartburn after meals", "Burning chest pain after food for 3 weeks"),
            ar=("حرقة في المعدة بعد الأكل", "حرقة خلف القص بعد الطعام منذ ثلاثة أسابيع"),
        ),
        hpi=Text(
            en=(
                "Three weeks of retrosternal burning after meals, worse lying down.",
                "Post-prandial heartburn, worse at night, no weight loss.",
            ),
            ar=(
                "حرقة خلف القص بعد الأكل منذ ثلاثة أسابيع تزداد عند الاستلقاء.",
                "حرقة بعد الأكل تزداد ليلاً.",
            ),
        ),
        history=Text(
            en=("No previous gastric problems.", "Not on regular medication."),
            ar=("لا توجد مشاكل سابقة في المعدة.", "لا يتناول أدوية بشكل منتظم."),
        ),
        exam=Text(
            en=("Abdomen soft, mild epigastric tenderness.", "Epigastric tenderness, no masses."),
            ar=("البطن لين، ألم بسيط في أعلى البطن.", "ألم في منطقة فم المعدة."),
        ),
        plan=Text(
            en=(
                "Omeprazole 20 mg daily for 4 weeks, avoid late meals.",
                "PPI trial and dietary advice.",
            ),
            ar=("أوميبرازول ٢٠ ملغ يومياً لمدة أربعة أسابيع.", "علاج لمدة شهر ونصائح غذائية."),
        ),
    ),
    Scenario(
        key="atopic",
        specialty=DERMATOLOGY,
        diagnosis="L20.9",
        consult="83600-00-10",
        extras=(),
        complaint_snomed="418290006",
        complaint=Text(
            en=("Itchy dry skin on both arms", "Itchy rash in the elbow creases"),
            ar=("حكة وجفاف في الجلد على الذراعين", "طفح جلدي مع حكة في ثنيات المرفقين"),
        ),
        hpi=Text(
            en=(
                "Itchy rash for 2 months, worse at night, partial response to moisturiser.",
                "Recurrent eczema flares since childhood, current flare 6 weeks.",
            ),
            ar=("حكة وطفح منذ شهرين تزداد ليلاً.", "نوبات أكزيما متكررة منذ الطفولة."),
        ),
        history=Text(
            en=("Asthma in childhood.", "Allergic rhinitis."),
            ar=("ربو في الطفولة.", "حساسية الأنف."),
        ),
        exam=Text(
            en=(
                "Lichenified eczematous plaques in both antecubital fossae.",
                "Dry skin with excoriated patches on flexures.",
            ),
            ar=("بقع أكزيما سميكة في ثنيات المرفقين.", "جفاف وخدوش في ثنيات الجلد."),
        ),
        plan=Text(
            en=(
                "Moderate potency topical steroid for 2 weeks, emollients twice daily.",
                "Topical steroid, moisturiser, avoid irritants.",
            ),
            ar=(
                "كريم كورتيزون متوسط لمدة أسبوعين ومرطب مرتين يومياً.",
                "كريم كورتيزون ومرطب وتجنب المهيجات.",
            ),
        ),
    ),
    Scenario(
        key="acne",
        specialty=DERMATOLOGY,
        diagnosis="L70.0",
        consult="83600-00-10",
        extras=("DEMO-IL-INJ",),
        complaint_snomed="11381005",
        complaint=Text(
            en=("Pimples on the face", "Facial acne for one year"),
            ar=("حبوب في الوجه", "حب الشباب في الوجه منذ سنة"),
        ),
        hpi=Text(
            en=(
                "Papules and pustules on cheeks for one year, two painful nodules.",
                "Acne worsening over 6 months despite over-the-counter wash.",
            ),
            ar=("حبوب وبثور على الخدين منذ سنة.", "زيادة الحبوب منذ ستة أشهر."),
        ),
        history=Text(
            en=("No hormonal problems.", "No regular medication."),
            ar=("لا توجد مشاكل هرمونية.", "لا يتناول أدوية."),
        ),
        exam=Text(
            en=(
                "Moderate inflammatory acne with two nodules on the left cheek.",
                "Comedones, papules and two nodules.",
            ),
            ar=("حب شباب التهابي متوسط مع عقدتين في الخد الأيسر.", "رؤوس سوداء وحبوب وعقدتان."),
        ),
        plan=Text(
            en=(
                "Topical adapalene, intralesional steroid to the two nodules today.",
                "Adapalene gel and steroid injection for nodules.",
            ),
            ar=("جل أدابالين وحقن كورتيزون موضعي للعقدتين اليوم.", "علاج موضعي وحقن للعقد."),
        ),
    ),
    Scenario(
        key="psoriasis",
        specialty=DERMATOLOGY,
        diagnosis="L40.0",
        consult="83600-00-10",
        extras=("DEMO-PHOTO",),
        complaint_snomed="271807003",
        complaint=Text(
            en=("Scaly patches on knees and elbows", "Red scaly plaques"),
            ar=("بقع قشرية على الركبتين والمرفقين", "بقع حمراء متقشرة"),
        ),
        hpi=Text(
            en=(
                "Plaques for 3 years, spreading over 4 months, topical treatment not enough.",
                "Extensive plaques, failed potent topical steroids.",
            ),
            ar=("بقع منذ ثلاث سنوات تنتشر منذ أربعة أشهر.", "بقع منتشرة لم تستجب للكريمات."),
        ),
        history=Text(
            en=("No joint pain.", "Father has psoriasis."),
            ar=("لا يوجد ألم في المفاصل.", "الأب مصاب بالصدفية."),
        ),
        exam=Text(
            en=(
                "Well-demarcated scaly plaques on extensor surfaces, about 12 percent body surface.",
                "Plaque psoriasis, BSA about 12 percent.",
            ),
            ar=("بقع واضحة الحدود متقشرة على الأسطح الباسطة.", "صدفية لويحية بنسبة ١٢٪ تقريباً."),
        ),
        plan=Text(
            en=(
                "Narrowband UVB phototherapy twice weekly, continue emollients.",
                "Start NB-UVB sessions, review after 10 sessions.",
            ),
            ar=("جلسات علاج ضوئي مرتين أسبوعياً مع المرطبات.", "البدء بجلسات العلاج الضوئي."),
        ),
    ),
    Scenario(
        key="tinea",
        specialty=DERMATOLOGY,
        diagnosis="B35.4",
        consult="83600-00-10",
        extras=(),
        complaint_snomed="95324001",
        complaint=Text(
            en=("Itchy ring-shaped patch on the trunk", "Circular itchy rash"),
            ar=("بقعة دائرية مع حكة على الجذع", "طفح دائري مع حكة"),
        ),
        hpi=Text(
            en=(
                "Ring-shaped itchy patch for 3 weeks, growing slowly.",
                "Annular rash on the back for 3 weeks.",
            ),
            ar=("بقعة دائرية مع حكة منذ ثلاثة أسابيع.", "طفح حلقي على الظهر منذ ثلاثة أسابيع."),
        ),
        history=Text(en=("Works outdoors.", "No diabetes."), ar=("يعمل في الخارج.", "لا يوجد سكري.")),
        exam=Text(
            en=(
                "Annular scaly plaque with active border on the trunk.",
                "Annular lesion with raised edge.",
            ),
            ar=("بقعة حلقية متقشرة بحافة نشطة.", "آفة حلقية بحافة مرتفعة."),
        ),
        plan=Text(
            en=("Topical terbinafine for 2 weeks.", "Antifungal cream twice daily."),
            ar=("كريم تيربينافين لمدة أسبوعين.", "كريم مضاد للفطريات مرتين يومياً."),
        ),
    ),
    Scenario(
        key="lesion",
        specialty=DERMATOLOGY,
        diagnosis="L40.0",
        consult="83600-00-10",
        extras=("DEMO-BIOPSY",),
        complaint_snomed="95324001",
        complaint=Text(
            en=("Changing skin patch on the shin", "Persistent plaque not responding"),
            ar=("بقعة جلدية متغيرة على الساق", "بقعة لا تستجيب للعلاج"),
        ),
        hpi=Text(
            en=(
                "Single plaque for 5 months, not responding to steroid cream, diagnosis uncertain.",
                "Atypical plaque, poor response to treatment.",
            ),
            ar=(
                "بقعة واحدة منذ خمسة أشهر لم تستجب لكريم الكورتيزون.",
                "بقعة غير نمطية لا تستجيب للعلاج.",
            ),
        ),
        history=Text(
            en=("Psoriasis diagnosed elsewhere.", "Previous psoriasis."),
            ar=("صدفية مشخصة سابقاً.", "تاريخ صدفية سابق."),
        ),
        exam=Text(
            en=("Single 3 cm scaly plaque on the right shin.", "Atypical scaly plaque, 3 cm."),
            ar=("بقعة متقشرة ٣ سم على الساق اليمنى.", "بقعة غير نمطية ٣ سم."),
        ),
        plan=Text(
            en=("Punch biopsy today to confirm diagnosis.", "Skin biopsy and review with result."),
            ar=("خزعة جلدية اليوم لتأكيد التشخيص.", "خزعة ومراجعة مع النتيجة."),
        ),
    ),
)

# Vital-sign ranges for healthy-looking synthetic adults (value ranges, unit from the profile).
VITAL_RANGES: dict[str, tuple[float, float]] = {
    "vital-sign-systolic": (105, 150),
    "vital-sign-diastolic": (65, 95),
    "vital-sign-height": (150, 190),
    "vital-sign-weight": (50, 110),
    "pulse": (60, 100),
    "temperature": (36.4, 38.4),
    "oxygen-saturation": (95, 100),
    "respiratory-rate": (12, 20),
}

NOTE_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "chief-complaint": "Chief complaint",
        "history-of-present-illness": "History of present illness",
        "patient-history": "Past medical history",
        "physical-examination": "Examination",
        "treatment-plan": "Plan",
        "vitals": "Vitals",
    },
    "ar": {
        "chief-complaint": "الشكوى الرئيسية",
        "history-of-present-illness": "تاريخ المرض الحالي",
        "patient-history": "التاريخ المرضي",
        "physical-examination": "الفحص السريري",
        "treatment-plan": "الخطة العلاجية",
        "vitals": "العلامات الحيوية",
    },
}
