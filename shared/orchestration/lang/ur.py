"""Urdu short replies."""
from shared.orchestration.lang.base import LanguagePack

_AFFIRM = ("ہاں", "جی ہاں", "ٹھیک ہے", "بالکل")

PACK = LanguagePack(
    code="ur",
    negative_number_words=frozenset({"مائنس", "منفی"}),
    negation_words=frozenset({"نہیں", "نہ", "مت", "بغیر", "nahi", "mat", "na", "منع", "ممنوع", "mana", "mamnoo"}),
    unsure_phrases=(r"پتہ\s+نہیں", r"معلوم\s+نہیں"),
    contrast_words=frozenset({"لیکن", "مگر", "پر", "lekin", "magar"}),
    clause_opening_words=frozenset({"مجھے", "میں", "میرا", "میری", "ہم", "mujhe", "main", "mera", "meri", "hum"}),
    list_conjunctions=frozenset({"یا", "اور", "ya", "aur"}),
    alternative_words=frozenset({"یا", "ya"}),
    label="Urdu",
    letters="\u0600-\u06ff",
    bare_yes=frozenset({"اوکے", "بالکل", "جی", "صحیح", "ضرور", "ٹھیک", "ہاں"}),
    bare_no=frozenset({"نہ", "نہیں"}),
    agreement_words=frozenset({"اوکے", "صحیح", "ٹھیک"}),
    attention_words=frozenset({"آداب", "بتائیے", "بولیے", "سنیں", "سنیے", "ہلو", "ہیلو"}),
    hello_words=frozenset({"ہلو", "ہیلو"}),
    greeting_words=frozenset({"آداب", "السلام", "سلام", "علیکم"}),
    presence_words=frozenset({
        "آ", "آواز", "آپ", "اب", "ابھی", "بالکل", "دے", "رہا", "رہی", "رہے", "سن", "سنائی", "صاف",
        "لائن", "مجھے", "پر", "کی", "ہوں",
        "اوکے", "ٹھیک",
    }),
    contact_words=frozenset({"سنیں", "سنیے", "ہلو", "ہیلو"}),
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
    digits_restart=("پھر سے",),
    no_tokens=("نہیں",),
    language_names=frozenset({"urdu", "اردو", "उर्दू"}),
)
