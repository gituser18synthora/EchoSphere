"""Every regex a workflow definition carries can be compiled ahead of its first use.

2026-12-03: one production flow carries 228 structured ``synonymPatterns``
(1 MB of regex, up to 20 kB each). Matching compiled each one the first
time a caller's turn needed it — 120-250 ms apiece ON the event loop, 5 s in
total per process, in stalls of up to 1.4 s that silenced every call of the
process. ``precompile_patterns`` fills the same cache from a worker thread.
"""
from shared.orchestration import entity_extractor as ee

DOCUMENT = {
    "nodes": [
        {"id": "a", "kind": "ask", "config": {
            "variable": "who",
            "entity": {
                "regexPattern": r"guard\s+(\w+)",
                "regexPatterns": [r"naam\s+(\w+)", r"name\s+is\s+(\w+)"],
                "synonymPatterns": {
                    "mother": [r"\bm(?:aa|ummy)\b.{0,20}\bdiya\b", r"\bmata\s*ji\b"],
                    "self": r"\bkhud\b",
                },
            },
            "alsoCapture": [{"variable": "day", "entity": {
                "regex_pattern": r"\bkal\b", "regex_patterns": [r"\bparso\b"],
                "synonym_patterns": {"today": [r"\baaj\b"]}}}],
        }},
        {"id": "b", "kind": "ask", "config": {"variable": "pin", "pattern": r"\b\d{6}\b"}},
        {"id": "c", "kind": "ask", "config": {"variable": "x", "pattern": r"(unclosed"}},
        {"id": "d", "kind": "intent", "config": {"pattern": None, "regexPatterns": [None, ""]}},
    ],
    "edges": [{"from": "a", "to": "b", "label": "haan / yes"}],
}
VALID = [
    r"guard\s+(\w+)", r"naam\s+(\w+)", r"name\s+is\s+(\w+)",
    r"\bm(?:aa|ummy)\b.{0,20}\bdiya\b", r"\bmata\s*ji\b", r"\bkhud\b",
    r"\bkal\b", r"\bparso\b", r"\baaj\b", r"\b\d{6}\b",
]


def test_it_finds_every_pattern_under_every_spelling():
    ee._compiled.cache_clear()
    assert ee.precompile_patterns(DOCUMENT) == len(VALID) + 1      # + the invalid one
    info = ee._compiled.cache_info()
    assert info.currsize == len(VALID) + 1
    for pattern in VALID:
        assert ee._compiled(pattern) is not None
    assert ee._compiled.cache_info().misses == info.misses          # all were cached


def test_an_invalid_pattern_is_skipped_as_matching_skips_it():
    ee._compiled.cache_clear()
    ee.precompile_patterns(DOCUMENT)
    assert ee._compiled(r"(unclosed") is None
    assert ee.extract_entity("anything", {"name": "x", "regexPattern": r"(unclosed"})["matched"] is False


def test_matching_after_a_precompile_compiles_nothing_and_matches_the_same():
    entity = {"name": "who", **DOCUMENT["nodes"][0]["config"]["entity"]}
    ee._compiled.cache_clear()
    cold = [ee.extract_entity(t, entity) for t in ("guard Ramesh", "mummy ko de diya", "khud liya", "kuch nahi")]
    ee._compiled.cache_clear()
    ee.precompile_patterns(DOCUMENT)
    misses = ee._compiled.cache_info().misses
    warm = [ee.extract_entity(t, entity) for t in ("guard Ramesh", "mummy ko de diya", "khud liya", "kuch nahi")]
    assert warm == cold
    assert [r["value"] for r in warm] == ["Ramesh", "mother", "self", None]
    assert ee._compiled.cache_info().misses == misses


def test_documents_without_patterns_and_odd_shapes_are_fine():
    assert ee.precompile_patterns(None) == 0
    assert ee.precompile_patterns({"nodes": [], "edges": []}) == 0
    # a non-string scalar is not a pattern; list items are read as matching reads them
    assert ee.precompile_patterns({"pattern": 12, "synonymPatterns": {"a": None, "b": [None, 5]}}) == 1
    assert ee.precompile_patterns([{"regexPatterns": "single"}, ("x", {"pattern": "p"})]) == 2


def test_a_pattern_repeated_across_nodes_is_compiled_once():
    ee._compiled.cache_clear()
    document = {"nodes": [{"config": {"pattern": r"\bsame\b"}} for _ in range(50)]}
    assert ee.precompile_patterns(document) == 1
    assert ee._compiled.cache_info().misses == 1


def test_patterns_can_be_listed_without_compiling_them():
    ee._compiled.cache_clear()
    listed = ee.patterns_in(DOCUMENT)
    assert listed[:3] == [r"guard\s+(\w+)", r"naam\s+(\w+)", r"name\s+is\s+(\w+)"]   # document order
    assert set(listed) == set(VALID) | {r"(unclosed"}
    assert ee._compiled.cache_info().currsize == 0
    assert ee.compile_patterns(listed) == len(listed)
    assert ee._compiled.cache_info().currsize == len(listed)
