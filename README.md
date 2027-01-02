# Alumnx AI Assistant

A WhatsApp-style chat assistant for Alumnx AI Labs. It answers questions about Alumnx, reads your resume and finds matching jobs on Alumnx Jobs. A dashboard shows how well it is doing and what it costs.

**Live app:** https://alumnx-ai-assistant-smoky.vercel.app

Built for the Alumnx AI FDE Talent Hunt.

## What it can do

- **Answers questions about Alumnx** using only the Knowledge Base. If the answer is not there, it says so instead of guessing.
- **Remembers** the current chat, and your past chats when you come back in the same browser.
- **Reads a resume** (PDF or Word) and finds suitable jobs through the Alumnx Jobs MCP server, with the reason, missing skills and a link for each job.
- **Shows tokens and cost** for every reply, step by step.
- **Dashboard** with question types, sentiment, feedback, response time, errors, unanswered questions, and the full story of each chat. Feedback from people (**Human Provided**) and Gemini's estimate (**AI Evaluated**) are always shown separately.

## Results

I gave the app an exam with 30 questions and 3 made-up resumes. It uses the real Gemini model and the real jobs portal.

| Measure | Result |
|---|---|
| Correct answers | 30 out of 30 |
| Search found the right section | 25 out of 25 |
| Resume and job checks passed | 18 out of 18 |
| Average time for one question | 2.1 seconds |
| Average cost for one question | $0.0006 |

The exam covers facts, questions the document cannot answer, memory, a prompt attack, and job matching (for example, a fresher must not get a job that needs many years of experience). Every answer is in [evaluation/results.md](evaluation/results.md).

**What this does not prove:** answers are marked by checking for key words, and I wrote the questions myself. So 100% means it passed these tests, not that it can never be wrong.

## How it works

```mermaid
flowchart TD
    U[User in the browser] --> M[main.py<br>FastAPI server]
    M --> A[agent.py<br>Gemini chooses a tool]
    A --> K[knowledge.py<br>searches the Knowledge Base]
    M -->|resume upload| R[resume.py<br>reads the resume]
    R --> J[jobs.py<br>filters and ranks jobs]
    A --> J
    J -->|MCP| P[Alumnx Jobs portal]
    M --> D[(Database)]
    M -->|after the reply| V[review.py<br>mood and question type]
    V --> D
    D --> B[Dashboard]
```

1. The user asks a question. Gemini decides which tool it needs: Knowledge Base search, jobs by resume, or jobs by keyword.
2. The tool runs, and Gemini writes the reply using only what the tool found.
3. The reply, tokens, cost, time and tools used are saved.
4. After the reply, a separate step estimates the user's mood and the question type.

| File | Its job |
|---|---|
| `main.py` | Web server, daily limits and the dashboard password |
| `agent.py` | The agent: instructions, tools and memory |
| `gemini.py` | Connects to Gemini and counts tokens and cost |
| `knowledge.py`, `knowledge_base.md` | The Knowledge Base and its search |
| `resume.py`, `jobs.py` | Reading resumes, and finding and ranking jobs |
| `review.py`, `analytics.py` | Mood check, and the numbers for the dashboard |
| `database.py` | Saves everything |
| `static/` | The chat page and the dashboard page |
| `evaluation/` | The exam, the answer key and the results |

## Why I built it this way

- **One agent with three tools.** The job is small enough for one agent, so there are fewer Gemini calls, lower cost and less to go wrong. I call Gemini directly, without LangChain or LangGraph, so every step is easy to see and explain.
- **Keyword search, no vector database.** The Knowledge Base is one document with 47 sections. Each section is one chunk, and a word found in few sections counts more than a common word. Only the best 5 sections go to Gemini, which keeps tokens low. Search itself costs nothing.
- **gemini-3.1-flash-lite for every step.** It is fast and low-cost, and it passed the exam.
- **Rules first, AI second for jobs.** Plain code removes jobs that need too much experience. Gemini only ranks the rest. Job titles and links always come from the portal, so Gemini cannot invent them.

### A mistake I found and fixed

At first, "What are the fees?" got the reply that the fees were not specified. The likely reason was that the search question included the words "Alumnx AI Labs", which appear in many headings, so the wrong sections won. I now remove the company name before searching, and a word counts double only in a section's own heading. After that, the fees were found.

## Safety and cost

- Keys, the MCP link and passwords are kept in environment variables, never in the code.
- The app can only *search* for jobs. The MCP tool that creates jobs (`post_job`) is blocked in code.
- The resume file is not stored. Email, phone and links are hidden before the text goes to Gemini. Only skills, experience, qualifications and suitable job titles are kept.
- People can open only their own chats, and the dashboard needs a password.
- Daily limits (40 messages per person, 200 in total) protect the Gemini credit.
- `/health` shows whether the website is set up correctly, without showing any secret.

## Run it on your computer

You need Python 3.12.

```
git clone https://github.com/revathygopinath/alumnx-ai-assistant.git
cd alumnx-ai-assistant
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

On Mac or Linux, use `source .venv/bin/activate` and `cp .env.example .env` instead.

Open `.env` and fill in:

| Name | What it is |
|---|---|
| `GEMINI_FDE_TALENT_HUNT_KEY` | The Gemini key from Alumnx |
| `ALUMNX_MCP_URL` | Your private link to the Alumnx Jobs MCP server |
| `DASHBOARD_PASSWORD` | Any password you choose for the dashboard |

Start the app, then open http://localhost:8000:

```
uvicorn main:app
```

Run the exam (about 5 minutes):

```
python -m evaluation.run_exam
```

## Put it online

The live app runs on Vercel, with a Neon Postgres database in the same region. Import the repository in Vercel, add the three settings above plus `DATABASE_URL` (the Postgres connection string), and deploy. Without `DATABASE_URL`, the app saves in a local file, which is meant only for your own computer.

## If it needs to grow

- **More users:** the server keeps no chats in its own memory, so many copies can run at once. The first limit would be the Gemini key (30 requests a minute).
- **More documents:** keyword search works for one document. With many, I would add embeddings and a vector database, and use the exam to check that it really helps.
- **Dashboard:** it reads all saved chats each time. With thousands of chats, I would add the numbers up inside the database.
