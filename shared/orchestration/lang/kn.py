"""Kannada short replies."""
from shared.orchestration.lang.base import LanguagePack

_AFFIRM = ("ಹೌದು", "ಸರಿ", "ಆಯ್ತು", "ಓಕೆ", "ಹೂಂ")

PACK = LanguagePack(
    code="kn",
    label="Kannada",
    letters="\u0c80-\u0cff",
    bare_yes=frozenset({"ಆಗಲಿ", "ಆಯ್ತು", "ಓಕೆ", "ಖಂಡಿತ", "ಸರಿ", "ಹಾ", "ಹಾಂ", "ಹೂ", "ಹೂಂ", "ಹೌದು"}),
    bare_no=frozenset({"ಅಲ್ಲ", "ಇಲ್ಲ", "ಇಲ್ಲಾ", "ನೋ", "ಬೇಡ"}),
    agreement_words=frozenset({"ಆಗಲಿ", "ಆಯ್ತು", "ಓಕೆ", "ಸರಿ"}),
    attention_words=frozenset({"ಆ", "ಕೇಳಿ", "ನಮಸ್ಕಾರ", "ನಮಸ್ತೆ", "ಹಲೋ", "ಹೇಳಿ", "ಹ್ಮ್"}),
    contact_words=frozenset({"ಕೇಳಿ", "ಹಲೋ"}),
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
    no_tokens=("ಇಲ್ಲ", "ಬೇಡ", "ಅಲ್ಲ"),
)
