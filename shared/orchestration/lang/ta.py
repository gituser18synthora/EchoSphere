"""Tamil surface forms (native script + common romanizations). Same combining-mark word-end
rule as Malayalam (``{L}``)."""
from shared.orchestration.lang.base import LanguagePack

PACK = LanguagePack(
    code='ta',
    negative_number_words=frozenset({"மைனஸ்", "கழித்தல்"}),
    negation_words=frozenset({"இல்லை", "வேண்டாம்", "அல்ல", "illai", "vendam", "கூடாது", "தடை", "koodathu", "thadai"}),
    label='Tamil',
    letters='\u0b80-\u0bff',
    bare_yes=frozenset({"ஆமா", "ஆமாங்க", "ஆமாம்", "ஆம்", "ஓகே", "கண்டிப்பா", "சரி", "சரிங்க"}),
    bare_no=frozenset({"இல்ல", "இல்லங்க", "இல்லை", "இல்லைங்க", "வேணாம்", "வேண்டாம்"}),
    agreement_words=frozenset({"ஓகே", "சரி", "சரிங்க"}),
    attention_words=frozenset({
        "ஆஹா", "கேளுங்க", "சொல்லு", "சொல்லுங்க", "சொல்லுங்கள்", "ம்", "ம்ம்", "வணக்கம்", "ஹலோ", "ஹெலோ",
    }),
    hello_words=frozenset({"ஹலோ", "ஹெலோ"}),
    greeting_words=frozenset({"வணக்கம்"}),
    presence_words=frozenset({
        "இப்போ", "இருக்கேன்", "உங்க", "உங்கள்", "எனக்கு", "குரல்", "கேக்குது", "கேட்கிறது",
        "கேட்குது", "நல்லா", "லைன்ல",
        "ஓகே", "சரி", "சரிங்க",
    }),
    contact_words=frozenset({"கேளுங்க", "ஹலோ", "ஹெலோ"}),
    thanks_words=frozenset({"தேங்க்யூ", "தேங்க்ஸ்", "நன்றி"}),
    farewell_words=frozenset({"டாட்டா", "பை", "வரேன்", "வைக்கிறேன்"}),
    courtesy_words=frozenset({"அக்கா", "அண்ணா", "சார்", "தயவுசெய்து", "ப்ளீஸ்", "மேடம்"}),
    hmm_forms=(r"ம்+",),
    reaction_phrases=(
        (r"தேங்க்\s*யூ", "thanks"),
        (r"பை\s*பை", "bye"),
    ),
    affirm_tokens=(
        r"""ஆமாம்""",
        r"""ஆமா""",
        r"""ஆம்""",
        r"""சரி""",
        r"""ஓகே""",
        r"""ஆகட்டும்""",
        r"""ஆங்""",
        r"""aamaam""",
        r"""aamam""",
        r"""aama""",
    ),
    leading_affirm_tokens=(
        r"""ஆமாம்""",
        r"""ஆமா""",
        r"""ஆம்""",
        r"""சரி""",
        r"""ஓகே""",
        r"""ஆகட்டும்""",
        r"""ஆங்""",
        r"""aamaam""",
        r"""aamam""",
        r"""aama""",
    ),
    digits_restart=("மறுபடியும்",),
    no_tokens=(
        r"""இல்லை""",
        r"""இல்ல""",
        r"""வேண்டாம்""",
        r"""முடியாது""",
        r"""முடியல""",
        r"""mudiyathu""",
        r"""mudiyadhu""",
    ),
    courtesy_tails=(
        r"""நன்றி""",
    ),
    contradiction=(
        r"""(?<![\w{L}])(?:இல்லை|இல்ல|வேண்டாம்)""",
    ),
    signal_fragments={
        'wrong_person': r"""தவறான எண்|ராங் நம்பர்|(?:அவர்|அவன்|அவள்)\s*இல்லை|(?<![஀-௿])(?:அம்மா|அப்பா|மனைவி|கணவர்|மகன்|மகள்|அண்ணன்|தம்பி|அக்கா|தங்கை|உறவினர்)(?![஀-௿])""",
        'hardship': r"""(?:பணம்|பணமும்|காசு|காசும்)\s*(?:இப்போ(?:து)?\s*)?(?:இல்லை|இல்ல)|பணமில்லை|காசில்லை|(?:கட்ட|தர|செலுத்த)\s*(?:இப்போ(?:து)?\s*)?(?:முடியாது|முடியல|முடியவில்லை)|மருத்துவமனை""",
        'payment_intent': r"""கட்டுகிறேன்|கட்டுறேன்|கட்றேன்|கட்டிடுறேன்|கட்டுவேன்|கட்டிடலாம்|கட்டலாம்|செலுத்துகிறேன்|செலுத்துவேன்|பேமெண்ட்\s*(?:பண்ணுறேன்|பண்றேன்|பண்ணுவேன்|செய்கிறேன்|செய்வேன்)|யூபிஐ|யு\s*பி\s*ஐ|கூகுள்\s*பே|போன்\s*பே""",
    },
    short_token_floor=3,
)
