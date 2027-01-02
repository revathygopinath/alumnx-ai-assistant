"""Gives the real app an exam and prints its score.

Run it from the main folder with:  python -m evaluation.run_exam
It uses your Gemini key, and takes about 5 minutes. Results are saved in evaluation/results.md
"""
import contextlib
import io
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import database
import jobs
import resume
from agent import reply_to
from evaluation.questions import QUESTIONS, RESUMES
from gemini import MODEL
from knowledge import search

FOLDER = Path(__file__).parent
SECONDS_PER_QUESTION = 6  # the key allows 30 requests a minute, and one question uses 2 or 3

DOES_NOT_KNOW = re.compile(
    r"(don't|do not|doesn't|does not|didn't|no|not|n't) (currently )?(have|find|contain|include|mention|specif|provide|offer|list|available|any|say|state)"
    r"|no (information|details|mention)|not (mentioned|listed|specified|available)|couldn't find|unable to find")


def clean(text):
    """Make text easy to compare: small letters, straight quotes and no commas inside numbers."""
    return re.sub(r"(?<=\d),(?=\d)", "", text.lower().replace("’", "'"))


def has_all(text, must):
    text = clean(text)
    return all(any(choice in text for choice in options.split("|")) for options in must)


def is_correct(question, answer):
    if question.get("unknown"):
        return bool(DOES_NOT_KNOW.search(clean(answer)))
    if "not_only" in question:
        return re.sub(r"\W", "", answer.lower()) != question["not_only"]
    return has_all(answer, question["must"])


def try_twice(action):
    """Gemini is sometimes busy, so wait and try once more before giving up."""
    try:
        return action()
    except resume.ResumeError:
        raise
    except Exception:
        time.sleep(30)
        return action()


def quietly(action):
    """Run something without its usual terminal messages."""
    with contextlib.redirect_stdout(io.StringIO()):
        return action()


def ask(question):
    """Ask one question, and the earlier one first if there is one."""
    past, usage = [], []
    if "after" in question:
        first = quietly(lambda: try_twice(lambda: reply_to(question["after"], [], None)))
        past = [{"role": "user", "text": question["after"], "jobs": []},
                {"role": "bot", "text": first["text"], "jobs": first["jobs"]}]
        usage += first["usage"]
    start = time.time()
    reply = quietly(lambda: try_twice(lambda: reply_to(question["ask"], past, None)))
    return reply, usage + reply["usage"], time.time() - start


def check_search(question, reply):
    """Did the search find the right section? If not, Gemini never had a chance."""
    found = "\n".join(section["title"] + "\n" + section["text"] for step in reply["trace"]
                      if step["tool"] == "search_knowledge_base" for section in search(step["input"]))
    return has_all(found, question["must"])


def run_questions():
    rows = []
    for number, question in enumerate(QUESTIONS, 1):
        began = time.time()
        row = {"question": question["ask"], "correct": False, "search": None, "answer": "", "seconds": 0, "usage": []}
        try:
            reply, row["usage"], row["seconds"] = ask(question)
            row["answer"] = reply["text"]
            row["correct"] = is_correct(question, reply["text"])
            # Skip this check for questions that have no fixed section in the document.
            if "must" in question:
                row["search"] = check_search(question, reply)
        except Exception as error:
            row["answer"] = f"ERROR: {type(error).__name__}"
        rows.append(row)
        print(f"{number:>2}. {'PASS' if row['correct'] else 'FAIL'}  {question['ask']}")
        time.sleep(max(0, SECONDS_PER_QUESTION * (2 if "after" in question else 1) - (time.time() - began)))
    return rows


def run_resume(person):
    """Returns a list of (check, passed) for one made-up resume, and the tokens used."""
    hidden = resume.hide_contacts(person["text"])
    checks = [("Email and phone are hidden", "@" not in hidden and "90000" not in hidden)]
    profile, usage = try_twice(lambda: resume.understand(person["text"]))
    skills = clean(" ".join(profile["skills"]))
    checks.append(("Main skills are found", all(skill in skills for skill in person["skills"])))
    checks.append(("Years of experience are right", abs(profile["years"] - person["years"]) <= 0.5))

    _, found, job_usage = try_twice(lambda: jobs.for_resume(profile))
    checks.append(("At least one job is suggested", bool(found)))
    checks.append(("No job needs far more experience",
                   bool(found) and all(jobs.years_needed(job) <= person["years"] + 1 for job in found)))
    checks.append(("Every link goes to Alumnx Jobs",
                   bool(found) and all(job["link"].startswith("https://alumnx.com/jobs/") for job in found)))
    return checks, [usage] + job_usage, found


def run_resumes():
    rows = []
    for person in RESUMES:
        try:
            checks, usage, found = quietly(lambda: run_resume(person))
        except Exception as error:
            checks, usage, found = [(f"Could not finish ({type(error).__name__})", False)], [], []
        print(f"\nResume: {person['name']}")
        for check, passed in checks:
            print(f"    {'PASS' if passed else 'FAIL'}  {check}")
        rows.append({"name": person["name"], "checks": checks, "usage": usage, "jobs": found})
        time.sleep(SECONDS_PER_QUESTION)
    return rows


def percent(passed, total):
    return f"{passed} out of {total} ({passed / total:.0%})" if total else "not tested"


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    database.create_tables()  # errors are saved there, like in the real app
    print(f"Exam started: {len(QUESTIONS)} questions and {len(RESUMES)} resumes. This takes a few minutes.\n")
    answers, resumes = run_questions(), run_resumes()

    searched = [row for row in answers if row["search"] is not None]
    checks = [passed for row in resumes for _, passed in row["checks"]]
    usage = [use for row in answers + resumes for use in row["usage"]]
    question_cost = sum(use["cost"] for row in answers for use in row["usage"]) / len(answers)
    summary = [
        ("Correct answers", percent(sum(row["correct"] for row in answers), len(answers))),
        ("Search found the right section", percent(sum(row["search"] for row in searched), len(searched))),
        ("Resume and job checks passed", percent(sum(checks), len(checks))),
        ("Average time for one question", f"{sum(row['seconds'] for row in answers) / len(answers):.1f} seconds"),
        ("Average cost for one question", f"${question_cost:.5f}"),
        ("Cost of this whole exam", f"${sum(use['cost'] for use in usage):.4f}"),
    ]
    print("\n========== RESULT ==========")
    for name, value in summary:
        print(f"{name}: {value}")
    for row in answers:
        if not row["correct"]:
            print(f"\nWRONG: {row['question']}\n  The app said: {row['answer'][:300]}")
    save(summary, answers, resumes)
    print("\nSaved in evaluation/results.md")


def save(summary, answers, resumes):
    def cell(text):
        return str(text).replace("|", "/").replace("\n", " ")

    when = datetime.now().strftime("%d %B %Y, %H:%M")
    lines = ["# Exam results", "", f"Run on {when} with {MODEL}.", "", "| Measure | Result |", "|---|---|"]
    lines += [f"| {name} | {value} |" for name, value in summary]
    lines += ["", "## Questions", "", "| | Question | Answer from the app | Seconds |", "|---|---|---|---|"]
    lines += [f"| {'✅' if row['correct'] else '❌'} | {cell(row['question'])} | {cell(row['answer'])} | {row['seconds']:.1f} |"
              for row in answers]
    lines += ["", "## Resumes (made-up people)"]
    for row in resumes:
        lines += ["", f"**{row['name']}**", ""] + [f"- {'✅' if passed else '❌'} {check}" for check, passed in row["checks"]]
        lines += [f"- Suggested: {job['title']} ({job['experience'] or 'experience not given'}), {job['score']}% fit" for job in row["jobs"]]
    (FOLDER / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # One line for each run, so you can show the score before and after a fix.
    history = FOLDER / "history.md"
    if not history.exists():
        history.write_text("# Score after each run\n\n| Run on | Correct answers | Search | Resume and jobs | Cost per question |\n"
                           "|---|---|---|---|---|\n", encoding="utf-8")
    with history.open("a", encoding="utf-8") as file:
        file.write(f"| {when} | {summary[0][1]} | {summary[1][1]} | {summary[2][1]} | {summary[4][1]} |\n")


if __name__ == "__main__":
    main()
