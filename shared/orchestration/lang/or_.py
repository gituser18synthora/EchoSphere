"""Odia short replies."""
from shared.orchestration.lang.base import LanguagePack

_AFFIRM = ("ହଁ", "ହଉ", "ଠିକ୍ ଅଛି")

PACK = LanguagePack(
    code="or",
    negative_number_words=frozenset({"ମାଇନସ୍", "ମାଇନସ", "ଋଣ"}),
    negation_words=frozenset({"ନାହିଁ", "ନା", "ନ", "ନାହି", "nahin", "na", "ମନା", "mana"}),
    unsure_phrases=(r"ଜାଣି\s+ନାହିଁ", r"jani\s+nahin"),
    contrast_words=frozenset({"କିନ୍ତୁ", "kintu"}),
    clause_opening_words=frozenset({"ମୁଁ", "ମୋର", "ମୋତେ", "mu", "mora", "mote"}),
    list_conjunctions=frozenset({"କିମ୍ବା", "ଏବଂ", "kimba", "ebong"}),
    alternative_words=frozenset({"କିମ୍ବା", "kimba"}),
    label="Odia",
    letters="\u0b00-\u0b7f",
    bare_yes=frozenset({"ଆଚ୍ଛା", "ଓକେ", "ଠିକ", "ଠିକ୍", "ହଁ", "ହଉ"}),
    bare_no=frozenset({"ନା", "ନାଇଁ", "ନାହିଁ"}),
    agreement_words=frozenset({"ଓକେ", "ଠିକ", "ଠିକ୍", "ହଉ"}),
    attention_words=frozenset({"କୁହନ୍ତୁ", "ନମସ୍କାର", "ଶୁଣନ୍ତୁ", "ହାଲୋ", "ହେଲୋ"}),
    hello_words=frozenset({"ହାଲୋ", "ହେଲୋ"}),
    greeting_words=frozenset({"ନମସ୍କାର"}),
    presence_words=frozenset({
        "ଆପଣଙ୍କ", "ଏବେ", "କଥା", "ମୋତେ", "ଲାଇନ୍‌ରେ", "ଶୁଣାଯାଉଛି", "ଶୁଭୁଛି",
        "ଓକେ", "ଠିକ", "ଠିକ୍", "ହଉ",
    }),
    contact_words=frozenset({"ଶୁଣନ୍ତୁ", "ହାଲୋ", "ହେଲୋ"}),
    thanks_words=frozenset({"ଧନ୍ୟବାଦ"}),
    farewell_words=frozenset({"ବାଏ", "ରଖୁଛି"}),
    courtesy_words=frozenset({"ମ୍ୟାଡାମ୍", "ସାର୍"}),
    copula_words=frozenset({"ଅଛି"}),
    hmm_forms=(r"ହୁଁ", r"ହମ୍"),
    affirm_tokens=_AFFIRM,
    leading_affirm_tokens=_AFFIRM,
    digits_restart=("ପୁଣି",),
    no_tokens=("ନା", "ନାହିଁ"),
    language_names=frozenset({"odiya", "ओडिया", "odia", "oriya", "ଓଡ଼ିଆ", "ओड़िया", "उड़िया"}),
)
