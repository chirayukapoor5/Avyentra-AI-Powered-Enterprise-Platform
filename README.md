# Avyentra

**Find the company document that supports a decision.**

An employee or AI agent can ask Avyentra a question about company records. Avyentra searches the documents the caller has permission to read and shows the words from the source, where they appear, and which version they came from. That makes it easier to check a decision before someone acts on it.

[![CI workflow](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/chirayukapoor5/Avyentra-AI-Powered-Enterprise-Platform/actions/workflows/ci.yml)

## Example: Who owns Checkout?

A software test for an online store's Checkout page fails. Before an AI agent opens a support ticket, it needs to find the team responsible and decide how urgently the issue should be handled.

1. **Find the owner.** The company record says **IT Operations owns Checkout**.
2. **Check the urgency.** The severity guide says a failed test is **Routine** when there is no confirmed impact on customers.
3. **Show the source.** The agent or employee can check the original document and see which version supports the answer.

### The source is available

![Avyentra answers who owns Checkout and cites version 1 of the ownership document](assets/screenshots/checkout-evidence.png)

Avyentra shows **“Checkout is owned by IT Operations.”** The button under the answer names the file, version, and section. Click it to download the source and verify the excerpt.

### The source becomes unavailable

![Avyentra reports that it could not find enough evidence after the ownership document was restricted](assets/screenshots/checkout-evidence-unavailable.png)

In this example, the reader loses access to the ownership document. The same question now gets **“I could not find enough evidence using the available documents.”** The restricted document disappears from the reader's list.

## What Avyentra does

| What you can do | Why it matters |
| --- | --- |
| Add PDF, Word, Markdown, and text files | Employees and agents can find policies and procedures in one place. |
| Search by question or look up a named policy | You can find a relevant passage or go straight to a known record. |
| Check the excerpt, source, and version | You can see exactly what supports an answer and which copy was used. |
| Keep access scoped to the caller | Employees and agents only see records their account is allowed to read. |
| Recheck evidence before acting | An agent can see whether the source changed, expired, became unavailable, or has competing records for the same policy category. |

Avyentra works on its own as a company knowledge workspace. Developers can also connect agents through five read-only HTTP and MCP tools. [Tool contracts and examples](docs/AGENT_EVIDENCE.md)

## How it works with AgentShield

Avyentra gives the agent and reviewer the company records behind a proposed ticket. AgentShield checks permissions, handles approval, and verifies that the ticket system created it. Before the ticket is sent, AgentShield asks Avyentra whether the reviewed evidence is still current and accessible. [AgentShield incident walkthrough](https://github.com/chirayukapoor5/agentshield/blob/main/docs/EVIDENCE_INCIDENT_DEMO.md)

## Try Avyentra on its own

Run these commands from a fresh Avyentra checkout with Python 3.12. The local example uses fictional Checkout records and runs without a paid model API.

```sh
python -m pip install -r requirements-workspace.txt
python -m app.knowledge.incident_seed --key-file .workspace/incident-reader.key
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open the [knowledge workspace](http://127.0.0.1:8000/workspace/). Sign in with the token in `.workspace/incident-reader.key`, then ask **“Who owns Checkout?”** The [deployment guide](DEPLOYMENT_GUIDE.md) covers Docker and optional local models.

## Project reference

- [Architecture](ARCHITECTURE.md) and [security model](SECURITY.md)
- [Benchmarks, earlier experiments, and raw results](PROJECT_REFERENCE.md)
- [Known limitations](KNOWN_LIMITATIONS.md) and [project attribution](CONTRIBUTIONS.md)

The original application and design assets came from [aramradif/Enterprise-AI-Platform](https://github.com/aramradif/Enterprise-AI-Platform). See the [project reference](PROJECT_REFERENCE.md#engineering-and-review) for the licensing and attribution notes.
