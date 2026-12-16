"""Urdu short replies."""
from shared.orchestration.lang.base import LanguagePack

_AFFIRM = ("ہاں", "جی ہاں", "ٹھیک ہے", "بالکل")

PACK = LanguagePack(
    code="ur",
    label="Urdu",
    letters="\u0600-\u06ff",
    bare_yes=frozenset({"اوکے", "بالکل", "جی", "صحیح", "ضرور", "ٹھیک", "ہاں"}),
    bare_no=frozenset({"نہ", "نہیں"}),
    agreement_words=frozenset({"اوکے", "صحیح", "ٹھیک"}),
    attention_words=frozenset({"آداب", "بتائیے", "بولیے", "سنیں", "سنیے", "ہیلو"}),
    contact_words=frozenset({"سنیں", "سنیے", "ہیلو"}),
    thanks_words=frozenset({"تھینکس", "شکریہ", "مہربانی"}),
    farewell_words=frozenset({"بائے"}),
    courtesy_words=frozenset({"جناب", "سر", "صاحب", "میڈم", "پلیز"}),
    copula_words=frozenset({"ہیں", "ہے"}),
    polite_words=frozenset({"جی"}),
    closing_extra_words=frozenset({"اچھا"}),
    hmm_forms=(r"ہوں", r"ہمم+"),
    reaction_phrases=(
        (r"تھینک\s*یو", "thanks"),
        (r"(?:خدا|اللہ)\s+حافظ", "bye"),
        (r"السلام\s+علیکم", "namaste"),
    ),
    affirm_tokens=_AFFIRM,
    leading_affirm_tokens=_AFFIRM,
    no_tokens=("نہیں",),
)
