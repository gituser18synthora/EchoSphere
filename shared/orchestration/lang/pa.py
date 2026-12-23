"""Punjabi short replies."""
from shared.orchestration.lang.base import LanguagePack

_AFFIRM = ("ਹਾਂ", "ਹਾਂਜੀ", "ਠੀਕ ਹੈ", "ਚੰਗਾ", "ਆਹੋ", "ਓਕੇ")

PACK = LanguagePack(
    code="pa",
    negative_number_words=frozenset({"ਮਾਈਨਸ", "ਮਨਫ਼ੀ", "ਰਿਣ"}),
    negation_words=frozenset({"ਨਹੀਂ", "ਨਹੀ", "ਨਾ", "ਮਤ", "nahi", "na", "mat", "ਮਨਾਹੀ", "manahi"}),
    unsure_phrases=(r"ਪਤਾ\s+ਨਹੀਂ", r"pata\s+nahi"),
    contrast_words=frozenset({"ਪਰ", "ਲੇਕਿਨ", "par", "lekin"}),
    clause_opening_words=frozenset({"ਮੈਂ", "ਮੈਨੂੰ", "ਮੇਰਾ", "ਮੇਰੀ", "main", "mainu", "mera", "meri"}),
    list_conjunctions=frozenset({"ਜਾਂ", "ਅਤੇ", "jaan", "ate"}),
    alternative_words=frozenset({"ਜਾਂ", "jaan"}),
    label="Punjabi",
    letters="\u0a00-\u0a7f",
    bare_yes=frozenset({"ਆਹੋ", "ਓਕੇ", "ਚੰਗਾ", "ਜ਼ਰੂਰ", "ਜੀ", "ਠੀਕ", "ਬਿਲਕੁਲ", "ਸਹੀ", "ਹਾਂ", "ਹਾਂਜੀ"}),
    bare_no=frozenset({"ਨਹੀ", "ਨਹੀਂ", "ਨਾ", "ਨੋ"}),
    agreement_words=frozenset({"ਓਕੇ", "ਚੰਗਾ", "ਠੀਕ", "ਸਹੀ"}),
    attention_words=frozenset({"ਦੱਸੋ", "ਨਮਸਤੇ", "ਬੋਲੋ", "ਸੁਣੋ", "ਹਮ", "ਹੂੰ", "ਹਲੋ", "ਹੇਲੋ", "ਹੈਲੋ"}),
    hello_words=frozenset({"ਹਲੋ", "ਹੇਲੋ", "ਹੈਲੋ"}),
    greeting_words=frozenset({"ਅਕਾਲ", "ਨਮਸਕਾਰ", "ਨਮਸਤੇ", "ਸਤ", "ਸਤਿ", "ਸ੍ਰੀ"}),
    presence_words=frozenset({
        "ਆ", "ਆਵਾਜ਼", "ਤੁਹਾਡੀ", "ਤੇ", "ਦੇ", "ਮੈਨੂੰ", "ਰਹੀ", "ਰਹੇ", "ਰਿਹਾ", "ਲਾਈਨ", "ਸੁਣ", "ਸੁਣਾਈ",
        "ਹੁਣ",
        "ਓਕੇ", "ਠੀਕ", "ਚੰਗਾ",
    }),
    contact_words=frozenset({"ਸੁਣੋ", "ਹਲੋ", "ਹੇਲੋ", "ਹੈਲੋ"}),
    thanks_words=frozenset({"ਥੈਂਕਸ", "ਧੰਨਵਾਦ", "ਮਿਹਰਬਾਨੀ", "ਮੇਹਰਬਾਨੀ", "ਸ਼ੁਕਰੀਆ"}),
    farewell_words=frozenset({"ਬਾਈ", "ਬਾਏ"}),
    courtesy_words=frozenset({"ਕਿਰਪਾ", "ਜੀ", "ਪਲੀਜ਼", "ਭਾਜੀ", "ਮੈਡਮ", "ਵੀਰ", "ਸਰ"}),
    copula_words=frozenset({"ਏ", "ਹਨ", "ਹੈ"}),
    polite_words=frozenset({"ਜੀ"}),
    closing_extra_words=frozenset({"ਅੱਛਾ"}),
    hmm_forms=(r"ਹੂੰ+", r"ਹਮ+"),
    reaction_phrases=(
        (r"ਥੈਂਕ\s*ਯੂ", "thanks"),
        (r"ਰੱਬ\s+ਰਾਖਾ|ਬਾਏ\s*ਬਾਏ|ਰੱਖ(?:ਦਾ|ਦੀ)\s+ਹਾਂ", "bye"),
        (r"ਸਤਿ?\s+ਸ[਼]?੍ਰੀ\s+ਅਕਾਲ", "namaste"),
    ),
    affirm_tokens=_AFFIRM,
    leading_affirm_tokens=_AFFIRM,
    digits_restart=("ਦੁਬਾਰਾ",),
    no_tokens=("ਨਹੀਂ", "ਨਾ"),
    language_names=frozenset({"panjabi", "punjabi", "ਪੰਜਾਬੀ", "पंजाबी"}),
)
