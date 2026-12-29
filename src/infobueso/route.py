"""Decide topic and depth from the question. Rules only: no model call, no cost.

Simple question features perform within half a point of model-uncertainty methods
(Marina et al., EMNLP 2025), and the calling agent can always override both.
"""

import re
from dataclasses import dataclass

TOPICS = {
    "academic": r"\b(papers?|arxiv|doi|et al|meta-?an[aá]lisis|meta-?analysis|systematic review|revisi[oó]n sistem[aá]tica"
                r"|journal|peer.?reviewed|estudios? cient[ií]ficos?|estado del arte|state of the art|evidencia emp[ií]rica"
                r"|empirical|benchmark(?:s|ing)? (?:of|for|study)|literature|literatura cient[ií]fica|tesis|abstract)\b",
    "health": r"\b(cl[ií]nic\w+|clinical|patients?|pacientes?|s[ií]ntomas?|symptoms?|enfermedad\w*|disease|medicamentos?"
              r"|drug|dosis|dosage|tratamiento m[eé]dico|c[aá]ncer|diabetes|vacunas?|vaccines?|sleep|sue[nñ]o)\b",
    "law": r"\b(ley|leyes|decreto|reglamento|sunat|sunafil|indecopi|c[oó]digo (?:civil|penal|procesal|de protecci[oó]n)"
           r"|art[ií]culo \d+|norma legal|jurisprudencia|casaci[oó]n|resoluci[oó]n|r[eé]gimen laboral|cts|gratificaci[oó]n\w*"
           r"|law|statute|regulations?|legal|gdpr|court ruling|lawsuit|tax(?:es)?|labou?r law|impuesto|tributari\w+|renta de|d\.?s\.? ?\d+|gob\.pe|visa|visado|residencia temporal|blue card)\b",
    "jobs": r"\b(empleos?|trabajo remoto|vacantes?|pr[aá]cticas? (?:pre)?profesional\w*|practicantes?|convocatoria|becas?"
            r"|scholarships?|internships?|interns?|trainee|careers?|hiring|job openings?|hackathons?|sueldos?|salar(?:y|ies|ios?))\b",
    "local": r"\b(cusco|cuzco|lima|arequipa|tripadvisor|google maps|rese[nñ]as de|cerca de|near me|opening hours|address of"
             r"|restaurants?|bakery|bakeries|hotels?|phone number|restaurantes?|pasteler[ií]as?|cafeter[ií]as?|hoteles?|horarios?|direcci[oó]n|tel[eé]fono"
             r"|instagram|tiktok|facebook\.com|linktree)\b",
    "code": r"\b(github|gitlab|open.?source|c[oó]digo abierto|self.?host\w*|licen[cs]e|licencia|sdk|cli|api|npm|pypi|docker"
            r"|python|javascript|typescript|rust|react|postgres\w*|framework|librer[ií]a|repo(?:sitory)?|changelog"
            r"|release notes|error code|stack ?trace|linux|ssh|css)\b",
}
# Earlier wins on a tie: the specific evidence type matters more than the generic one.
ORDER = ["academic", "law", "health", "jobs", "local", "code"]

RECENT = re.compile(
    r"\b(hoy|ayer|esta semana|este mes|[uú]ltim[oa]s?|recientes?|actual(?:es|mente)?|today|yesterday|this week|latest"
    r"|newest|current(?:ly)?|noticias?|news|breaking|ahora)\b", re.I)
COMPARE = re.compile(
    r"\b(vs\.?|versus|compar\w+|diferencias?|differences?|mejor(?:es)?|best|top \d+|alternativ\w+|alternatives?"
    r"|cu[aá]l conviene|pros|trade-?offs?|ranking)\b", re.I)
DEEP = re.compile(
    r"\b(investiga\w*|a fondo|en profundidad|deep research|in.?depth|comprehensive|exhaustiv\w+|estado del arte"
    r"|state of the art|landscape|informe completo|todas las opciones)\b", re.I)
WHY = re.compile(r"\b(por qu[eé]|why|c[oó]mo (?:afecta|influye|funciona)|how does|impact\w*|efectos? de|effects? of)\b", re.I)


@dataclass(frozen=True)
class Level:
    engines: int  # general web engines
    count: int  # results asked from each engine
    keep: int  # results returned after fusion
    pages: int  # pages opened


# From bench/README.md: two engines are enough, and ten pages found nothing that six did not.
LEVELS = [Level(1, 10, 10, 0), Level(2, 10, 12, 2), Level(2, 10, 15, 5), Level(2, 15, 20, 8)]
LEVEL_NAMES = ["quick", "normal", "comparison", "deep"]

# While Parallel has a key and balance it takes Exa's place. Octen's balance is given once, so it only steps in.
WEB = ["keenable", "exa"]
FALLBACK = ["exa", "octen", "parallel", "keenable", "duckduckgo"]
# Specialised sources by topic: (engine, lowest depth that uses it).
SPECIAL = {
    "academic": [("openalex", 0), ("arxiv", 1), ("crossref", 2)],
    "health": [("europepmc", 0), ("openalex", 2)],
    "code": [("github", 1)],
    "local": [("google", 1)],
    "jobs": [("google", 2)],
}


@dataclass
class Plan:
    topic: str
    depth: int
    engines: list[str]
    level: Level
    recent: bool
    reason: str


def topic_of(question: str) -> str:
    scores = {name: len(re.findall(pattern, question, re.I)) for name, pattern in TOPICS.items()}
    best = max(scores.values())
    return next(name for name in ORDER if scores[name] == best) if best else "general"


def depth_of(question: str, queries: int = 1) -> tuple[int, str]:
    if DEEP.search(question):
        return 3, "asks for research"
    signals = []
    if COMPARE.search(question):
        signals.append("compares options")
    if WHY.search(question):
        signals.append("asks for causes or effects")
    if queries >= 3 or question.count("?") > 1:
        signals.append("has several parts")
    if len(question.split()) > 22:
        signals.append("is long")
    if len(signals) >= 2 or "compares options" in signals or "has several parts" in signals:
        return 2, " and ".join(signals)
    if signals:
        return 1, signals[0]
    if RECENT.search(question):
        return 1, "asks for current facts"
    if len(question.split()) <= 7 and not re.search(r"\d{3,}", question):
        return 0, "one fact"
    return 1, "ordinary question"


def plan(question: str, depth: int | None = None, topic: str | None = None, queries: int = 1,
         engines: list[str] | None = None) -> Plan:
    topic = topic or topic_of(question)
    if depth is None:
        depth, reason = depth_of(question, queries)
    else:
        reason = "chosen by the caller"
    level = LEVELS[depth]
    chosen = engines or WEB[: level.engines] + [
        name for name, lowest in SPECIAL.get(topic, []) if depth >= lowest]
    return Plan(topic, depth, chosen, level, bool(RECENT.search(question)), reason)
