"""Kannada short replies."""
from shared.orchestration.lang.base import LanguagePack

_AFFIRM = ("ಹೌದು", "ಸರಿ", "ಆಯ್ತು", "ಓಕೆ", "ಹೂಂ")

PACK = LanguagePack(
    code="kn",
    negative_number_words=frozenset({"ಮೈನಸ್", "ಋಣ"}),
    negation_words=frozenset({"ಇಲ್ಲ", "ಬೇಡ", "ಅಲ್ಲ", "illa", "beda", "ಬಾರದು", "ನಿಷೇಧ", "baaradu", "nishedha"}),
    list_conjunctions=frozenset({"ಅಥವಾ", "ಮತ್ತು", "athava", "mattu"}),
    alternative_words=frozenset({"ಅಥವಾ", "athava"}),
    label="Kannada",
    letters="\u0c80-\u0cff",
    bare_yes=frozenset({"ಆಗಲಿ", "ಆಯ್ತು", "ಓಕೆ", "ಖಂಡಿತ", "ಸರಿ", "ಹಾ", "ಹಾಂ", "ಹೂ", "ಹೂಂ", "ಹೌದು"}),
    bare_no=frozenset({"ಅಲ್ಲ", "ಇಲ್ಲ", "ಇಲ್ಲಾ", "ನೋ", "ಬೇಡ"}),
    agreement_words=frozenset({"ಆಗಲಿ", "ಆಯ್ತು", "ಓಕೆ", "ಸರಿ"}),
    attention_words=frozenset({"ಆ", "ಕೇಳಿ", "ನಮಸ್ಕಾರ", "ನಮಸ್ತೆ", "ಹಲೋ", "ಹೆಲೋ", "ಹೇಳಿ", "ಹ್ಮ್"}),
    hello_words=frozenset({"ಹಲೋ", "ಹೆಲೋ"}),
    greeting_words=frozenset({"ನಮಸ್ಕಾರ", "ನಮಸ್ತೆ"}),
    presence_words=frozenset({
        "ಇದ್ದೀನಿ", "ಇದ್ದೇನೆ", "ಈಗ", "ಕೇಳಿಸುತ್ತಿದೆ", "ಕೇಳಿಸ್ತಿದೆ", "ಕೇಳುತ್ತಿದೆ", "ಕೇಳ್ತಿದೆ",
        "ಚೆನ್ನಾಗಿ", "ಧ್ವನಿ", "ನನಗೆ", "ನಿಮ್ಮ", "ಲೈನ್‌ನಲ್ಲಿ",
        "ಓಕೆ", "ಸರಿ", "ಆಯ್ತು", "ಆಗಲಿ",
    }),
    contact_words=frozenset({"ಕೇಳಿ", "ಹಲೋ", "ಹೆಲೋ"}),
    thanks_words=frozenset({"ಥ್ಯಾಂಕ್ಯೂ", "ಥ್ಯಾಂಕ್ಸ್", "ಧನ್ಯವಾದ", "ಧನ್ಯವಾದಗಳು"}),
    farewell_words=frozenset({"ಇಡ್ತೀನಿ", "ಟಾಟಾ", "ಬರ್ತೀನಿ", "ಬಾಯ್", "ಬೈ"}),
    courtesy_words=frozenset({"ಅಕ್ಕ", "ಅಣ್ಣ", "ದಯವಿಟ್ಟು", "ಪ್ಲೀಸ್", "ಮೇಡಂ", "ಮೇಡಮ್", "ಸರ್", "ಸಾರ್"}),
    hmm_forms=(r"ಹ್ಮ್+", r"ಹೂಂ*"),
    reaction_phrases=(
        (r"ಥ್ಯಾಂಕ್\s*ಯು", "thanks"),
        (r"ಬೈ\s*ಬೈ|ಬಾಯ್\s*ಬಾಯ್", "bye"),
    ),
    affirm_tokens=_AFFIRM,
    leading_affirm_tokens=_AFFIRM,
    digits_restart=("ಮತ್ತೆ",),
    no_tokens=("ಇಲ್ಲ", "ಬೇಡ", "ಅಲ್ಲ"),
)
