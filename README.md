# WordPress RAG Chatbot

A chatbot for WordPress websites. It answers visitors' questions using only the site's own content (RAG: retrieval-augmented generation) and links to the right page. I built it for Thimphu TechPark Limited (TTPL), Bhutan's first IT park, where it runs on https://thimphutechpark.bt.

**Built with:** Langflow, Python, FastAPI, Ollama, Gemini, SQLite, nginx, systemd, JavaScript

## What it does

- Answers questions about services, people, tenders, vacancies and location, with a link to the source page
- Understands follow-up questions ("Who is the CEO?" and then "What is his role on the board?")
- Knows which vacancies and tenders are open **today**
- Updates itself from the website every 12 hours, and only processes pages that changed
- Says so when the answer isn't on the website, and declines off-topic questions
- Deletes old conversations by itself, after 30 days without a new message
- Streams its answers word by word, in a chat window that visitors can enlarge

## How it works

```mermaid
flowchart TD
    V[Visitor's browser<br>chat widget] -->|HTTPS| N[nginx]
    N --> P[Proxy, FastAPI<br>message limits, hides the API key]
    P --> L[Langflow<br>rewrite question, search, answer]
    L --> G[Gemini<br>writes the answer]
    L --> D[(Vector store<br>SQLite)]
    W[WordPress REST API] -->|every 12 hours| S[Sync flow<br>only changed pages]
    S --> D
    O[Ollama<br>embeddings] --> S
    O --> L
```

## Problems I solved

| Problem | Solution |
|---|---|
| An agent skipped the search and made things up | A fixed pipeline that always searches first |
| The model got dates, counts and "is it open?" wrong | Python works these out, and the model only writes the sentences |
| Searching by meaning alone missed names | Hybrid search: keywords (BM25) and embeddings together |
| Follow-up questions found nothing | The question is rewritten as a complete one before searching |
| A list cut between two stored pieces came out incomplete | Short pages are given to the model whole |
| A failed website fetch could empty the database | The sync stops if it would delete more than half the documents |
| An API key in the browser could be stolen | A small proxy keeps the key and limits messages per visitor |

**Testing:** 28 fixed questions cover facts, people, dates, follow-ups and off-topic messages. The first full run passed 19 of 27. After improving the search and the prompt, 27 of 28 pass, and the last one is partly right.

## What's in this repo

| Path | What it is |
|---|---|
| `flows/` | The two Langflow flows. Import them, don't read them: see [flows/README.md](flows/README.md) |
| `components/` | The Python code of the three custom Langflow components |
| `prompts/` | The prompt that writes the answers |
| `supplement/` | Extra facts the website doesn't state clearly |
| `proxy/` | The FastAPI service between the widget and Langflow |
| `script.js`, `index.html` | The chat widget, and a page to test it |
| `tests/run_eval.py` | Asks the 28 test questions and saves the answers |
| `deploy/` | Templates for running it on a Linux server |

## Values you need to fill in

This repo contains no real keys, passwords or server details. Replace these placeholders with your own:

| Placeholder | What to put there | Where |
|---|---|---|
| `YOUR_LANGFLOW_API_KEY` | Langflow > Settings > Langflow API Keys | `proxy/.env`, `deploy/sync.conf` |
| `YOUR_CHAT_FLOW_ID` | ID of *Advance RAG Pipeline*: the part after `/flow/` in its address | `proxy/.env` |
| `YOUR_SYNC_FLOW_ID` | ID of *TTPL Sync*, found the same way | `deploy/sync.conf` |
| `YOUR_WEBSITE` | Website that shows the chatbot, for example `example.com` | `proxy/.env` |
| `YOUR_USER` | Your user name on the server | `deploy/` |
| `YOUR_ADMIN_NAME`, `YOUR_ADMIN_PASSWORD` | A Langflow login you choose | `~/langflow/.env` |
| `YOUR_DOMAIN` | Address of your chatbot server, for example `ai.example.com` | nginx file |
| `YOUR_GATEWAY_IP` | Address of a gateway in front of your server, if you have one | nginx file |
| `YOUR_STAFF_NAME`, `YOUR_SHARED_NAME` | Names from the website's staff page | `tests/run_eval.py` |

The Gemini key goes into Langflow itself, not into a file.

## Run it on your computer

These steps are for macOS and Linux. On Windows, use [WSL](https://learn.microsoft.com/windows/wsl/install). You need [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com) (running) and a [Gemini API key](https://aistudio.google.com/apikey).

**1. Get the code**
```bash
git clone THIS_REPO_ADDRESS wordpress-rag-chatbot
cd wordpress-rag-chatbot
```
Copy the address from the green **Code** button.

**2. Download the embedding model**
```bash
ollama pull nomic-embed-text
```

**3. Install and start Langflow**
```bash
mkdir -p ~/langflow/data
uv venv --python 3.13 ~/langflow/.venv
uv pip install --python ~/langflow/.venv/bin/python langflow==1.13.3
LANGFLOW_CONFIG_DIR=~/langflow/data LANGFLOW_SAVE_DB_IN_CONFIG_DIR=true LANGFLOW_AUTO_LOGIN=true ~/langflow/.venv/bin/langflow run --host 127.0.0.1 --port 7860
```
The first start takes a few minutes. Leave this terminal open. Automatic login is only for your own computer; the server setup below uses a password.

**4. Add the flows**
1. Open http://127.0.0.1:7860 and drag both `.json` files from `flows/` onto the page that lists the flows.
2. Add your Gemini key: Settings > Model Providers > Google Generative AI.
3. Open **TTPL Sync** and click the play button on **TTPL Vector Sync**. This reads the website and creates the vector store.
4. Open **Advance RAG Pipeline**, click **Playground** and ask a question.

**5. Start the proxy** (new terminal, in the repo folder)
```bash
cd proxy
uv venv --python 3.13
uv pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
```
Fill in `YOUR_CHAT_FLOW_ID` and `YOUR_LANGFLOW_API_KEY` in `.env`, then:
```bash
.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000
```

**6. Open the chat widget** (new terminal, in the repo folder)
```bash
python3 -m http.server 5500 --bind 127.0.0.1
```
Open http://localhost:5500 (type `localhost`, not `127.0.0.1`) and click the chat bubble.

## Put it on a server

For Ubuntu. Do steps 1 to 5 above on the server, with the repo in your home folder and two differences: skip the last command of step 3, and don't start the proxy by hand.

1. **Langflow settings:** copy `deploy/langflow.env.example` to `~/langflow/.env`, fill it in and run `chmod 600 ~/langflow/.env`.
2. **Services:** replace `YOUR_USER` in the files below, then copy them to `/etc/systemd/system/`.
   ```bash
   sudo cp deploy/langflow.service deploy/chatbot-proxy.service deploy/chatbot-sync.service deploy/chatbot-sync.timer deploy/chatbot-cleanup.service deploy/chatbot-cleanup.timer /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now langflow
   ```
3. **Flows and proxy:** import the flows as in step 4, fill in `proxy/.env`, then start the proxy with `sudo systemctl enable --now chatbot-proxy`. Langflow only accepts connections from the server itself, so open it from your computer through a tunnel: `ssh -N -L 7860:127.0.0.1:7860 YOUR_USER@YOUR_SERVER`
4. **Automatic sync:** copy `deploy/sync.conf.example` to `deploy/sync.conf`, fill it in, run `chmod 600 deploy/sync.conf`, then `sudo systemctl enable --now chatbot-sync.timer`. For the daily cleanup of old chats, also run `sudo systemctl enable --now chatbot-cleanup.timer`.
5. **nginx:** fill in `deploy/nginx-site.conf` and put it in `/etc/nginx/sites-enabled/` in place of the default site. Copy `script.js` to `/var/www/chatbot/`. Check with `sudo nginx -t`, then `sudo systemctl reload nginx`.
6. **HTTPS and firewall:** add a certificate (for example with Certbot) unless a gateway already handles HTTPS. Allow only SSH and web traffic through the firewall, and **allow SSH first**.
7. **Add it to your website:** put `https://YOUR_WEBSITE` in `ALLOWED_ORIGINS` in `proxy/.env`, run `sudo systemctl restart chatbot-proxy`, and add this line to your web pages:
   ```html
   <script src="https://YOUR_DOMAIN/chatbot/script.js" data-api-url="https://YOUR_DOMAIN/chatbot/chat" defer></script>
   ```

## Use it for another website

The site must run on WordPress with its REST API open. To check, open `https://YOUR_WEBSITE/wp-json/wp/v2/posts` in a browser: you should see data, not an error.

**1. Which website to read:** in the **TTPL Sync** flow, on the **WordPress Fetcher** node, change:
- *Site URL*: the new website
- *Exclude Patterns*: pages to skip (words from their title or address). Clear the TTPL ones
- *Supplement Documents*: facts the website doesn't state clearly. Replace the TTPL text, or leave it empty

**2. Where to store it:** give **Database File** a new name, for example `~/langflow/data/newsite.sqlite`, on **TTPL Vector Sync** and on **TTPL Website Search** (in Advance RAG Pipeline). Both must be the same. Then run the sync.

**3. How it answers:** in **Answer Prompt**, change the organisation's name, description, links, contact details, and the rules about tenders and jobs.

**4. How it looks:** in `script.js`, search for `Thimphu`, `TechPark` and `TTPL`. Change the name, greeting, quick questions, contact email and `TIME_ZONE`.

**5. Tests:** replace the questions in `tests/run_eval.py` with your own.

**What may not carry over**
- **Open or closed notices** only work for posts whose address contains the date, like `/2026/12/16/title/` (WordPress: Settings > Permalinks > Day and name).
- **The staff directory** was written for the team blocks on TTPL's pages. Other layouts are read as normal text.
- **Dates** follow the time zone of the machine it runs on.

## Privacy

Visitors' messages are sent to Google's Gemini. On Gemini's free tier, Google may use them to improve its products, so use the paid tier or your own model for real visitors.

## Credits

- Built for Thimphu TechPark Limited (TTPL)
- For the chat widget (`script.js`), I adapted an existing one to this backend
