# 08 Agent

The FCR agent answers questions about Bermuda insurers' Financial Condition Reports with tools, and
keeps each conversation in Lakebase so a follow-up ("And in 2023?") is answered in context.

```bash
# Set up and check the tools, the Genie space and the session table (four tasks, in parallel)
databricks bundle deploy -t dev
databricks bundle run fcr_agent -t dev
# Then talk to the agent from your machine
env -u DATABRICKS_WORKSPACE_ID DATABRICKS_CONFIG_PROFILE=<profile> uv run python notebooks/03_agent/fcr_agent.py
```

## Tools

Each technique the course covers is used once, where it fits best:

| Tool | Technique | Answers | Module |
|---|---|---|---|
| `search_fcr` | Lakebase pgvector | Which passages discuss a topic, filtered by insurer, year or licence class | `agent_tools.py`, `vector_search.py` |
| `get_fcr_details` | Unity Catalog function, through managed MCP | Which FCRs an insurer has: years, class, business, PDF links | `uc_functions.py` |
| `extract_fcr_content` | Custom Python function | The full text of one cited page, to quote its figures | `agent_tools.py`, `search.py` |
| Genie | Genie space, through managed MCP | Counts and lists across insurers ("Which Class 4 insurers lack a 2024 FCR?") | `resources/genie_space.yml` |

They don't overlap: search finds passages, details lists reports, extract reads a page, Genie aggregates.
Following the course's tool design practices:

- **Clear descriptions** tell the model when to use each tool and where its arguments come from
  (`extract_fcr_content` takes the `file_url` and `page` a `search_fcr` result gives).
- **Validated inputs**: a blank query, an unknown licence class, an implausible year, more than 10
  results, a name too short to match one insurer ("Re") or a URL with a `#page=` part are refused with a
  `ToolInputError` saying what to change.
- **Structured results**: every tool returns JSON; excerpts are capped at 800 characters and pages at
  12,000, so one result can't crowd out the rest of the turn.
- **Errors the model can act on**: the agent returns a rejected call's message to the model as
  `{"error": ...}`. Outages and bugs aren't caught: they fail the turn rather than hide.

`get_fcr_details` matches insurers as curation does: letters and digits only, legal suffixes dropped,
so "Wilton Re" and "Wilton Re Ltd." both find Wilton Reinsurance Bermuda Limited. The agent checks the
name before calling the function, and the function's SQL checks it again, since anyone with EXECUTE can
call it.

## Orchestration

One turn of a session. Green is memory, red the fallback, and each tool has its own colour; the model
calls only the tools a question needs (for the Wilton Re question: details, search, then two pages).

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Agent as FCRAgent<br/>(agent.py)
    participant Memory as Session memory<br/>(Lakebase)
    participant Model as Chat model<br/>(course_ops.gateway.chat)
    participant Details as get_fcr_details<br/>(UC function, MCP)
    participant Search as search_fcr<br/>(Lakebase pgvector)
    participant Extract as extract_fcr_content<br/>(custom function)
    participant Genie as Genie space<br/>(MCP)

    User->>Agent: question + session_id
    rect rgba(46, 160, 67, 0.15)
        Agent->>Memory: load the last 20 messages of the session
        Memory-->>Agent: history, oldest first
    end
    Agent->>Agent: system prompt + tool guidance + history + question

    loop up to 8 rounds of tool calls
        Agent->>Model: messages + tool specs
        alt the model calls tools
            Model-->>Agent: the tools it chose, with arguments
            alt which reports exist
                rect rgba(27, 169, 255, 0.15)
                    Agent->>Details: (re)insurer
                    Details-->>Agent: FCRs by year, licence class, PDF link
                end
            else find passages
                rect rgba(130, 80, 223, 0.15)
                    Agent->>Search: query + (re)insurer, year, class filters
                    Search-->>Agent: passages with file_url, page, citation_url
                end
            else read a page
                rect rgba(219, 97, 162, 0.15)
                    Agent->>Extract: file_url + page
                    Extract-->>Agent: full text of the page, in reading order
                end
            else count or list
                rect rgba(240, 136, 62, 0.15)
                    Agent->>Genie: question in plain English
                    Genie-->>Agent: SQL result over the register and entity list
                end
            end
            Note over Agent,Model: a rejected call goes back to the model as an error, so it can correct it
        else the model has enough
            Model-->>Agent: answer with citations, which ends the loop
        end
    end

    rect rgba(207, 34, 46, 0.12)
        opt the 8 rounds ran out
            Agent->>Model: answer now, with tools disabled
            Model-->>Agent: answer from what the tools returned
        end
    end

    rect rgba(46, 160, 67, 0.15)
        Agent->>Memory: save the question and answer, not the tool calls
    end
    Agent-->>User: answer
```

The diagram's source is also in [`diagrams/agent-sequence.mmd`](diagrams/agent-sequence.mmd), to edit in
[mermaid.live](https://mermaid.live) or render elsewhere.

The prompt, its tool guidance included, is in [`prompts/fcr_curator.txt`](../prompts/fcr_curator.txt). The
limits below (20 messages, 8 rounds) and the tools' result sizes are in `project_config.yml`'s `agent`
section, shared by every environment.

| Code controls (`agent.py`) | The model decides |
|---|---|
| Loading the session's last 20 messages | Whether a question needs a tool |
| Which tools exist, and checking their arguments | Which tool, with what arguments |
| At most 8 rounds of tool calls, then one answer without tools | When it has enough to answer |
| Returning a rejected call's error to the model | How to recover from it |
| Saving the question and answer | The answer and its citations |

The model also does what `query_rewriting.py` did in lecture 2: it puts the insurer, year and class
into `search_fcr`'s filters rather than its query.

## Session memory

`memory.py` keeps each session in `<schema>.agent_session_messages_<env>` in Lakebase, next to the
synced knowledge base, with the environment in the name because every environment shares the database.
It differs from the course's version in three ways:

| | Course | Here | Why |
|---|---|---|---|
| Order | `created_at` | `id` | Messages saved together share one `created_at` (the transaction's start), so their order wasn't guaranteed |
| Connection | A pool, and the first branch listed | `lakebase.connect`, per call | A fresh OAuth token every time, and the project's `production` branch, as the sync uses |
| Errors | Logged, then an empty history | Raised | A turn without its history would answer the wrong question |

Only questions and answers are saved, not tool calls: tool results are large, and the next turn can
look facts up again.

## The `fcr_agent` job

Four independent tasks, run in parallel (`resources/02_fcr_agent.job.yml`):

| Task | Sets up and checks |
|---|---|
| `uc_function` | Registers `get_fcr_details`, then calls it through SQL and through its MCP server |
| `genie_space` | Asks the Genie space a question and lists its MCP tools |
| `custom_function_tools` | Runs `search_fcr` and `extract_fcr_content` against Lakebase, and one bad call |
| `session_memory` | Creates the session table; saves and loads a session, checking order |

psycopg's binary build aborts Python on serverless compute: loading its bundled libpq crashed both
Lakebase tasks with SIGABRT on environment versions 5 and 6, before any connection was made. So those two
notebooks switch psycopg to its pure-Python build, which uses the system's libpq, before importing it.
With that, all four tasks passed (run `97158545668206`).

`DatabricksMCPClient`'s synchronous methods call `asyncio.run`, which fails inside a notebook's running
event loop. `mcp.outside_event_loop` runs them on a worker thread there, so the same tools work from a
laptop, a notebook or a job without `nest_asyncio`.

The agent itself runs from a laptop (`notebooks/03_agent/fcr_agent.py`). Each target deploys its own Genie
space, so its id isn't in `project_config.yml`: the job passes the target's id as the `genie_space_id`
parameter, and the notebooks fall back to the dev space (`mcp.DEV_GENIE_SPACE_ID`) when run interactively,
as the course's 3.2b does.

## Findings

- **Tools chosen well, unprompted**: asked how Wilton Re's eligible capital compared with its ECR in
  2024, the model searched with the insurer and year as filters, then read pages 15 and 16 in full and
  answered 1,757.3 against 717.1. Asked "And in 2023?", it carried the insurer and the measure over from
  the saved history, searched 2023 and read page 14 (1,547.0 against 545.2).
- **The model needs to know how FCRs report solvency**: asked how Wilton Re's *solvency* compared with
  its ECR, the model searched seven times for a stated "solvency ratio", which the FCR doesn't print,
  and ran out of rounds. Two changes fixed it: tool guidance, added to the system prompt, says FCRs
  give eligible capital and the ECR rather than the ratio, and to read a page before searching again;
  and when the rounds run out, one last request forbids tools (`tool_choice="none"`), so the turn ends
  with what was found. The same question then took 4 tool calls and the follow-up 2.
- **Citations aren't consistent yet**: before the tool guidance, answers cited pages in a tool-style form
  (`【extract_fcr_content†page=15】`) without the URL; the latest run included the URL, but one run
  isn't enough to call it fixed.
- **Genie, chosen unprompted, but asked in SQL**: asked how many listed insurers have no FCR yet, by
  licence class, and then how many Class 4 insurers have a 2024 FCR, the agent chose Genie both times
  and answered correctly (70, 36, 29 and 14; then 6, matching direct SQL). But for the second it sent
  Genie SQL against invented tables, then `SHOW TABLES` and schema queries: 7 calls. One line of
  tool guidance, to ask Genie in plain English, brought it to 1.
- **Found isn't filed**: the agent described insurers with no FCR in the register as not having *filed*
  one; the register only knows the pipeline hasn't *found* one.
- **Verified since**: answers label Wilton Re's figures "US$ million", which its FCR confirms ("in $
  millions", page 15). Not every FCR names its unit, though; see [10 Evaluation](10-evaluation.md).

The demo was run again after the review changes (2026-11-16): the same 2.45 and 2.84 times, with two
problems to address later.

- **An unsupported figure**: the 2024 answer also said eligible capital was "roughly 3.5 times the minimum
  regulatory requirement". That contradicts its own 2.45, and no tool returned a minimum margin of
  solvency, so the model made it up. A guidance line limiting ratios to those worked out from figures a
  tool returned may help; lecture 4's evaluation should measure it.
- **Citations without URLs, and a page not read**: the follow-up cited in tool-style form
  (`【search_fcr†2023‑ECR】`) with no URL, and gave page 14 for the 2023 ECR without reading that page.
  It also took 5 tool calls against 2 before, fetching details and 2024 page 15 again, since only
  questions and answers are kept between turns.

## Review follow-ups

From the lecture 3 review of PR #12:

- The system prompt and its tool guidance moved from code to `prompts/fcr_curator.txt`, named by
  `system_prompt_file` in `project_config.yml`, as the course does.
- The agent's and tools' limits moved to `project_config.yml`'s `agent` section, checked by
  `config.AgentSettings` when the config loads.
- The Genie space id left `project_config.yml`: it's a job parameter, with the dev space as the
  interactive fallback. `fcr_agent.py` takes `env` the same way, through `config.get_widget`, and logs
  with loguru.
