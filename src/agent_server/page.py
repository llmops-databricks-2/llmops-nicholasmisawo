"""The App's page: ask the agent a question from the browser and read a formatted, cited answer.

The browser is already signed in to the App through Databricks, so the page calls /responses on the same
origin with no token. Questions asked from one page load share a session, so a follow-up works as in a
conversation; reloading starts a new session.

If the App returns an HTML page instead of JSON (it was stopped, or the request timed out), the page says
so rather than failing to parse it. Each answer is shown as formatted Markdown (tables, headings, lists), with any maths typeset. Citations are
links to the FCR page, and a Sources list names the pages the agent read, taken from its extract_fcr_content
calls in the response. Model output is sanitised (DOMPurify) before it's put in the page. The libraries are
loaded from cdnjs at pinned versions.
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
    --accent: #1f5fae; --accent-soft: #e8f0fb; --head: #eef1f5; --zebra: #fafbfc;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #12151b; --surface: #1a1e26; --text: #e6e9ef; --muted: #9aa3b2; --line: #2c323d;
      --accent: #7fb0ec; --accent-soft: #1e2a3b; --head: #222833; --zebra: #1d222b;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text); font: 15px/1.6 system-ui, -apple-system, "Segoe UI", sans-serif; }
  main { max-width: 52rem; margin: 0 auto; padding: 2rem 1rem 4rem; }
  h1 { font-size: 1.6rem; margin: 0 0 .25rem; }
  .intro { color: var(--muted); margin: 0 0 .75rem; }
  .session { font-size: 12px; color: var(--muted); }
  .session code { background: var(--head); padding: .1rem .35rem; border-radius: 4px; }
  form { margin: 1.25rem 0 1.5rem; }
  textarea {
    width: 100%; min-height: 4.5rem; padding: .7rem .8rem; font: inherit; color: var(--text);
    background: var(--surface); border: 1px solid var(--line); border-radius: 8px; resize: vertical;
  }
  textarea:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
  .actions { display: flex; gap: .75rem; align-items: center; margin-top: .6rem; }
  button {
    font: inherit; font-weight: 600; padding: .45rem 1.2rem; border-radius: 8px; border: 0;
    background: var(--accent); color: #fff; cursor: pointer;
  }
  button:disabled { opacity: .55; cursor: wait; }
  .hint { font-size: 13px; color: var(--muted); }
  .turn { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 1rem 1.2rem; margin-bottom: 1rem; }
  .question { font-weight: 600; margin-bottom: .5rem; }
  .answer h1, .answer h2, .answer h3 { font-size: 1.05rem; margin: 1rem 0 .4rem; }
  .answer p { margin: .5rem 0; }
  .answer a { color: var(--accent); }
  .answer table { border-collapse: collapse; width: 100%; margin: .75rem 0; font-size: 14px; display: block; overflow-x: auto; }
  .answer th, .answer td { border: 1px solid var(--line); padding: .45rem .6rem; text-align: left; vertical-align: top; }
  .answer th { background: var(--head); font-weight: 600; }
  .answer tr:nth-child(even) td { background: var(--zebra); }
  .answer td:nth-child(2) { font-variant-numeric: tabular-nums; white-space: nowrap; }
  .answer code { background: var(--head); padding: .05rem .3rem; border-radius: 4px; }
  .answer .katex-display { overflow-x: auto; padding: .25rem 0; }
  .sources { margin-top: .9rem; padding-top: .7rem; border-top: 1px solid var(--line); font-size: 14px; }
  .sources h4 { margin: 0 0 .3rem; font-size: 13px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }
  .sources ul { margin: 0; padding-left: 1.1rem; }
  .sources a { color: var(--accent); }
  .meta { margin-top: .7rem; display: flex; flex-wrap: wrap; gap: .4rem; font-size: 12px; color: var(--muted); }
  .chip { background: var(--accent-soft); color: var(--accent); padding: .1rem .5rem; border-radius: 999px; }
  .thinking { color: var(--muted); font-style: italic; }
  .error { color: #c0392b; white-space: pre-wrap; }
</style>
</head>
<body>
<main>
  <h1>Financial Condition Reporting Agent</h1>
  <p class="intro">Ask questions about the Financial Condition Reports of Bermuda insurers and reinsurers.
  Each answer is traced in MLflow; the session id below finds this conversation's traces.</p>
  <p class="session">Session <code id="session"></code></p>
  <form id="ask">
    <textarea id="question" required>How did Wilton Re's solvency compare with its enhanced capital requirement in 2024?</textarea>
    <div class="actions">
      <button id="send">Ask</button>
      <span class="hint">Ctrl+Enter to send · a follow-up can refer to earlier answers</span>
    </div>
  </form>
  <div id="turns"></div>
</main>
<script>
  const session = "ui-" + crypto.randomUUID();
  document.getElementById("session").textContent = session;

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
    let source = linkCitations(text)
      .replace(/\\\[([\s\S]+?)\\\]/g, (_, tex) => keep(tex, true))
      .replace(/\$\$([\s\S]+?)\$\$/g, (_, tex) => keep(tex, true))
      .replace(/\\\(([\s\S]+?)\\\)/g, (_, tex) => keep(tex, false));
    let html = DOMPurify.sanitize(marked.parse(source, { gfm: true }));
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

  // Databricks answers with an HTML page, not JSON, when the App is stopped, restarting or timed out.
  function unavailableMessage(status) {
    return `The App didn't answer (HTTP ${status}): it may have been stopped, still be starting, or the ` +
      "question took too long. Check it's running under Compute → Apps, then ask again.";
  }

  const form = document.getElementById("ask");
  const textarea = document.getElementById("question");
  const send = document.getElementById("send");
  textarea.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) form.requestSubmit();
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = textarea.value.trim();
    if (!question) return;
    const turn = document.createElement("section");
    turn.className = "turn";
    turn.innerHTML = '<div class="question"></div><div class="answer"><span class="thinking">Reading the FCRs…</span></div>';
    turn.querySelector(".question").textContent = question;
    document.getElementById("turns").prepend(turn);
    send.disabled = true;
    const started = Date.now();
    try {
      const response = await fetch("responses", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          input: [{ role: "user", content: question }],
          custom_inputs: { session_id: session, request_id: "req-" + crypto.randomUUID() },
        }),
      });
      const answer = turn.querySelector(".answer");
      const isJson = (response.headers.get("Content-Type") || "").includes("application/json");
      if (!response.ok || !isJson) {
        answer.innerHTML = '<div class="error"></div>';
        answer.firstChild.textContent = isJson
          ? `HTTP ${response.status}: ${JSON.stringify(await response.json())}`
          : unavailableMessage(response.status);
        return;
      }
      const body = await response.json();
      const output = body.output || [];
      const text = output.filter((item) => item.type === "message")
        .flatMap((item) => item.content || []).filter((part) => part.type === "output_text")
        .map((part) => part.text).join("\n");
      answer.innerHTML = renderAnswer(text);

      const pages = pagesRead(output);
      if (pages.length) {
        const sources = document.createElement("div");
        sources.className = "sources";
        sources.innerHTML = "<h4>Pages read</h4><ul></ul>";
        pages.forEach(([url, label]) => {
          const link = document.createElement("a");
          link.href = url; link.target = "_blank"; link.rel = "noopener"; link.textContent = label;
          const item = document.createElement("li"); item.append(link);
          sources.querySelector("ul").append(item);
        });
        turn.append(sources);
      }
      const meta = document.createElement("div");
      meta.className = "meta";
      const seconds = ((Date.now() - started) / 1000).toFixed(0);
      [`${seconds} s`, ...toolsUsed(output)].forEach((label, i) => {
        const chip = document.createElement("span");
        if (i > 0) chip.className = "chip";
        chip.textContent = label;
        meta.append(chip);
      });
      turn.append(meta);
    } catch (error) {
      turn.querySelector(".answer").innerHTML = '<div class="error"></div>';
      turn.querySelector(".error").textContent = "Request failed: " + error;
    } finally {
      send.disabled = false;
    }
  });
</script>
</body>
</html>
"""
