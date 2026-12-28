# Langflow flows

These two `.json` files are the chatbot's flows. **You don't read or edit them by hand.** A `.json` export is how Langflow saves a flow: every component, its settings, its code and the lines between them. Import it into Langflow and you see the boxes and lines again.

## Open a flow

1. Start Langflow **1.13.3** (see the [main README](../README.md)) and open it in the browser.
2. Go to the page that lists the flows and drag both `.json` files onto it.
3. Click a flow to see it as connected components.

The custom components' code is inside the JSON, so there is nothing separate to install.

## Before you run them

| Check | Where | Value |
|---|---|---|
| Gemini key | Settings > Model Providers > Google Generative AI | Your own key. It is never in the export |
| Ollama address | **Ollama Embeddings** node, in both flows | `http://localhost:11434`, with `nomic-embed-text` installed |
| Vector store | **Database File** field on **TTPL Vector Sync** and **TTPL Website Search** | `~/langflow/data/ttpl_vectors.sqlite`. It must be the same in both flows |

Then run **TTPL Sync first**. It creates the vector store. Without it, the chat flow has nothing to search.

## Flow 1: TTPL Sync

Reads the website and fills the vector store. Can run by itself on a schedule (see `deploy/`).

```mermaid
flowchart LR
    F[WordPress Fetcher] -->|documents| S[TTPL Vector Sync]
    E[Ollama Embeddings] -->|embedding model| S
    S --> D[(ttpl_vectors.sqlite)]
```

| Component | What it does | Code |
|---|---|---|
| WordPress Fetcher | Gets the pages and posts through the WordPress API, and adds the text from `supplement/` | `components/wordpress_fetcher.py` |
| Ollama Embeddings | Turns text into numbers that represent its meaning | built in |
| TTPL Vector Sync | Saves new and changed pages, skips the rest | `components/vector_sync.py` |

To run it by hand, click the play button on **TTPL Vector Sync**.

## Flow 2: Advance RAG Pipeline

Answers one question. The proxy runs this flow for every message.

```mermaid
flowchart LR
    I[Chat Input] -->|question| R[Rewrite Prompt]
    H[Message History] -->|last 6 messages| R
    R --> L1[Language Model 1]
    L1 -->|standalone question| S[TTPL Website Search]
    E[Ollama Embeddings] -->|embedding model| S
    S -->|search results| A[Answer Prompt]
    L1 -->|standalone question| A
    A --> L2[Language Model 2]
    L2 --> O[Chat Output]
```

| Component | What it does |
|---|---|
| Rewrite Prompt + Language Model 1 | Turns a follow-up like "what is his role?" into a full question, using the conversation so far. Temperature 0 |
| TTPL Website Search | Finds the matching content by meaning and by keywords. Works out dates, open notices and people in code (`components/vector_search.py`) |
| Answer Prompt | The rules for answering (`prompts/answer_prompt.txt`) |
| Language Model 2 | Writes the answer. Temperature 0.1 |

To try it, open the flow and click **Playground**.

## After changing a flow

Export it (⋯ > Export), leave the option to save API keys **unticked**, replace the file here and commit it. The files in `components/` and `prompts/` are readable copies of what is inside the flows, so update them too.
