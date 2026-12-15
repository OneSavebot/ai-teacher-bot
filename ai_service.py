import logging
import os
import time
from typing import List, Optional

from google import genai
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
]


class QAStep(BaseModel):
    savol: str = Field(description="Mustahkamlash savoli")
    javob: str = Field(description="O'qituvchi uchun qisqa aniq javob")


class TestQuestion(BaseModel):
    savol: str = Field(description="Test savoli matni")
    a: str = Field(description="A varianti")
    b: str = Field(description="B varianti")
    c: str = Field(description="C varianti")
    d: str = Field(description="D varianti")
    togri: str = Field(description="To'g'ri javob harfi: A, B, C yoki D")


class GroupTask(BaseModel):
    guruh_nomi: str = Field(description="Masalan: 1-guruh \"...\"")
    topshiriq: str = Field(description="Guruh uchun aniq amaliy topshiriq")


class EvalCriterion(BaseModel):
    mezon: str = Field(description="Baholash mezoni")
    ball: int = Field(description="Maksimal ball")


class SectionItem(BaseModel):
    sarlavha: str = Field(description="Bo'lim nomi, raqam bilan")
    matn: str = Field(description="Bo'limning batafsil tushunarli matni")


class GlossaryItem(BaseModel):
    atama: str = Field(description="Asosiy atama")
    tarif: str = Field(description="Atamaning qisqa va aniq ta'rifi")


class TableRow3(BaseModel):
    ustun1: str
    ustun2: str
    ustun3: str


class TableRow2(BaseModel):
    ustun1: str
    ustun2: str


class LessonPlanShort(BaseModel):
    shakli_va_turi: str = Field(description="Masalan: Nazariy-amaliy mashg'ulot: ...")
    reja: List[str] = Field(description="4 ta aniq reja bandi")
    maqsadi: str = Field(description="Mashg'ulotning aniq maqsadi")
    pedagogik_vazifalar: List[str] = Field(description="5-7 ta pedagogik vazifa")
    oquv_faoliyati_natijalari: List[str] = Field(description="Pedagogik vazifalarga mos 5-7 ta o'quvchi natijasi")
    oqitish_metodlari: str = Field(description="O'qitish metodlari ro'yxati")
    tashkil_etish_shakli: str = Field(description="O'quv faoliyatini tashkil etish shakli")
    oqitish_vositalari: str = Field(description="O'qitish vositalari")
    shart_sharoiti: str = Field(description="O'qitish shart-sharoiti")
    qaytar_aloqa: str = Field(description="Qaytar aloqa usul va vositalari")

    xarita_kirish_vaqt: str = Field(description="Masalan: 5 daq.")
    xarita_kirish_oqituvchi: str = Field(description="1-bosqichda o'qituvchi faoliyati")
    xarita_kirish_oquvchi: str = Field(description="1-bosqichda o'quvchi faoliyati")

    xarita_asosiy_vaqt: str = Field(description="Masalan: 65 daq.")
    xarita_asosiy_oqituvchi: List[str] = Field(
        description="2-bosqichdagi qadamlar, har biri daqiqasi va (1-ilova), (2-ilova) havolasi bilan"
    )
    xarita_asosiy_oquvchi: List[str] = Field(
        description="Yuqoridagi qadamlarga mos o'quvchi faoliyati (xuddi shu sondagi bandlar)"
    )

    xarita_yakuniy_vaqt: str = Field(description="Masalan: 10 daq.")
    xarita_yakuniy_oqituvchi: str = Field(description="Yakuniy bosqichda o'qituvchi faoliyati, (3-5-ilovalar) havolasi bilan")
    xarita_yakuniy_oquvchi: str = Field(description="Yakuniy bosqichda o'quvchi faoliyati")


class LessonPlanFull(LessonPlanShort):
    ilova1_sarlavha: str = Field(description="Masalan: AMALIY MASHG'ULOT: MAVZU NOMI")
    ilova1_bolimlar: List[SectionItem] = Field(description="Rejaga mos batafsil nazariy-amaliy bo'limlar")
    ilova1_jadval1_ustunlar: List[str] = Field(description="3 ta ustun nomi")
    ilova1_jadval1_qatorlar: List[TableRow3] = Field(description="4-6 ta qator")
    ilova1_jadval2_ustunlar: List[str] = Field(description="2 ta ustun nomi: Vaziyat va To'g'ri yechim")
    ilova1_jadval2_qatorlar: List[TableRow2] = Field(description="5-8 ta amaliy vaziyat va yechim")
    ilova1_xulosa: str = Field(description="1-ilova yakuniy xulosasi")
    image_search_queries: List[str] = Field(
        description="Wikimedia Commons dan mavzuga mos rasm qidirish uchun 4 ta qisqa inglizcha kalit so'z"
    )

    ilova2_savollar: List[QAStep] = Field(description="Mustahkamlash uchun savol va javoblar")
    ilova3_qoidalar: List[str] = Field(description="Kichik guruhda ishlash qoidalari")
    ilova3_guruhlar: List[GroupTask] = Field(description="Kichik guruhlar uchun amaliy topshiriqlar")
    ilova4_mezonlar: List[EvalCriterion] = Field(description="Baholash mezonlari (jami 20 ball)")
    ilova5_uyga_vazifa: List[str] = Field(description="Aniq uyga vazifa topshiriqlari")
    manbalar: List[str] = Field(description="Mavzuga oid 3-4 ta rasmiy o'quv/me'yoriy manba nomi (URL o'ylab topilmasin)")


class LessonPlanPro(LessonPlanFull):
    ilova1_jadval3_ustunlar: List[str] = Field(description="3 ta ustun: Nazorat mezoni, Harakat, Kuzatuv belgisi")
    ilova1_jadval3_qatorlar: List[TableRow3] = Field(description="7-8 ta batafsil nazorat mezoni qatori")
    ilova2_testlar: List[TestQuestion] = Field(description="Mavzu bo'yicha 10 ta test savoli A/B/C/D javoblari bilan")
    ilova4_cheklist: List[str] = Field(description="O'quvchilar uchun 6-8 bandli amaliy tekshiruv chek-listi")
    ilova5_glossariy: List[GlossaryItem] = Field(description="Mavzuga oid 6 ta asosiy atama va ta'rif")


def _build_prompt(
    subject: str,
    topic_title: str,
    lesson_type: str,
    duration: str,
    students_count: int,
    mode: str,
) -> str:
    is_40 = "40" in duration
    time_split = (
        "5 daq. kirish, 30 daq. asosiy qism, 5 daq. yakuniy bosqich"
        if is_40
        else "5 daq. kirish, 65 daq. asosiy qism, 10 daq. yakuniy bosqich"
    )

    if mode == "pro":
        mode_note = (
            "PRO (10 LIST / 10 BETLIK KENGAYTIRILGAN) REJIM: "
            "Hujjat hajmi to'liq 10 betga yetadigan darajada chuqur, boy va batafsil bo'lsin: "
            "- Pedagogik vazifalar va natijalar 7 tadan; "
            "- Texnologik xaritaning 2-bosqichida 6 ta batafsil qadam; "
            "- 1-ilovada 6 ta katta bo'lim (har bir bo'limda 3-4 ta mazmunli xatboshi, real amaliy misollar va qadamlar bilan), "
            "3 ta katta jadval (6-8 qatorli); "
            "- 2-ilovada 15 ta savol-javob VA 10 ta A/B/C/D test savoli; "
            "- 3-ilovada 5 ta qoida va 5 ta guruh topshirig'i; "
            "- 4-ilovada 5 ta baholash mezoni (har biri 4 balldan, jami 20 ball) VA 7 bandli o'quvchi chek-listi; "
            "- 5-ilovada 5 ta uyga vazifa VA 6 ta atamali glossariy yoz."
        )
    elif mode == "full":
        mode_note = (
            "STANDART TO'LIQ REJIM (~5 LIST): "
            "1-ilovada 4 ta bo'lim (har biri 2 qisqa xatboshi), 2 ta jadval, "
            "2-ilovada 10 ta savol-javob, 3-ilovada 4 ta guruh topshirig'i, "
            "4-ilovada 4 ta baholash mezoni (4x5=20 ball) va 5-ilovada 4 ta uyga vazifa yoz."
        )
    else:
        mode_note = "QISQA REJIM: Faqat texnologik model va texnologik xaritani to'ldir."

    return f"""Sen O'zbekiston texnikumlari (kasb-hunar ta'limi) uchun o'quv-uslubiy hujjat tayyorlovchi tajribali metodist-o'qituvchisan.
Quyidagi dars ma'lumotlari asosida "O'QUV MASHG'ULOTINING O'QITISH TEXNOLOGIYASI" hujjati mazmunini mukammal o'zbek tilida (lotin yozuvi, o', g', ' belgilari to'g'ri ishlatilgan holda) tuzib ber.

Dars ma'lumotlari:
- Fan: {subject}
- Mavzu: {topic_title}
- Mashg'ulot shakli/turi: {lesson_type}
- Vaqt: {duration} ({time_split})
- Talabalar soni: {students_count}

Talablar:
1. Hamma bandlar (reja, maqsad, pedagogik vazifalar, natijalar, metodlar, vositalar, texnologik xarita) bir-biri bilan mantiqan uzviy bog'liq bo'lsin.
2. Texnologik xaritaning 2-bosqichida vaqt taqsimoti yig'indisi aynan asosiy qism vaqtiga teng bo'lsin va o'qituvchi hamda o'quvchi ustunlaridagi bandlar soni teng bo'lsin.
3. Rasmlar uchun `image_search_queries` maydoniga Wikimedia Commons'da haqiqiy fotosurat chiqadigan 4 ta aniq inglizcha ibora yoz.
4. O'ylab topilgan soxta internet havolalar (URL) yozma.
5. {mode_note}
"""


def generate_lesson_plan(
    subject: str,
    topic_title: str,
    lesson_type: str,
    duration: str,
    students_count: int,
    mode: str = "full",
    api_key: Optional[str] = None,
) -> dict:
    """Gemini API orqali dars ishlanmasini JSON ko'rinishida generatsiya qiladi."""
    key = (api_key or GEMINI_API_KEY).strip()
    if not key:
        raise ValueError("GEMINI_API_KEY sozlanmagan!")

    client = genai.Client(api_key=key)
    if mode == "pro":
        schema = LessonPlanPro
    elif mode == "full":
        schema = LessonPlanFull
    else:
        schema = LessonPlanShort

    prompt = _build_prompt(subject, topic_title, lesson_type, duration, students_count, mode)

    models_to_try = []
    for m in [GEMINI_MODEL, *FALLBACK_MODELS]:
        if m and m not in models_to_try:
            models_to_try.append(m)

    last_err: Optional[Exception] = None
    for model_name in models_to_try:
        for attempt in range(1, 3):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config={
                        "response_mime_type": "application/json",
                        "response_schema": schema,
                        "temperature": 0.4,
                    },
                )
                if response.parsed is not None:
                    return response.parsed.model_dump()
                return schema.model_validate_json(response.text).model_dump()
            except Exception as e:
                last_err = e
                err_up = str(e).upper()
                is_transient = any(
                    tok in err_up
                    for tok in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "TIMEOUT", "500", "INTERNAL")
                )
                logger.warning(f"Gemini {model_name} [{attempt}/2] xato: {e}")
                if not is_transient:
                    break
                if attempt < 2:
                    time.sleep(2 * attempt)

    raise last_err if last_err else RuntimeError("Gemini javob bermadi")
