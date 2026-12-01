# ShopAssist Project Overview

## What the project is

ShopAssist is a local, synthetic e-commerce storefront with an AI-assisted customer-care chat. A customer can browse products, manage a cart, place a mock order, and ask for help in natural language. The support assistant can help with order tracking estimates, delivery-address changes, returns, refunds, exchanges, product questions, and policy questions.

The main design principle is to use AI for understanding and conversation, while keeping important business decisions in ordinary application code. For example, the language model can understand that a customer wants a refund, but the Python rules engine decides whether that order is eligible.

## How a request moves through the system

```text
Customer
   |
   v
React/Vite storefront and chat
   |
   v
FastAPI endpoints
   |
   v
LangGraph conversation state machine
   |                 |                  |
   v                 v                  v
Ollama model     LangChain tools    Chroma search
understands and  read or update     retrieves policy
phrases text     customer data      and product text
                      |
                      v
              Python rules + SQLite
```

1. The React interface sends a chat message, customer selection, and session identifier to FastAPI.
2. The agent checks the conversation context and interprets the message. It uses deterministic matching for common intents and the local language model when more interpretation is needed.
3. LangGraph routes the turn through the appropriate conversation step, such as selecting an order, checking a return, or collecting an updated address.
4. When current records or an action are needed, the agent invokes a tool. Tools use the session's customer context to access that customer's data and write audit records.
5. The rules engine makes refund and return eligibility decisions. SQLite stores synthetic customer, order, cart, refund, exchange, feedback, and audit data.
6. For policy or product questions, the retrieval component searches relevant text in Chroma. The model can phrase the response using retrieved information.
7. FastAPI returns the reply, quick-reply options, tool activity, and any order or resolution card to the frontend.

## Technologies and why they fit

| Technology | Purpose in ShopAssist | Why it fits this project |
|---|---|---|
| **Python 3.12** | Backend, agent, tools, rules, database access, and tests | The project uses Python AI and retrieval libraries, and Python keeps the decision logic and service code together. |
| **React 19** | Storefront, product pages, cart, checkout, order views, and chat UI | Component-based UI makes it practical to build an interactive demo and reuse chat, product, and order components. |
| **Vite** | Frontend development server and build tool | Provides a lightweight local development workflow for the React interface. |
| **FastAPI** | HTTP API connecting the frontend to application services | Provides a clear Python API layer with request/response validation and works naturally with the Python agent and database code. |
| **LangGraph** | Conversation flow and state transitions | Customer support is multi-turn: the agent may need an order, a reason, a confirmation, or a new address. Explicit graph state helps keep those steps organized instead of treating each message as an unrelated prompt. |
| **LangChain tools** | Callable operations for orders, addresses, refunds, returns, recommendations, and policy search | Tools give the agent named application operations to call, while the tool implementations keep database access and side effects in Python. |
| **Ollama** | Runs local language and embedding models | A local model service makes this demo usable without a hosted model API. It also keeps the model setup and inference on the developer's machine. |
| **Qwen 2.5 7B** | Configured chat model for interpreting less obvious text and phrasing answers | It is a locally runnable chat model selected for the demo's natural-language tasks. The model is not the authority for refund decisions. |
| **Nomic Embed Text** | Creates vectors for policy and product documents | Embeddings let the system retrieve text by meaning, not only exact keyword matches. |
| **SQLite** | Stores the synthetic relational application data | An embedded database is easy to initialize and present locally without setting up a separate database server. |
| **SQLAlchemy** | Defines and queries database records | It provides a Python ORM and transaction/session support for the application's relational data. |
| **Chroma** | Stores and searches policy and product embeddings | It is used for semantic retrieval of unstructured text. Exact order facts remain in SQLite instead. |
| **YAML plus a Python rules engine** | Defines return windows, refund limits, fees, and related policies | Keeping business thresholds outside prompts makes important decisions deterministic and easier to inspect or test. |
| **Pytest** | Tests rules, tools, API-related flows, and conversation scenarios | Automated tests help verify both individual eligibility decisions and multi-turn customer-care behavior. |
| **PowerShell** | `run_all.ps1` prepares and starts the local demo | It gives Windows users one launcher for dependencies, data preparation, and services. It also reseeds the synthetic database, so rerunning it resets demo changes. |

Configured model and application values are in [`config.yaml`](../config.yaml), with environment overrides documented in [`.env.example`](../.env.example). Python dependencies are listed in [`requirements.txt`](../requirements.txt).

## Important design choices

### AI for language, deterministic code for money

The agent uses a deterministic-first understanding path, with the local model available for uncertain messages and response phrasing. Refund eligibility, return windows, refund amounts, and pickup fees are evaluated by Python code and configuration, not by free-form model output. A refund action also requires an eligibility approval in the current session.

### SQL and vector search solve different problems

SQLite is used for exact, changing facts such as an order's status, amount, and address. Chroma is used to retrieve relevant policy or product descriptions from text. This avoids using semantic search where an exact database lookup is required.

### Guided conversation rather than an unrestricted chatbot

The state machine remembers the current order and the task in progress. This supports follow-up questions during a flow—for example, answering a delivery question while waiting for an updated address—without losing the original task.

## Demo scope and limitations

- The store, customers, and orders are synthetic. Checkout, refunds, exchanges, and address changes update the local demo database; they do not contact real providers.
- There is no live carrier integration. Delivery responses use stored order status and a demo estimate.
- The customer picker is for demonstration, not authentication. A production service would need authenticated identity and authorization.
- Business records are stored in SQLite, but conversation state is currently held in application memory and is lost when the backend process restarts.
- The app is designed as a local prototype, not a production-ready commerce or financial system.

## Short presentation script

> “ShopAssist is a synthetic e-commerce store with an AI customer-support assistant. Customers can browse and order products, then ask for help with their orders using normal language. React and Vite provide the storefront, FastAPI exposes the backend, and LangGraph manages multi-turn support conversations. Ollama helps interpret and phrase messages, while LangChain tools perform specific application operations. SQLite stores order data, Chroma retrieves policy and product information, and a Python rules engine makes eligibility and refund decisions. This separation makes the demo conversational while keeping business-critical decisions predictable. It is a local prototype, so its payments and shipping are simulated.”

## Useful project references

- [Architecture](ARCHITECTURE.md)
- [Demo walkthrough](DEMO.md)
- [Backend agent](../app/agent/graph.py)
- [Rules engine](../app/rules/engine.py)
- [Frontend application](../frontend/src/StoreApp.jsx)
- [Test suite](../tests)
