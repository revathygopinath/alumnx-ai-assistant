"""Searches the Alumnx Knowledge Base for the parts that match a question."""
import math
import re
from pathlib import Path

FILE = Path(__file__).parent / "knowledge_base.md"

# Words that appear in almost every question, so they don't help the search.
IGNORE = set("a an and are at be by can could did do does for from have how i in is it me my "
             "of on or tell that the their there they this to was we what when where which who "
             "will with would you your about".split())

# People ask in their own words. This adds the words the document uses.
SAME_MEANING = {
    "price": "fee", "cost": "fee", "much": "fee", "pay": "fee", "expensive": "fee",
    "founder": "founded ceo vijender", "owner": "founder ceo", "ceo": "founder",
    "start": "dates cohort", "begin": "dates cohort", "duration": "week dates", "long": "week dates",
    "timing": "live session ist", "time": "live session ist",
    "course": "program accelerator", "syllabus": "curriculum", "learn": "curriculum", "teach": "curriculum", "taught": "curriculum",
    "location": "office", "located": "office", "address": "office", "contact": "phone email",
    "fde": "role customer", "referral": "placement", "placement": "job", "guarantee": "job", "student": "alumni stories", "alumni": "stories",
    "hackathon": "hunt", "win": "prizes", "winner": "prizes",
}


def get_words(text):
    """Turn text into simple search words: "The Courses?" becomes ["course"]."""
    words = []
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if word in IGNORE:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
            word = word[:-1]  # courses -> course
        words.append(word)
    return words


def load_sections():
    """Cut the document into small sections, one for each heading."""
    sections = []
    main_title = ""
    for part in re.split(r"\n(?=#)", FILE.read_text(encoding="utf-8")):
        heading, _, body = part.partition("\n")
        if not heading.startswith("#"):
            continue
        title = heading.strip("# ")
        if heading.startswith("### "):
            title = f"{main_title}: {title}"  # a small heading also needs its parent's name
        else:
            main_title = title
        if body.strip():
            sections.append({"title": title, "text": body.strip(),
                             "title_words": set(get_words(heading)), "words": set(get_words(title + " " + body))})
    return sections


SECTIONS = load_sections()  # done once, when the app starts


def search(question, limit=5):
    """Return the sections that best match the question, best first."""
    # Almost every section is about Alumnx, so its name doesn't help us choose one.
    topic = re.sub(r"alumnx( ai)?( labs?)?", " ", question.lower())
    words = set(get_words(topic) or get_words(question))
    for word in list(words):
        words.update(get_words(SAME_MEANING.get(word, "")))

    results = []
    for section in SECTIONS:
        score = 0
        for word in words & section["words"]:
            # A rare word, like "refund", tells us more than a common one, like "program".
            found_in = sum(word in other["words"] for other in SECTIONS)
            points = math.log(1 + len(SECTIONS) / found_in)
            score += points * 2 if word in section["title_words"] else points
        if score > 0:
            results.append((score, section))

    results.sort(key=lambda result: result[0], reverse=True)
    return [section for score, section in results[:limit]]
