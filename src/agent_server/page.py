"""The App's chat page: a conversation with the agent in the browser, each answer formatted and cited.

The browser is already signed in to the App through Databricks, so the page calls /responses on the same
origin with no token. A conversation is one session: the agent loads its history from Lakebase memory, so a
follow-up can build on earlier answers. "New conversation" starts a new session. The conversation is kept in
the tab's sessionStorage, so reloading the page (needed when the App restarts and its sign-in lapses) keeps it.

Each answer is shown as formatted Markdown (tables, headings, lists), with any maths typeset. Citations are
links to the FCR page, and "Pages read" lists the pages the agent read, from its extract_fcr_content calls.
Model output is sanitised (DOMPurify) before it's put in the page. The libraries are loaded from cdnjs at
pinned versions.

When Databricks answers instead of the App (an HTML page, a 401 when the sign-in has lapsed, a 503 while the
App starts), the page says what to do rather than failing to read the reply.
"""

ASK_PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Financial Condition Reporting Agent</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.11/katex.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/marked/12.0.2/marked.min.js"></script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/dompurify/3.1.6/purify.min.js"></script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.11/katex.min.js"></script>
<style>
  :root {
    --bg: #f6f7f9; --surface: #ffffff; --text: #1d2330; --muted: #5d6576; --line: #dfe3ea;
    --accent: #1f5fae; --accent-soft: #e8f0fb; --head: #eef1f5; --zebra: #fafbfc; --user: #1f5fae;
    --user-text: #ffffff; --danger: #c0392b;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #12151b; --surface: #1a1e26; --text: #e6e9ef; --muted: #9aa3b2; --line: #2c323d;
      --accent: #7fb0ec; --accent-soft: #1e2a3b; --head: #222833; --zebra: #1d222b; --user: #2b5d9b;
      --user-text: #ffffff; --danger: #ef7b6e;
    }
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body {
    margin: 0; background: var(--bg); color: var(--text); display: flex; flex-direction: column;
    font: 15px/1.6 system-ui, -apple-system, "Segoe UI", sans-serif;
  }
  header { background: var(--surface); border-bottom: 1px solid var(--line); }
  .bar { max-width: 52rem; margin: 0 auto; padding: .75rem 1rem; display: flex; gap: 1rem; align-items: center; }
  .bar h1 { font-size: 1.05rem; margin: 0; flex: 1; }
  .bar .session { font-size: 12px; color: var(--muted); }
  .bar .session code { background: var(--head); padding: .1rem .35rem; border-radius: 4px; }
  .ghost {
    font: inherit; font-size: 13px; padding: .35rem .8rem; border-radius: 8px; cursor: pointer;
    background: transparent; color: var(--accent); border: 1px solid var(--line);
  }
  #thread { flex: 1; overflow-y: auto; }
  .messages { max-width: 52rem; margin: 0 auto; padding: 1.25rem 1rem 1rem; }
  .welcome { text-align: center; padding: 2.5rem 1rem 1rem; color: var(--muted); }
  .welcome h2 { color: var(--text); font-size: 1.35rem; margin: 0 0 .5rem; }
  .welcome p { max-width: 36rem; margin: 0 auto 1.25rem; }
  .suggestions { display: flex; flex-wrap: wrap; gap: .5rem; justify-content: center; }
  .suggestion {
    font: inherit; font-size: 14px; text-align: left; padding: .55rem .8rem; border-radius: 10px; cursor: pointer;
    background: var(--surface); color: var(--text); border: 1px solid var(--line); max-width: 20rem;
  }
  .suggestion:hover { border-color: var(--accent); }
  .message { display: flex; margin: 0 0 1rem; }
  .message.user { justify-content: flex-end; }
  .bubble { max-width: 85%; padding: .6rem .9rem; border-radius: 14px; }
  .user .bubble { background: var(--user); color: var(--user-text); border-bottom-right-radius: 4px; white-space: pre-wrap; }
  .agent .bubble {
    background: var(--surface); border: 1px solid var(--line); border-bottom-left-radius: 4px; max-width: 100%;
    width: 100%;
  }
  .answer > :first-child { margin-top: 0; }
  .answer > :last-child { margin-bottom: 0; }
  .answer h1, .answer h2, .answer h3 { font-size: 1.02rem; margin: 1rem 0 .4rem; }
  .answer p { margin: .5rem 0; }
  .answer a { color: var(--accent); text-decoration: underline; text-underline-offset: 2px; }
  .answer table { border-collapse: collapse; width: 100%; margin: .75rem 0; font-size: 14px; display: block; overflow-x: auto; }
  .answer th, .answer td { border: 1px solid var(--line); padding: .45rem .6rem; text-align: left; vertical-align: top; }
  .answer th { background: var(--head); font-weight: 600; }
  .answer tr:nth-child(even) td { background: var(--zebra); }
  .answer code { background: var(--head); padding: .05rem .3rem; border-radius: 4px; }
  .answer .katex-display { overflow-x: auto; padding: .25rem 0; }
  .sources { margin-top: .8rem; padding-top: .6rem; border-top: 1px solid var(--line); font-size: 13.5px; }
  .sources h4 { margin: 0 0 .25rem; font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }
  .sources ul { margin: 0; padding-left: 1.1rem; }
  .sources a { color: var(--accent); }
  .meta { margin-top: .6rem; display: flex; flex-wrap: wrap; gap: .4rem; font-size: 12px; color: var(--muted); }
  .chip { background: var(--accent-soft); color: var(--accent); padding: .05rem .5rem; border-radius: 999px; }
  .error { color: var(--danger); }
  .error a { color: var(--danger); font-weight: 600; }
  .typing { display: inline-flex; gap: .3rem; align-items: center; color: var(--muted); font-size: 14px; }
  .typing span { width: 6px; height: 6px; border-radius: 50%; background: var(--muted); animation: blink 1.2s infinite; }
  .typing span:nth-child(2) { animation-delay: .2s; } .typing span:nth-child(3) { animation-delay: .4s; }
  @keyframes blink { 0%, 80%, 100% { opacity: .25; } 40% { opacity: 1; } }
  footer { background: var(--surface); border-top: 1px solid var(--line); }
  .composer { max-width: 52rem; margin: 0 auto; padding: .75rem 1rem; display: flex; gap: .6rem; align-items: flex-end; }
  textarea {
    flex: 1; min-height: 2.75rem; max-height: 10rem; padding: .6rem .8rem; font: inherit; color: var(--text);
    background: var(--bg); border: 1px solid var(--line); border-radius: 10px; resize: none;
  }
  textarea:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
  #send {
    font: inherit; font-weight: 600; padding: .6rem 1.2rem; border-radius: 10px; border: 0;
    background: var(--accent); color: #fff; cursor: pointer;
  }
  #send:disabled { opacity: .55; cursor: wait; }
  .hint { max-width: 52rem; margin: -.4rem auto 0; padding: 0 1rem .6rem; font-size: 12px; color: var(--muted); }
</style>
</head>
<body>
<header>
  <div class="bar">
    <h1>Financial Condition Reporting Agent</h1>
    <span class="session">Session <code id="session"></code></span>
    <button class="ghost" id="new">New conversation</button>
  </div>
</header>
<main id="thread"><div class="messages" id="messages"></div></main>
<footer>
  <form class="composer" id="ask">
    <textarea id="question" rows="1" placeholder="Ask about an insurer's FCR…" required></textarea>
    <button id="send">Send</button>
  </form>
  <div class="hint">Enter to send · Shift+Enter for a new line · follow-ups build on earlier answers in this conversation</div>
</footer>
<script>
  const STORE = "fcr-agent-conversation";
  const SUGGESTIONS = [
    "How did Wilton Re's solvency compare with its enhanced capital requirement in 2024?",
    "How many listed insurers have no FCR yet, by licence class?",
    "Which Class 4 insurers have an FCR for 2024?",
  ];

  DOMPurify.addHook("afterSanitizeAttributes", (node) => {
    if (node.tagName === "A") { node.setAttribute("target", "_blank"); node.setAttribute("rel", "noopener"); }
  });

  // Tool markers the model sometimes copies: a citation_url one becomes a link, any other is dropped.
  function linkCitations(text) {
    return text
      .replace(/【\s*citation_url\s*:\s*(https?:\/\/[^\s】]+)\s*】/g, (_, url) => {
        const page = (url.match(/#page=(\d+)/) || [])[1];
        return ` [${page ? "p. " + page : "source"}](${url})`;
      })
      .replace(/【[^】]*】/g, "");
  }

  // Maths is set aside before Markdown, which would eat its backslashes, then typeset with KaTeX.
  function renderAnswer(text) {
    const maths = [];
    const keep = (tex, display) => `@@MATH${maths.push({ tex, display }) - 1}@@`;
    const source = linkCitations(text)
      .replace(/\\\[([\s\S]+?)\\\]/g, (_, tex) => keep(tex, true))
      .replace(/\$\$([\s\S]+?)\$\$/g, (_, tex) => keep(tex, true))
      .replace(/\\\(([\s\S]+?)\\\)/g, (_, tex) => keep(tex, false));
    const html = DOMPurify.sanitize(marked.parse(source, { gfm: true }));
    return html.replace(/@@MATH(\d+)@@/g, (_, i) =>
      katex.renderToString(maths[i].tex, { displayMode: maths[i].display, throwOnError: false }));
  }

  // The pages the agent read: its extract_fcr_content results, in the order it read them.
  function pagesRead(output) {
    const names = {};
    output.filter((item) => item.type === "function_call").forEach((item) => { names[item.call_id] = item.name; });
    const pages = new Map();
    output.filter((item) => item.type === "function_call_output" && names[item.call_id] === "extract_fcr_content")
      .forEach((item) => {
        try {
          const page = JSON.parse(item.output);
          if (page.citation_url) pages.set(page.citation_url, `${page.insurer} ${page.reporting_year} FCR, p. ${page.page}`);
        } catch (_) { /* a tool error, not a page */ }
      });
    return [...pages];
  }

  function toolsUsed(output) {
    const counts = {};
    output.filter((item) => item.type === "function_call").forEach((item) => {
      const name = item.name.startsWith("query_space") || item.name.startsWith("poll_response") ? "genie" : item.name;
      counts[name] = (counts[name] || 0) + 1;
    });
    return Object.entries(counts).map(([name, n]) => (n > 1 ? `${name} ×${n}` : name));
  }

  // What to tell the user when Databricks, not the App, answered.
  function unavailableMessage(status) {
    if (status === 401 || status === 403) {
      return "Your sign-in to the App has lapsed, usually because the App restarted. Reload the page and ask again: this conversation is kept.";
    }
    return `The App didn't answer (HTTP ${status}): it may have been stopped, still be starting, or the ` +
      "question took too long. Check it's running under Compute → Apps, then ask again.";
  }

  // The conversation: a session id and its messages, kept in this tab across reloads.
  function loadConversation() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(STORE));
      if (saved && saved.session && Array.isArray(saved.messages)) return saved;
    } catch (_) { /* storage blocked or empty: start fresh */ }
    return { session: "ui-" + crypto.randomUUID(), messages: [] };
  }
  function saveConversation() {
    try { sessionStorage.setItem(STORE, JSON.stringify(conversation)); } catch (_) { /* storage blocked */ }
  }

  let conversation = loadConversation();
  const thread = document.getElementById("thread");
  const list = document.getElementById("messages");
  const form = document.getElementById("ask");
  const textarea = document.getElementById("question");
  const send = document.getElementById("send");

  function scrollToEnd() { thread.scrollTop = thread.scrollHeight; }

  function welcome() {
    const box = document.createElement("div");
    box.className = "welcome";
    box.innerHTML = "<h2>Ask about Bermuda insurers' FCRs</h2><p></p><div class=\"suggestions\"></div>";
    box.querySelector("p").textContent = "Ask questions about the Financial Condition Reports of Bermuda insurers and " +
      "reinsurers. Each answer is traced in MLflow; the session id above finds this conversation's traces.";
    SUGGESTIONS.forEach((question) => {
      const chip = document.createElement("button");
      chip.className = "suggestion"; chip.type = "button"; chip.textContent = question;
      chip.addEventListener("click", () => ask(question));
      box.querySelector(".suggestions").append(chip);
    });
    return box;
  }

  function userMessage(text) {
    const row = document.createElement("div");
    row.className = "message user";
    row.innerHTML = '<div class="bubble"></div>';
    row.querySelector(".bubble").textContent = text;
    return row;
  }

  function agentMessage(message) {
    const row = document.createElement("div");
    row.className = "message agent";
    row.innerHTML = '<div class="bubble"><div class="answer"></div></div>';
    const bubble = row.querySelector(".bubble");
    const answer = row.querySelector(".answer");
    if (message.pending) {
      answer.innerHTML = '<span class="typing">Reading the FCRs <span></span><span></span><span></span></span>';
      return row;
    }
    if (message.error) {
      answer.innerHTML = '<div class="error"></div>';
      answer.firstChild.textContent = message.error;
      if (message.reload) {
        const link = document.createElement("a");
        link.href = "#"; link.textContent = " Reload now";
        link.addEventListener("click", (event) => { event.preventDefault(); location.reload(); });
        answer.firstChild.append(link);
      }
      return row;
    }
    answer.innerHTML = renderAnswer(message.text);
    if (message.pages && message.pages.length) {
      const sources = document.createElement("div");
      sources.className = "sources";
      sources.innerHTML = "<h4>Pages read</h4><ul></ul>";
      message.pages.forEach(([url, label]) => {
        const link = document.createElement("a");
        link.href = url; link.target = "_blank"; link.rel = "noopener"; link.textContent = label;
        const item = document.createElement("li"); item.append(link);
        sources.querySelector("ul").append(item);
      });
      bubble.append(sources);
    }
    const meta = document.createElement("div");
    meta.className = "meta";
    [`${message.seconds} s`, ...(message.tools || [])].forEach((label, i) => {
      const chip = document.createElement("span");
      if (i > 0) chip.className = "chip";
      chip.textContent = label;
      meta.append(chip);
    });
    bubble.append(meta);
    return row;
  }

  function render() {
    document.getElementById("session").textContent = conversation.session;
    list.replaceChildren();
    if (!conversation.messages.length) list.append(welcome());
    conversation.messages.forEach((message) => {
      list.append(message.role === "user" ? userMessage(message.text) : agentMessage(message));
    });
    scrollToEnd();
  }

  async function ask(question) {
    if (!question || send.disabled) return;
    conversation.messages.push({ role: "user", text: question });
    const reply = { role: "agent", pending: true };
    conversation.messages.push(reply);
    textarea.value = ""; textarea.style.height = "";
    send.disabled = true;
    render();
    const started = Date.now();
    try {
      const response = await fetch("responses", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          input: [{ role: "user", content: question }],
          custom_inputs: { session_id: conversation.session, request_id: "req-" + crypto.randomUUID() },
        }),
      });
      const isJson = (response.headers.get("Content-Type") || "").includes("application/json");
      if (!response.ok || !isJson) {
        reply.error = isJson && response.status >= 500
          ? `The agent failed (HTTP ${response.status}). Its trace in MLflow shows which step.`
          : unavailableMessage(response.status);
        reply.reload = response.status === 401 || response.status === 403;
      } else {
        const output = (await response.json()).output || [];
        reply.text = output.filter((item) => item.type === "message")
          .flatMap((item) => item.content || []).filter((part) => part.type === "output_text")
          .map((part) => part.text).join("\n");
        reply.pages = pagesRead(output);
        reply.tools = toolsUsed(output);
      }
    } catch (error) {
      reply.error = "The request didn't reach the App: " + error;
    } finally {
      delete reply.pending;
      reply.seconds = ((Date.now() - started) / 1000).toFixed(0);
      send.disabled = false;
      saveConversation();
      render();
      textarea.focus();
    }
  }

  form.addEventListener("submit", (event) => { event.preventDefault(); ask(textarea.value.trim()); });
  textarea.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); form.requestSubmit(); }
  });
  textarea.addEventListener("input", () => {
    textarea.style.height = "";
    textarea.style.height = Math.min(textarea.scrollHeight, 160) + "px";
  });
  document.getElementById("new").addEventListener("click", () => {
    conversation = { session: "ui-" + crypto.randomUUID(), messages: [] };
    saveConversation();
    render();
    textarea.focus();
  });

  render();
  textarea.focus();
</script>
</body>
</html>
"""
