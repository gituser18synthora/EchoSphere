"""Marathi short replies in the script shared with Hindi."""
from shared.orchestration.lang.base import LanguagePack

_AFFIRM = ("होय", "बरं", "चालेल")

PACK = LanguagePack(
    code="mr",
    negative_number_words=frozenset({"मायनस", "माइनस", "उणे", "वजा", "ऋण"}),
    negation_words=frozenset({"नाही", "नको", "नका", "नाहीत", "न", "nahi", "nako", "naka", "मनाई", "manai"}),
    unsure_phrases=(r"माहित\s+नाही", r"माहीत\s+नाही", r"mahit\s+nahi"),
    contrast_words=frozenset({"पण", "परंतु", "pan", "parantu"}),
    clause_opening_words=frozenset({"मी", "मला", "माझा", "माझी", "माझे", "mi", "mala", "majha", "majhi"}),
    list_conjunctions=frozenset({"किंवा", "आणि", "kinva", "ani"}),
    alternative_words=frozenset({"किंवा", "kinva"}),
    label="Marathi",
    script="hi",
    bare_yes=frozenset({"चालेल", "नक्की", "बरं", "बरे", "व्हय", "होय"}),
    bare_no=frozenset({"नको", "नाय", "नाही", "नाहीये"}),
    agreement_words=frozenset({"चालेल", "बरं", "बरे"}),
    attention_words=frozenset({"ऐका", "सांगा", "हॅलो", "हेलो"}),
    hello_words=frozenset({"हॅलो", "हेलो"}),
    greeting_words=frozenset({"नमस्कार"}),
    presence_words=frozenset({
        "आता", "आवाज", "ऐकू", "तुमचा", "मला", "येत", "येतंय", "येतय", "येतोय", "लाईनवर", "व्यवस्थित",
        "स्पष्ट",
        "बरं", "बरे",
    }),
    contact_words=frozenset({"ऐका", "हॅलो", "हेलो"}),
    thanks_words=frozenset({"आभारी", "थँक्यू", "थँक्स", "थॅंक्यू", "थॅंक्स"}),
    farewell_words=frozenset({"ठेवते", "ठेवतो"}),
    courtesy_words=frozenset({"काका", "काकू", "ताई", "दादा", "मॅडम", "साहेब"}),
    copula_words=frozenset({"आहे", "आहेत"}),
    lead_in_words=frozenset({"चला"}),
    hmm_forms=(r"हं+",),
    reaction_phrases=(
        (r"थँक\s*यू|थॅंक\s*यू", "thanks"),
        # The same word is a Hindi verb. Only the entire reply can be assent.
        (r"^\W*(?:हो\W*){1,3}$", "yes"),
    ),
    affirm_tokens=_AFFIRM,
    leading_affirm_tokens=_AFFIRM,
    digits_restart=("पुन्हा",),
    no_tokens=("नाही", "नको"),
    language_names=frozenset({"मराठि", "marathi", "मराठी"}),
)
