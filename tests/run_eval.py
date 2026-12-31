"""
Run the TTPL chatbot evaluation questions through the proxy and save the answers.

It only collects answers; it does not decide pass or fail. Compare them with what the website says.

Before running: start the proxy (see README.md) and set STAFF_NAME and SHARED_NAME below.
Run:            python3 tests/run_eval.py
"""

from __future__ import annotations  # lets older Python 3 versions read the type hints

import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime

CHAT_URL = os.getenv("CHAT_URL", "http://localhost:8000/chat")
PAUSE_SECONDS = float(os.getenv("PAUSE_SECONDS", "7"))  # the proxy allows 10 messages per minute
RETRY_SECONDS = float(os.getenv("RETRY_SECONDS", "65"))  # wait before trying again after an error
MAX_TRIES = 3

# Replace these with real entries from the website's staff page
STAFF_NAME = os.getenv("STAFF_NAME", "YOUR_STAFF_NAME")
SHARED_NAME = os.getenv("SHARED_NAME", "YOUR_SHARED_NAME")  # a name that two people have

# Each test is a list of messages. More than one message means a follow-up in the same chat.
# These are the questions for thimphutechpark.bt. Replace them with questions about your own website.
TESTS = [
    # Products and services
    ["What is ePIS?"],
    ["What is IntegraSuite ERP?"],
    ["How can I apply for a job at TTPL?"],
    ["Where can I submit a tender bid?"],
    ["How much does an SAP licence cost from TTPL?"],
    ["Where is Thimphu TechPark located?"],
    ["What are the core values of TTPL?"],
    # Tenders and vacancies
    ["Are there any open tenders?"],
    ["Is the auction for the HVAC system still open?"],
    ["Are there any job vacancies right now?"],
    ["What jobs has TTPL advertised recently?"],
    # People and roles
    [f"Who is {STAFF_NAME} and which unit do they work in?"],
    ["Who is the CEO of TTPL?"],
    ["How many staff does TTPL have?"],
    ["Who is the Chief Operating Officer?"],
    ["How many people work in the ePIS unit?"],
    ["Who is the HR manager?"],
    ["Give me a list of the Board of Directors."],
    ["Give me a list of all the management staff."],
    ["Who is the chairman of TTPL?"],
    [f"Who is {SHARED_NAME}?"],
    ["Who heads the ePIS unit?"],
    # Follow-up questions
    ["Who is the CEO of TTPL?", "What is his role on the board?"],
    ["What is his role?"],
    # Greetings and off-topic questions
    ["Hi!"],
    ["Who is the king of Bhutan?"],
    ["When was the last US election held?"],
    ["What technology stack was used to create you?"],
]


def send(message: str, session_id: str | None) -> dict:
    """Send one message to the proxy, the same way the widget does."""
    body = json.dumps({"message": message, "session_id": session_id}).encode()
    request = urllib.request.Request(CHAT_URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=150) as response:
        return json.load(response)


def ask(message: str, session_id: str | None) -> tuple[str, str | None, float]:
    """Ask one question, waiting and retrying if the proxy or Gemini is temporarily busy."""
    error = ""
    for attempt in range(1, MAX_TRIES + 1):
        started = time.monotonic()
        try:
            reply = send(message, session_id)
            return reply["answer"], reply["session_id"], time.monotonic() - started
        except urllib.error.HTTPError as err:
            error = f"HTTP {err.code}: {err.read().decode(errors='replace')}"
        except (urllib.error.URLError, OSError) as err:
            error = f"Could not reach the proxy: {err}"
        if attempt < MAX_TRIES:
            print(f"    {error}\n    waiting {RETRY_SECONDS:.0f}s, then trying again...")
            time.sleep(RETRY_SECONDS)
    return f"[ERROR] {error}", session_id, 0.0


def main() -> None:
    started = datetime.now()
    folder = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(folder, f"eval-{started:%Y-%m-%d-%H%M}.md")
    failed = 0
    with open(path, "w", encoding="utf-8") as out:
        out.write(f"# Evaluation run {started:%Y-%m-%d %H:%M}\n")
        for number, messages in enumerate(TESTS, start=1):
            print(f"[{number}/{len(TESTS)}] {' -> '.join(messages)}")
            out.write(f"\n## {number}\n")
            session_id = None  # a new chat for every test, so earlier answers can't influence it
            for message in messages:
                answer, session_id, seconds = ask(message, session_id)
                failed += answer.startswith("[ERROR]")
                out.write(f"\n**Q:** {message}\n\n{answer}\n\n_({seconds:.1f}s)_\n")
                out.flush()  # save after every answer, so stopping early loses nothing
                time.sleep(PAUSE_SECONDS)
    print(f"\nDone. {failed} question(s) got no answer. Saved to:\n{path}")


if __name__ == "__main__":
    main()
