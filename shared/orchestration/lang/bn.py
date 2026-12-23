"""Bengali short replies."""
from shared.orchestration.lang.base import LanguagePack

_AFFIRM = ("হ্যাঁ", "হ্যা", "আচ্ছা", "ঠিক আছে", "ওকে")

PACK = LanguagePack(
    code="bn",
    negative_number_words=frozenset({"মাইনাস", "ঋণ", "ঋণাত্মক"}),
    negation_words=frozenset({"না", "নয়", "নেই", "নি", "na", "noy", "nei", "নিষেধ", "nishedh"}),
    unsure_phrases=(r"জানি\s+না", r"jani\s+na"),
    contrast_words=frozenset({"কিন্তু", "তবে", "kintu", "tobe"}),
    clause_opening_words=frozenset({"আমি", "আমার", "আমাকে", "ami", "amar", "amake"}),
    list_conjunctions=frozenset({"বা", "অথবা", "এবং", "ba", "othoba", "ebong"}),
    alternative_words=frozenset({"বা", "অথবা", "ba", "othoba"}),
    label="Bengali",
    letters="\u0980-\u09ff",
    bare_yes=frozenset({
        "অবশ্যই", "আচ্ছা", "ওকে", "জি", "ঠিক", "নিশ্চয়ই", "হাঁ", "হুম", "হ্যা", "হ্যাঁ",
    }),
    bare_no=frozenset({"না", "নাহ", "নো"}),
    agreement_words=frozenset({"আচ্ছা", "ওকে", "ঠিক"}),
    attention_words=frozenset({"নমস্কার", "বলুন", "বলো", "শুনছেন", "শুনুন", "হুঁ", "হেলো", "হ্যালো"}),
    hello_words=frozenset({"হেলো", "হ্যালো"}),
    greeting_words=frozenset({"নমস্কার"}),
    presence_words=frozenset({
        "আওয়াজ", "আছি", "আপনার", "আমি", "এখন", "কথা", "পরিষ্কার", "পাচ্ছি", "যাচ্ছে", "লাইনে",
        "শুনতে", "শোনা",
        "আচ্ছা", "ওকে", "ঠিক",
    }),
    contact_words=frozenset({"শুনছেন", "শুনুন", "হেলো", "হ্যালো"}),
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
    digits_restart=("আবার",),
    no_tokens=("না", "নাহ"),
    language_names=frozenset({"बंगला", "bangali", "bengali", "bangla", "বাংলা", "बांग्ला", "बंगाली"}),
)
