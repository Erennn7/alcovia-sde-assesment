"""FAQ search: words are weighted by how rare they are across the FAQs (IDF); an entry is returned only when it
covers enough of the query's weight and matches at least one specific (not common) query word. A question about
something the FAQs do not cover returns nothing rather than a nearest guess."""

import math
import re
from collections import Counter

from . import store
from .store import Record

QUESTION_WEIGHT = 1.0  # a query word found in the FAQ's question
ANSWER_WEIGHT = 0.5  # ... found only in its answer
MIN_COVERAGE = 0.3  # share of the query's weight an entry must cover (values tuned on a query set)
COMMON_SHARE = 0.1  # a word in more than this share of FAQs ('session', 'coach') is common, not specific
UNKNOWN_DF = 2  # a word in no FAQ weighs as if it were in two
RELATIVE_CUTOFF = 0.6  # later results must score at least this share of the best one
MAX_RESULTS = 5

# Function words only: articles, pronouns, determiners, auxiliaries (and contraction stubs), prepositions,
# conjunctions, question words, greetings and interjections.
STOPWORDS = frozenset("""
    a an the i me my mine we us our you your he him his she her it its they them their this that these those
    am is are was were be been being do does did done have has had having will would shall should can could may
    might must ll re ve don doesn didn isn aren wasn weren won wouldn shouldn couldn hasn haven hadn
    about across after at before between by during for from in into of off on onto over through to under until
    up upon with within without and or but if so than then there here what which who whom whose when where why how
    any some all each every no not one hi hello hey please pls thanks thank ok okay yes
""".split())
# UK -> US spelling, applied to singular words, so either spelling matches.
SPELLINGS = {"programme": "program", "instalment": "installment", "enrolment": "enrollment", "enrol": "enroll",
             "centre": "center", "practise": "practice", "counsellor": "counselor"}
# General programme vocabulary: an everyday word -> the word the FAQs use. Phrases are replaced before splitting.
PHRASES = {"money back": "refund", "get in touch": "contact", "take a break": "pause"}
SYNONYMS = {
    "class": "session", "call": "session", "lesson": "session", "meeting": "session",
    "kid": "student", "child": "student", "son": "student", "daughter": "student", "teen": "student",
    "teenager": "student",
    "mom": "parent", "mum": "parent", "mother": "parent", "dad": "parent", "father": "parent",
    "brother": "sibling", "sister": "sibling", "tutor": "mentor",
    "move": "reschedule", "change": "reschedule", "postpone": "reschedule", "shift": "reschedule",
    "rearrange": "reschedule",
    "switch": "change", "swap": "change", "replace": "change",
    "pay": "payment", "holiday": "break", "vacation": "break", "hold": "pause", "college": "university",
    "information": "data", "detail": "data", "update": "report",
}


def stem(word: str) -> str:
    """Light normalisation so forms of one word match: 'sessions' ~ 'session', 'rescheduling' ~ 'reschedule',
    'monthly' ~ 'month', 'renewal' ~ 'renewing', 'instalments' ~ 'installment'. Stems need not be real words."""
    for suffix, replacement in (("ies", "y"), ("es", ""), ("s", "")):
        if word.endswith(suffix) and not word.endswith("ss") and len(word) - len(suffix) >= 2:
            word = word[: -len(suffix)] + replacement
            break
    word = SPELLINGS.get(word, word)
    for suffix, keep in (("ing", 2), ("ed", 2), ("ly", 4), ("al", 4)):
        if word.endswith(suffix) and len(word) - len(suffix) >= keep:
            word = word[: -len(suffix)]
            break
    if len(word) > 2 and word.endswith("e"):
        word = word[:-1]
    if len(word) > 2 and word[-1] == word[-2] and word[-1] not in "aeiouy":
        word = word[:-1]  # skipp -> skip, programm -> program
    return word


def plain(text: str) -> str:
    """Lower-case, with curly apostrophes made straight ('D’Souza' matches "D'Souza")."""
    return text.lower().replace("’", "'")


def terms(text: str) -> set[str]:
    """Meaningful words, stemmed. A hyphenated word counts whole and as its parts ('year-long', 'year', 'long')."""
    words = set()
    for word in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", plain(text)):
        words.update([word, *word.split("-")] if "-" in word else [word])
    return {stem(word) for word in words if len(word) > 1 and word not in STOPWORDS}


STEMMED_SYNONYMS = {stem(word): stem(target) for word, target in SYNONYMS.items()}
FAQ_TERMS = {faq["faq_id"]: (terms(faq["question"]), terms(faq["answer"])) for faq in store.FAQS}
DOCUMENT_FREQUENCY = Counter(term for question, answer in FAQ_TERMS.values() for term in question | answer)


def idf(term: str) -> float:
    return math.log(1 + len(FAQ_TERMS) / DOCUMENT_FREQUENCY.get(term, UNKNOWN_DF))


def is_specific(term: str) -> bool:
    return DOCUMENT_FREQUENCY[term] <= COMMON_SHARE * len(FAQ_TERMS)


def search(query: str, faqs: list[Record]) -> list[Record]:
    """The entries of `faqs` that answer `query`, best first."""
    text = plain(query)
    for phrase, target in PHRASES.items():
        text = text.replace(phrase, target)
    groups = [{term, STEMMED_SYNONYMS.get(term, term)} for term in terms(text)]
    weights = [min(idf(term) for term in group) for group in groups]
    scored = []
    for faq in faqs:
        question, answer = FAQ_TERMS[faq["faq_id"]]
        covered, specific, matched_question = 0.0, len(groups) == 1, set()
        for group, weight in zip(groups, weights):
            if matched := group & (question | answer):
                covered += weight * (QUESTION_WEIGHT if group & question else ANSWER_WEIGHT)
                specific = specific or any(map(is_specific, matched))
                matched_question |= group & question
        if specific and covered >= MIN_COVERAGE * sum(weights):
            scored.append((covered, len(matched_question) / len(question), faq))
    # Best first; ties go to the entry whose question is most fully matched (the more specific entry).
    scored.sort(key=lambda entry: (-entry[0], -entry[1], entry[2]["faq_id"]))
    return [faq for covered, _, faq in scored[:MAX_RESULTS] if covered >= RELATIVE_CUTOFF * scored[0][0]]
