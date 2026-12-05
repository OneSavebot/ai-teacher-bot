import os
from typing import List, Optional

from google import genai
from pydantic import BaseModel, Field

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()


class QAStep(BaseModel):
    savol: str = Field(description="Mustahkamlash savoli")
    javob: str = Field(description="O'qituvchi uchun qisqa aniq javob")


class GroupTask(BaseModel):
    guruh_nomi: str = Field(description="Masalan: 1-guruh \"...\"")
    topshiriq: str = Field(description="Guruh uchun aniq amaliy topshiriq")


class EvalCriterion(BaseModel):
    mezon: str = Field(description="Baholash mezoni")
    ball: int = Field(description="Maksimal ball, odatda 5")


class SectionItem(BaseModel):
    sarlavha: str = Field(description="Bo'lim nomi, raqam bilan")
    matn: str = Field(description="Bo'limning batafsil tushunarli matni, 2-3 xatboshi")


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
    pedagogik_vazifalar: List[str] = Field(description="5 ta pedagogik vazifa")
    oquv_faoliyati_natijalari: List[str] = Field(description="Pedagogik vazifalarga mos 5 ta o'quvchi natijasi")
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
        description="2-bosqichdagi 4-5 ta qadam, har biri daqiqasi va (1-ilova), (2-ilova) havolasi bilan"
    )
    xarita_asosiy_oquvchi: List[str] = Field(
        description="Yuqoridagi qadamlarga mos o'quvchi faoliyati (xuddi shu sondagi bandlar)"
    )

    xarita_yakuniy_vaqt: str = Field(description="Masalan: 10 daq.")
    xarita_yakuniy_oqituvchi: str = Field(description="Yakuniy bosqichda o'qituvchi faoliyati, (3-5-ilovalar) havolasi bilan")
    xarita_yakuniy_oquvchi: str = Field(description="Yakuniy bosqichda o'quvchi faoliyati")


class LessonPlanFull(LessonPlanShort):
    ilova1_sarlavha: str = Field(description="Masalan: AMALIY MASHG'ULOT: MAVZU NOMI")
    ilova1_bolimlar: List[SectionItem] = Field(description="Rejaga mos 4 ta batafsil nazariy-amaliy bo'lim")
    ilova1_jadval1_ustunlar: List[str] = Field(description="3 ta ustun nomi")
    ilova1_jadval1_qatorlar: List[TableRow3] = Field(description="4 ta qator")
    ilova1_jadval2_ustunlar: List[str] = Field(description="2 ta ustun nomi: Vaziyat va To'g'ri yechim")
    ilova1_jadval2_qatorlar: List[TableRow2] = Field(description="5-6 ta amaliy vaziyat va yechim")
    ilova1_xulosa: str = Field(description="1-ilova yakuniy xulosasi")
    image_search_queries: List[str] = Field(
        description="Wikimedia Commons dan mavzuga mos rasm qidirish uchun 3 ta qisqa inglizcha kalit so'z"
    )

    ilova2_savollar: List[QAStep] = Field(description="Mustahkamlash uchun 10 ta savol va javob")
    ilova3_qoidalar: List[str] = Field(description="Kichik guruhda ishlashning 4-5 ta qoidasi")
    ilova3_guruhlar: List[GroupTask] = Field(description="4 ta kichik guruh uchun amaliy topshiriqlar")
    ilova4_mezonlar: List[EvalCriterion] = Field(description="Har biri 5 balldan 4 ta baholash mezoni (jami 20 ball)")
    ilova5_uyga_vazifa: List[str] = Field(description="4 ta aniq uyga vazifa topshirig'i")
    manbalar: List[str] = Field(description="Mavzuga oid 2-3 ta rasmiy o'quv/me'yoriy manba nomi (URL o'ylab topilmasin)")


def _build_prompt(
    subject: str,
    topic_title: str,
    lesson_type: str,
    duration: str,
    students_count: int,
    mode: str,
) -> str:
    is_40 = "40" in duration
    time_split = "5 daq. kirish, 30 daq. asosiy qism, 5 daq. yakuniy bosqich" if is_40 else "5 daq. kirish, 65 daq. asosiy qism, 10 daq. yakuniy bosqich"
    full_note = (
        "Shuningdek 1-5-ilovalarni to'liq, hayotiy misollar, jadvallar, 10 ta savol-javob, "
        "4 ta guruh topshirig'i, baholash mezonlari (4x5=20 ball) va uyga vazifalar bilan yoz."
        if mode == "full"
        else "Faqat texnologik model va texnologik xaritani to'ldir."
    )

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
3. Rasmlar uchun `image_search_queries` maydoniga Wikimedia Commons'da haqiqiy fotosurat chiqadigan 3 ta aniq inglizcha ibora yoz (masalan: "accounting office laptop", "electrical circuit laboratory").
4. O'ylab topilgan soxta internet havolalar (URL) yozma.
5. {full_note}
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
    schema = LessonPlanFull if mode == "full" else LessonPlanShort
    prompt = _build_prompt(subject, topic_title, lesson_type, duration, students_count, mode)

    response = client.models.generate_content(
        model=GEMINI_MODEL,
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
