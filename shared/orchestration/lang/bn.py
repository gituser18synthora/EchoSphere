"""Bengali short replies."""
from shared.orchestration.lang.base import LanguagePack

_AFFIRM = ("হ্যাঁ", "হ্যা", "আচ্ছা", "ঠিক আছে", "ওকে")

PACK = LanguagePack(
    code="bn",
    label="Bengali",
    letters="\u0980-\u09ff",
    bare_yes=frozenset({
        "অবশ্যই", "আচ্ছা", "ওকে", "জি", "ঠিক", "নিশ্চয়ই", "হাঁ", "হুম", "হ্যা", "হ্যাঁ",
    }),
    bare_no=frozenset({"না", "নাহ", "নো"}),
    agreement_words=frozenset({"আচ্ছা", "ওকে", "ঠিক"}),
    attention_words=frozenset({"নমস্কার", "বলুন", "বলো", "শুনছেন", "শুনুন", "হুঁ", "হ্যালো"}),
    contact_words=frozenset({"শুনছেন", "শুনুন", "হ্যালো"}),
    thanks_words=frozenset({"থ্যাংকস", "থ্যাঙ্কস", "ধন্যবাদ"}),
    farewell_words=frozenset({"আসছি", "টাটা", "বাই", "রাখছি"}),
    courtesy_words=frozenset({"দয়া", "দাদা", "দিদি", "প্লিজ", "ম্যাডাম", "স্যার"}),
    copula_words=frozenset({"আছে"}),
    hmm_forms=(r"হুম+", r"হুঁ+"),
    reaction_phrases=(
        (r"থ্যা(?:ং|ঙ্)ক\s*ইউ", "thanks"),
        (r"বাই\s*বাই", "bye"),
    ),
    affirm_tokens=_AFFIRM,
    leading_affirm_tokens=_AFFIRM,
    no_tokens=("না", "নাহ"),
)
