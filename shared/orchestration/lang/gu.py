"""Gujarati short replies."""
from shared.orchestration.lang.base import LanguagePack

_AFFIRM = ("હા", "હાજી", "સારું", "ઠીક છે", "ચાલશે", "ઓકે", "બરાબર")

PACK = LanguagePack(
    code="gu",
    negative_number_words=frozenset({"માઇનસ", "માઈનસ", "ઋણ"}),
    negation_words=frozenset({"નથી", "નહીં", "નહિ", "ના", "મત", "nathi", "nahi", "na", "મનાઈ", "manai"}),
    list_conjunctions=frozenset({"અથવા", "અને", "athva", "ane"}),
    alternative_words=frozenset({"અથવા", "athva"}),
    label="Gujarati",
    letters="\u0a80-\u0aff",
    bare_yes=frozenset({
        "ઓકે", "ચાલશે", "ચોક્કસ", "જી", "ઠીક", "પાક્કું", "બરાબર", "ભલે", "યસ", "સારુ", "સારું",
        "હા", "હાજી", "હોવે",
    }),
    bare_no=frozenset({"નથી", "નહિ", "નહીં", "ના", "નો"}),
    agreement_words=frozenset({"ઓકે", "ચાલશે", "ઠીક", "બરાબર", "ભલે", "સારુ", "સારું"}),
    attention_words=frozenset({
        "કહો", "નમસ્કાર", "નમસ્તે", "બોલો", "સાંભળો", "હં", "હમ", "હમ્મ", "હલો", "હેલો", "હેલ્લો",
    }),
    hello_words=frozenset({"હલો", "હેલો", "હેલ્લો"}),
    greeting_words=frozenset({"નમસ્કાર", "નમસ્તે"}),
    presence_words=frozenset({
        "અવાજ", "આવે", "છું", "તમારો", "પર", "મને", "લાઇન", "સંભળાય", "સાંભળું", "હવે",
        "ઓકે", "ઠીક", "સારુ", "સારું", "ભલે",
    }),
    contact_words=frozenset({"સાંભળો", "હલો", "હેલો", "હેલ્લો"}),
    thanks_words=frozenset({"આભાર", "થેન્ક્યુ", "થેન્ક્યૂ", "થેન્ક્સ", "ધન્યવાદ"}),
    farewell_words=frozenset({"આવજો", "ટાટા", "બાય"}),
    courtesy_words=frozenset({"કૃપા", "પ્લીઝ", "બેન", "ભાઈ", "મેડમ", "સર", "સાહેબ"}),
    copula_words=frozenset({"છે"}),
    closing_extra_words=frozenset({"અચ્છા", "કૃષ્ણ", "જય", "શ્રી"}),
    hmm_forms=(r"હં+", r"હમ્?મ*"),
    reaction_phrases=(
        (r"થેન્ક\s*(?:યુ|યૂ)", "thanks"),
        (r"બાય\s*બાય|મૂકું\s+છું", "bye"),
    ),
    affirm_tokens=_AFFIRM,
    leading_affirm_tokens=_AFFIRM,
    digits_restart=("ફરીથી",),
    no_tokens=("ના", "નહીં", "નથી"),
    day_words={
        0: ("આજે", "આજ", "ટુડે"),
        1: ("કાલે", "આવતીકાલે", "આવતી કાલે", "કાલ", "ટુમોરો"),
        2: ("પરમદિવસે", "પરમ દિવસે", "પરમદિવસ", "પરમ દિવસ"),
    },
    weekday_words={
        0: ("સોમવાર",), 1: ("મંગળવાર",), 2: ("બુધવાર",), 3: ("ગુરુવાર",),
        4: ("શુક્રવાર",), 5: ("શનિવાર",), 6: ("રવિવાર",),
    },
    month_words={
        1: ("જાન્યુઆરી",), 2: ("ફેબ્રુઆરી",), 3: ("માર્ચ",), 4: ("એપ્રિલ",), 5: ("મે",),
        6: ("જૂન",), 7: ("જુલાઈ",), 8: ("ઓગસ્ટ",), 9: ("સપ્ટેમ્બર",), 10: ("ઓક્ટોબર",),
        11: ("નવેમ્બર",), 12: ("ડિસેમ્બર",),
    },
    date_words=("તારીખ", "ડેટ"),
    ordinal_suffixes=("મી", "મો"),
    language_names=frozenset({"gujarati", "गुजराती", "గుజరాతీ", "ಗುಜರಾತಿ", "ഗുജറാത്തി", "குஜராத்தி", "ગુજરાતી"}),
)
