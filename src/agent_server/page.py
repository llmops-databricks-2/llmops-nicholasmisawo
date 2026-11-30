"""The App's chat page: conversations with the agent in the browser, each answer formatted, sourced and rated.

The browser is already signed in to the App through Databricks, so the page calls the App on the same origin
with no token.

- **Sessions.** Each conversation is one session: the agent loads its history from Lakebase memory, so a
  follow-up builds on earlier answers. The side panel lists this browser's sessions (kept in localStorage), in
  an order the reader controls; each row's ⋯ menu renames, moves up, moves down or deletes it. The panel
  folds away with the ☰ button.
- **Answers** are formatted Markdown (tables, headings, lists) with maths typeset, sanitised by DOMPurify.
- **Sources** under an answer link each figure to the FCR page it came from, so it can be checked: the pages
  the agent read (extract_fcr_content), and any page a search returned whose passage states a figure that's
  in the answer (search_fcr). The model doesn't always link its own citations; these are always shown.
- **Charts**: when an answer comes from Genie's data, its result table is drawn as a bar chart under the
  answer (counts by class, say); a list of names is charted by its category column. Genie results that
  carry an FCR's file_url become Sources too, and page markers the model writes (【2024-p 17】) become links.
- **Checked figures**: amounts in an answer that no tool returned are flagged under it. A table in the answer
  is charted only when every figure in it came from a tool, so a chart never lends weight to a guess.
- **Ask again** resends a question whose answer failed, or ran out of tool calls.
- **Copy** puts the answer's Markdown on the clipboard. **Thumbs up or down** is sent to /feedback and
  recorded in MLflow on the answer's trace, whose id /responses returns when asked (x-mlflow-return-trace-id).

When Databricks answers instead of the App (an HTML page, a 401 when the sign-in has lapsed, a 503 while the
App starts), the page says what to do rather than failing to read the reply. Libraries come from cdnjs at
pinned versions.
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
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<style>
  :root {
    --bg: #f6f7f9; --surface: #ffffff; --panel: #eef1f5; --text: #1d2330; --muted: #5d6576; --line: #dfe3ea;
    --accent: #1f5fae; --accent-soft: #e8f0fb; --head: #eef1f5; --zebra: #fafbfc; --user: #1f5fae;
    --user-text: #ffffff; --danger: #c0392b; --good: #2e7d4f;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #12151b; --surface: #1a1e26; --panel: #161a21; --text: #e6e9ef; --muted: #9aa3b2; --line: #2c323d;
      --accent: #7fb0ec; --accent-soft: #1e2a3b; --head: #222833; --zebra: #1d222b; --user: #2b5d9b;
      --user-text: #ffffff; --danger: #ef7b6e; --good: #6fcf97;
    }
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body { margin: 0; background: var(--bg); color: var(--text); font: 15px/1.6 system-ui, -apple-system, "Segoe UI", sans-serif; }
  .app { display: flex; height: 100%; }

  /* Side panel of sessions */
  aside {
    width: 17rem; flex: none; background: var(--panel); border-right: 1px solid var(--line);
    display: flex; flex-direction: column; transition: margin-left .2s;
  }
  .app.collapsed aside { margin-left: -17rem; }
  .side-top { padding: .75rem; display: flex; gap: .5rem; }
  .side-top button { flex: 1; }
  .side-label { padding: .25rem .9rem; font-size: 11px; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); }
  #sessions { list-style: none; margin: 0; padding: 0 .5rem .75rem; overflow-y: auto; flex: 1; }
  .session-row {
    position: relative; display: flex; align-items: center; gap: .25rem; border-radius: 8px;
    padding: .4rem .4rem .4rem .6rem; cursor: pointer; font-size: 14px;
  }
  .session-row:hover { background: var(--accent-soft); }
  .session-row.current { background: var(--accent-soft); color: var(--accent); font-weight: 600; }
  .session-row .title { flex: 1; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  .session-row .rename { flex: 1; font: inherit; font-weight: 400; padding: .1rem .3rem; border: 1px solid var(--accent);
    border-radius: 5px; background: var(--surface); color: var(--text); min-width: 0; }
  .more { border: 0; background: none; color: var(--muted); cursor: pointer; font-size: 16px; line-height: 1;
    padding: .1rem .35rem; border-radius: 5px; opacity: 0; }
  .session-row:hover .more, .session-row.current .more, .more[aria-expanded="true"] { opacity: 1; }
  .more:hover { background: var(--line); color: var(--text); }
  .menu {
    position: absolute; right: .3rem; top: 2rem; z-index: 10; min-width: 9rem; padding: .3rem; list-style: none;
    margin: 0; background: var(--surface); border: 1px solid var(--line); border-radius: 8px; box-shadow: 0 6px 20px #0002;
  }
  .menu button { display: block; width: 100%; text-align: left; font: inherit; font-size: 13.5px; font-weight: 400;
    color: var(--text); background: none; border: 0; padding: .35rem .55rem; border-radius: 5px; cursor: pointer; }
  .menu button:hover:not(:disabled) { background: var(--accent-soft); }
  .menu button:disabled { color: var(--muted); opacity: .5; cursor: default; }
  .menu .danger { color: var(--danger); }

  /* Chat column */
  .chat { flex: 1; display: flex; flex-direction: column; min-width: 0; }
  header { background: var(--surface); border-bottom: 1px solid var(--line); }
  .bar { max-width: 52rem; margin: 0 auto; padding: .7rem 1rem; display: flex; gap: .75rem; align-items: center; }
  .bar h1 { font-size: 1.05rem; margin: 0; flex: 1; }
  .bar .session { font-size: 12px; color: var(--muted); }
  .bar .session code { background: var(--head); padding: .1rem .35rem; border-radius: 4px; }
  .icon-button, .ghost {
    font: inherit; font-size: 13px; padding: .35rem .7rem; border-radius: 8px; cursor: pointer;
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
  .agent .bubble { background: var(--surface); border: 1px solid var(--line); border-bottom-left-radius: 4px; width: 100%; max-width: 100%; }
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
  .sources a { color: var(--accent); text-decoration: underline; text-underline-offset: 2px; }
  .sources .states { color: var(--muted); }
  .footer-row { margin-top: .6rem; display: flex; flex-wrap: wrap; align-items: center; gap: .4rem; font-size: 12px; color: var(--muted); }
  .chip { background: var(--accent-soft); color: var(--accent); padding: .05rem .5rem; border-radius: 999px; }
  .actions { margin-left: auto; display: flex; gap: .25rem; }
  .action {
    border: 1px solid var(--line); background: var(--surface); color: var(--muted); border-radius: 7px;
    padding: .15rem .5rem; cursor: pointer; font: inherit; font-size: 13px;
  }
  .action:hover { color: var(--accent); border-color: var(--accent); }
  .action.chosen { color: var(--good); border-color: var(--good); }
  .action:disabled { cursor: default; }
  .chart { margin-top: .8rem; padding-top: .6rem; border-top: 1px solid var(--line); }
  .chart h4 { margin: 0 0 .4rem; font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }
  .chart .canvas { position: relative; height: 15rem; }
  .unchecked { margin-top: .6rem; padding: .45rem .6rem; border-radius: 6px; font-size: 13px;
    color: var(--danger); border: 1px solid var(--danger); }
  .retry { margin-top: .5rem; }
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
  #send { font: inherit; font-weight: 600; padding: .6rem 1.2rem; border-radius: 10px; border: 0; background: var(--accent); color: #fff; cursor: pointer; }
  #send:disabled { opacity: .55; cursor: wait; }
  .hint { max-width: 52rem; margin: -.4rem auto 0; padding: 0 1rem .6rem; font-size: 12px; color: var(--muted); }
  @media (max-width: 760px) {
    aside { position: fixed; z-index: 5; height: 100%; box-shadow: 0 0 24px #0004; }
    .bar .session { display: none; }
  }
</style>
</head>
<body>
<div class="app" id="app">
  <aside>
    <div class="side-top"><button class="ghost" id="new">＋ New session</button></div>
    <div class="side-label">Sessions</div>
    <ul id="sessions"></ul>
  </aside>
  <div class="chat">
    <header>
      <div class="bar">
        <button class="icon-button" id="toggle" title="Show or hide sessions">☰</button>
        <h1>Financial Condition Reporting Agent</h1>
        <span class="session">Session <code id="session"></code></span>
      </div>
    </header>
    <main id="thread"><div class="messages" id="messages"></div></main>
    <footer>
      <form class="composer" id="ask">
        <textarea id="question" rows="1" placeholder="Ask about an insurer's FCR…" required></textarea>
        <button id="send">Send</button>
      </form>
      <div class="hint">Enter to send · Shift+Enter for a new line · follow-ups build on earlier answers in this session</div>
    </footer>
  </div>
</div>
<script>
  const STORE = "fcr-agent-conversations";
  const SUGGESTIONS = [
    "How did Wilton Re's solvency compare with its enhanced capital requirement in 2024?",
    "How many listed insurers have no FCR yet, by licence class?",
    "Which Class 4 insurers have an FCR for 2024?",
    "Which entities reported both 2024 and 2025 FCRs?",
  ];
  const NUMERIC_TYPES = ["LONG", "INT", "INTEGER", "SHORT", "BYTE", "BIGINT", "DOUBLE", "FLOAT", "DECIMAL"];
  const MAX_CHART_BARS = 30;
  // A figure as FCRs print it (1,757.3 or 717.1 or 142%): what a source passage must state to back the answer
  const FIGURE = /\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\d{2,}%/g;
  // An amount as FCRs print it (1,757.3): worked-out ratios and percentages are left out of the check.
  const AMOUNT = /\d{1,3}(?:,\d{3})+(?:\.\d+)?/g;
  // Any number an amount could be worked out from, 717.1 included.
  const NUMBER = /\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\d{3,}/g;
  // The agent's answer when its tool calls ran out (agent.NO_ANSWER), worth asking again.
  const NO_ANSWER = "I couldn't answer within the tool calls allowed";

  DOMPurify.addHook("afterSanitizeAttributes", (node) => {
    if (node.tagName === "A") { node.setAttribute("target", "_blank"); node.setAttribute("rel", "noopener"); }
  });

  // Tool markers the model sometimes copies: a citation_url one, or one naming a year and page that a tool
  // returned (【2024-p 17】), becomes a link; any other is dropped.
  function linkCitations(text, passages = []) {
    return text
      .replace(/【\s*citation_url\s*:\s*(https?:\/\/[^\s】]+)\s*】/g, (_, url) => {
        const page = (url.match(/#page=(\d+)/) || [])[1];
        return ` [${page ? "p. " + page : "source"}](${url})`;
      })
      .replace(/【[^】]*?((?:19|20)\d\d)[^】\d]*?p(?:age|\.)?\s*(\d+)[^】]*】/g, (marker, year, page) => {
        const passage = passages.find((p) => String(p.reporting_year) === year && String(p.page) === page);
        return passage ? ` [${year}, p. ${page}](${passage.citation_url})` : "";
      })
      .replace(/【[^】]*】/g, "");
  }

  // Maths is set aside before Markdown, which would eat its backslashes, then typeset with KaTeX.
  function renderAnswer(text, passages = []) {
    const maths = [];
    const keep = (tex, display) => `@@MATH${maths.push({ tex, display }) - 1}@@`;
    const source = linkCitations(text, passages)
      .replace(/\\\[([\s\S]+?)\\\]/g, (_, tex) => keep(tex, true))
      .replace(/\$\$([\s\S]+?)\$\$/g, (_, tex) => keep(tex, true))
      .replace(/\\\(([\s\S]+?)\\\)/g, (_, tex) => keep(tex, false));
    const html = DOMPurify.sanitize(marked.parse(source, { gfm: true }));
    return html.replace(/@@MATH(\d+)@@/g, (_, i) =>
      katex.renderToString(maths[i].tex, { displayMode: maths[i].display, throwOnError: false }));
  }

  function toolOutputs(output, toolName) {
    const names = {};
    output.filter((item) => item.type === "function_call").forEach((item) => { names[item.call_id] = item.name; });
    return output.filter((item) => item.type === "function_call_output" && names[item.call_id] === toolName)
      .map((item) => { try { return JSON.parse(item.output); } catch (_) { return null; } })
      .filter((parsed) => parsed && !parsed.error);
  }

  function pageLabel(passage) {
    return `${passage.insurer} ${passage.reporting_year} FCR, p. ${passage.page}`;
  }

  // The pages the agent read: its extract_fcr_content results, in the order it read them.
  function pagesRead(output) {
    const pages = new Map();
    toolOutputs(output, "extract_fcr_content").forEach((page) => {
      if (page.citation_url) pages.set(page.citation_url, pageLabel(page));
    });
    return [...pages];
  }

  // Every passage and page the agent's search and extract tools returned, for linking page markers.
  function passagesOf(output) {
    return [...toolOutputs(output, "search_fcr").flat(), ...toolOutputs(output, "extract_fcr_content")]
      .filter((passage) => passage && passage.citation_url);
  }

  // The answer mentions page N of a year's FCR ("p. 17", "page 17", alongside "2024").
  function mentionsPage(answer, passage) {
    const page = new RegExp(`\\b(?:p\\.?|page)\\s*${passage.page}\\b`, "i");
    return page.test(answer) && answer.includes(String(passage.reporting_year));
  }

  // Sources for checking the answer: pages read; search passages stating one of the answer's figures or
  // mentioned by page; and FCRs listed by Genie with their file_url.
  function sourcesFor(output, answer) {
    const sources = new Map(pagesRead(output).map(([url, label]) => [url, { label, figures: [] }]));
    const figures = [...new Set((answer.replace(/[   ]/g, "").match(FIGURE) || []))];
    toolOutputs(output, "search_fcr").flat().forEach((passage) => {
      if (!passage || !passage.citation_url) return;
      const stated = figures.filter((figure) => (passage.excerpt || "").includes(figure));
      if (!stated.length && !mentionsPage(answer, passage)) return;
      const source = sources.get(passage.citation_url) || { label: pageLabel(passage), figures: [] };
      source.figures = [...new Set([...source.figures, ...stated])];
      sources.set(passage.citation_url, source);
    });
    genieTables(output).forEach((table) => {
      const column = (name) => table.columns.findIndex((c) => c.name.toLowerCase() === name);
      const url = column("file_url");
      if (url < 0) return;
      const name = [column("registered_name"), column("name"), column("institution")].find((i) => i >= 0);
      const year = column("reporting_year");
      table.rows.forEach((row) => {
        if (!row[url]) return;
        const label = [name >= 0 ? row[name] : "FCR", year >= 0 ? row[year] : ""].join(" ").trim() + " FCR";
        if (!sources.has(row[url])) sources.set(row[url], { label, figures: [] });
      });
    });
    return [...sources].map(([url, source]) => [url, source.label, source.figures]);
  }

  // Genie's results: each query's columns (name, type) and rows, from its MCP tool outputs.
  function genieTables(output) {
    const names = {};
    output.filter((item) => item.type === "function_call").forEach((item) => { names[item.call_id] = item.name; });
    const tables = [];
    output.filter((item) => item.type === "function_call_output" && /^(query_space|poll_response)/.test(names[item.call_id] || ""))
      .forEach((item) => {
        let parsed;
        try { parsed = JSON.parse(item.output); } catch (_) { return; }
        ((parsed.content || {}).queryAttachments || []).forEach((attachment) => {
          const response = attachment.statement_response || {};
          const columns = (((response.manifest || {}).schema || {}).columns || [])
            .map((column) => ({ name: column.name, type: (column.type_name || "").toUpperCase() }));
          const rows = ((response.result || {}).data_array || []).map((row) =>
            (row.values || row).map((value) => (value && typeof value === "object")
              ? (value.string_value ?? value.double_value ?? value.long_value ?? null) : value));
          if (columns.length && rows.length) tables.push({ columns, rows, title: attachment.description || "" });
        });
      });
    return tables;
  }

  // A bar chart for a Genie table: one label column and the numeric ones, or, for a list of names, the count
  // per value of its category column. Null when the table has no shape worth charting.
  function chartFor(table) {
    // A year is a label rather than a measure, and a link is neither.
    const kept = table.columns.map((c, i) => ({ ...c, i })).filter((c) => !/url|link/i.test(c.name));
    const measure = (c) => NUMERIC_TYPES.includes(c.type) && !/year/i.test(c.name);
    const numeric = kept.filter(measure).map((c) => c.i);
    const text = kept.filter((c) => !measure(c)).map((c) => c.i);
    if (numeric.length && text.length && table.rows.length >= 2 && table.rows.length <= MAX_CHART_BARS) {
      const label = text[0];
      return {
        title: `${table.columns[numeric[0]].name.replace(/_/g, " ")} by ${table.columns[label].name.replace(/_/g, " ")}`,
        labels: table.rows.map((row) => row[label]),
        series: numeric.map((i) => ({ name: table.columns[i].name.replace(/_/g, " "), values: table.rows.map((row) => Number(row[i])) })),
      };
    }
    if (!numeric.length && text.length >= 2 && table.rows.length >= 3) {
      // Group by the column with the fewest distinct values (the class, not the name).
      const distinct = (i) => new Set(table.rows.map((row) => row[i])).size;
      const [category] = text.filter((i) => distinct(i) >= 2 && distinct(i) <= 10 && distinct(i) < table.rows.length)
        .sort((a, b) => distinct(a) - distinct(b));
      if (category === undefined) return null;
      const counts = new Map();
      table.rows.forEach((row) => counts.set(row[category], (counts.get(row[category]) || 0) + 1));
      const sorted = [...counts].sort((a, b) => b[1] - a[1]);
      const what = table.columns[category].name.replace(/_/g, " ");
      return { title: `count by ${what}`, labels: sorted.map(([label]) => label), series: [{ name: "count", values: sorted.map(([, n]) => n) }] };
    }
    return null;
  }

  // Everything the tools returned this turn, as one text to look figures up in.
  function toolText(output) {
    return output.filter((item) => item.type === "function_call_output")
      .map((item) => String(item.output || "")).join("\n").replace(/[   ]/g, "");
  }

  // Whether a tool returned this figure, as printed (1,757.3) or as a plain number (1757.3, from Genie).
  function returnedBy(figure, returned) {
    return returned.includes(figure) || returned.replace(/,/g, "").includes(figure.replace(/,/g, ""));
  }

  // Amounts the answer states that no tool returned: likely made up, so they're shown as unchecked. An amount
  // that is the sum or difference of two returned ones (eligible capital minus the ECR) was worked out, not made up.
  function uncheckedFigures(answer, returned) {
    const text = answer.replace(/[   ]/g, "");
    const amounts = [...new Set(text.match(AMOUNT) || [])];
    const value = (amount) => Number(amount.replace(/,/g, ""));
    const checked = [...new Set(text.match(NUMBER) || [])].filter((number) => returnedBy(number, returned)).map(value);
    const workedOut = (amount) => checked.some((first, i) => checked.some((second, j) => i !== j
      && [first - second, first + second].some((result) => Math.abs(result - value(amount)) < 0.051)));
    return amounts.filter((amount) => !returnedBy(amount, returned) && !workedOut(amount));
  }

  // The Markdown tables in an answer, as header and rows of cell text.
  function answerTables(text) {
    const tables = [];
    let lines = [];
    const flush = () => {
      if (lines.length >= 3 && /^\|?\s*:?-{3,}/.test(lines[1])) {
        const cells = (line) => line.replace(/^\s*\|/, "").replace(/\|\s*$/, "").split("|").map((cell) => cell.trim());
        tables.push({ header: cells(lines[0]), rows: lines.slice(2).map(cells) });
      }
      lines = [];
    };
    text.split("\n").forEach((line) => (line.trim().startsWith("|") ? lines.push(line.trim()) : flush()));
    flush();
    return tables;
  }

  // A chart for a table in the answer: the first column labels the bars, and each column whose cells
  // all start with an amount is a series. Only drawn when every one of those amounts came from a tool.
  function tableChart(table, returned) {
    const amount = (cell) => {
      const match = String(cell || "").replace(/\*/g, "").match(/^[$£€]?\s*(\d[\d,]*(?:\.\d+)?)/);
      return match ? match[1] : null;
    };
    const rows = table.rows.filter((row) => row.length === table.header.length && amount(row[1]) !== null);
    if (rows.length < 2 || rows.length > MAX_CHART_BARS) return null;
    const columns = table.header.map((_, i) => i).slice(1)
      .filter((i) => !/year|page|source|%|change|direction/i.test(table.header[i]) && rows.every((row) => amount(row[i]) !== null));
    if (!columns.length) return null;
    const figures = columns.flatMap((i) => rows.map((row) => amount(row[i])));
    if (!figures.every((figure) => returnedBy(figure, returned))) return null;
    return {
      title: columns.map((i) => table.header[i]).join(" and "),
      labels: rows.map((row) => row[0].replace(/\*|\[|\]\([^)]*\)/g, "")),
      series: columns.map((i) => ({ name: table.header[i], values: rows.map((row) => Number(amount(row[i]).replace(/,/g, ""))) })),
    };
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
      return "Your sign-in to the App has lapsed, usually because the App restarted. Reload the page and ask again: this session is kept.";
    }
    return `The App didn't answer (HTTP ${status}): it may have been stopped, still be starting, or the ` +
      "question took too long. Check it's running under Compute → Apps, then ask again.";
  }

  // Every session in this browser, its place in the panel, and which is open, kept across reloads.
  function newConversation() {
    return { session: "ui-" + crypto.randomUUID(), title: "New session", renamed: false, updated: Date.now(), messages: [] };
  }
  function loadState() {
    try {
      const saved = JSON.parse(localStorage.getItem(STORE));
      if (saved && saved.conversations && saved.conversations[saved.current]) {
        // Older saves have no order: newest first, as the panel showed them
        const known = (saved.order || []).filter((session) => saved.conversations[session]);
        const unordered = Object.values(saved.conversations).filter((c) => !known.includes(c.session))
          .sort((a, b) => b.updated - a.updated).map((c) => c.session);
        saved.order = [...unordered, ...known];
        return saved;
      }
    } catch (_) { /* storage blocked or empty: start fresh */ }
    const first = newConversation();
    return { current: first.session, order: [first.session], conversations: { [first.session]: first } };
  }
  function addSession(conversation) {
    state.conversations[conversation.session] = conversation;
    state.order = [conversation.session, ...state.order.filter((session) => session !== conversation.session)];
    state.current = conversation.session;
  }
  function moveSession(session, step) {
    const from = state.order.indexOf(session);
    const to = from + step;
    if (from < 0 || to < 0 || to >= state.order.length) return;
    [state.order[from], state.order[to]] = [state.order[to], state.order[from]];
  }
  function deleteSession(session) {
    delete state.conversations[session];
    state.order = state.order.filter((kept) => kept !== session);
    if (state.current === session || !state.order.length) {
      if (state.order.length) state.current = state.order[0];
      else addSession(newConversation());
    }
  }
  function saveState() {
    try { localStorage.setItem(STORE, JSON.stringify(state)); } catch (_) { /* storage blocked */ }
  }

  let state = loadState();
  const current = () => state.conversations[state.current];
  const app = document.getElementById("app");
  const thread = document.getElementById("thread");
  const list = document.getElementById("messages");
  const form = document.getElementById("ask");
  const textarea = document.getElementById("question");
  const send = document.getElementById("send");

  let openMenu = null;  // The session whose ⋯ menu is open
  let renaming = null;  // The session whose title is being edited

  function closeMenu() { if (openMenu) { openMenu = null; renderSidebar(); } }

  function renameField(conversation) {
    const field = document.createElement("input");
    field.className = "rename"; field.value = conversation.title; field.maxLength = 80;
    field.setAttribute("aria-label", "Session name");
    const finish = (save) => {
      if (renaming !== conversation.session) return;
      const title = field.value.trim();
      if (save && title) { conversation.title = title; conversation.renamed = true; saveState(); }
      renaming = null; renderSidebar();
    };
    field.addEventListener("keydown", (event) => {
      if (event.key === "Enter") finish(true);
      if (event.key === "Escape") finish(false);
    });
    field.addEventListener("blur", () => finish(true));
    field.addEventListener("click", (event) => event.stopPropagation());
    setTimeout(() => { field.focus(); field.select(); });
    return field;
  }

  function sessionMenu(conversation, position) {
    const menu = document.createElement("div");
    menu.className = "menu"; menu.setAttribute("role", "menu");
    const items = [
      ["Rename", false, () => { renaming = conversation.session; }],
      ["Move up", position === 0, () => moveSession(conversation.session, -1)],
      ["Move down", position === state.order.length - 1, () => moveSession(conversation.session, 1)],
      ["Delete", false, () => {
        if (confirm(`Delete "${conversation.title}"? Its answers stay in MLflow, but this browser forgets it.`)) {
          deleteSession(conversation.session);
        }
      }],
    ];
    items.forEach(([label, disabled, action]) => {
      const button = document.createElement("button");
      button.type = "button"; button.textContent = label; button.disabled = disabled;
      button.setAttribute("role", "menuitem");
      if (label === "Delete") button.className = "danger";
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        openMenu = null;
        action();
        saveState(); render();
      });
      menu.append(button);
    });
    return menu;
  }

  function renderSidebar() {
    const rows = document.getElementById("sessions");
    rows.replaceChildren();
    state.order.forEach((session, position) => {
      const conversation = state.conversations[session];
      const row = document.createElement("li");
      row.className = "session-row" + (session === state.current ? " current" : "");
      row.title = conversation.title;
      if (renaming === session) {
        row.append(renameField(conversation));
      } else {
        const title = document.createElement("span");
        title.className = "title"; title.textContent = conversation.title;
        row.append(title);
      }
      const more = document.createElement("button");
      more.className = "more"; more.type = "button"; more.textContent = "⋯"; more.title = "Session options";
      more.setAttribute("aria-haspopup", "menu");
      more.setAttribute("aria-expanded", String(openMenu === session));
      more.addEventListener("click", (event) => {
        event.stopPropagation();
        openMenu = openMenu === session ? null : session;
        renderSidebar();
      });
      row.append(more);
      if (openMenu === session) row.append(sessionMenu(conversation, position));
      row.addEventListener("click", () => {
        if (renaming === session) return;
        state.current = session; openMenu = null; saveState(); render();
      });
      rows.append(row);
    });
  }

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

  function actionButton(label, title, onClick) {
    const button = document.createElement("button");
    button.className = "action"; button.type = "button"; button.textContent = label; button.title = title;
    button.addEventListener("click", onClick);
    return button;
  }

  // Asks a failed question again, in place of the failed answer.
  function retryButton(message) {
    const button = actionButton("↻ Ask again", "Send this question again", () => retry(message));
    button.classList.add("retry");
    button.disabled = !message.question || send.disabled;
    return button;
  }

  function retry(message) {
    const conversation = current();
    const at = conversation.messages.indexOf(message);
    if (at < 1 || send.disabled) return;
    conversation.messages.splice(at - 1, 2);
    ask(message.question);
  }

  async function copyAnswer(message, button) {
    try {
      await navigator.clipboard.writeText(message.text);
      button.textContent = "✓ Copied";
    } catch (_) {
      button.textContent = "Copy failed";
    }
    setTimeout(() => { button.textContent = "⧉ Copy"; }, 1500);
  }

  async function sendFeedback(message, value) {
    if (!message.traceId || message.feedback) return;
    message.feedback = value;
    saveState(); render();
    try {
      const response = await fetch("feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ trace_id: message.traceId, value }),
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
    } catch (error) {
      message.feedback = null;
      message.feedbackError = "Feedback wasn't recorded: " + error.message;
      saveState(); render();
    }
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
      } else {
        bubble.append(retryButton(message));
      }
      return row;
    }
    answer.innerHTML = renderAnswer(message.text, message.passages || []);
    (message.charts || []).forEach((chart) => bubble.append(chartBlock(chart)));
    if (message.unchecked && message.unchecked.length) {
      const warning = document.createElement("div");
      warning.className = "unchecked";
      const shown = message.unchecked.slice(0, 8).join(", ") + (message.unchecked.length > 8 ? ", …" : "");
      warning.textContent = `⚠ ${message.unchecked.length} figure${message.unchecked.length > 1 ? "s" : ""} in this answer`
        + ` didn't come from any FCR the agent read (${shown}). Treat them as unchecked.`;
      bubble.append(warning);
    }
    if ((message.text || "").startsWith(NO_ANSWER)) bubble.append(retryButton(message));

    if (message.sources && message.sources.length) {
      const sources = document.createElement("div");
      sources.className = "sources";
      sources.innerHTML = "<h4>Sources</h4><ul></ul>";
      message.sources.forEach(([url, label, figures]) => {
        const link = document.createElement("a");
        link.href = url; link.target = "_blank"; link.rel = "noopener"; link.textContent = label;
        const item = document.createElement("li");
        item.append(link);
        if (figures && figures.length) {
          const states = document.createElement("span");
          states.className = "states"; states.textContent = ` · states ${figures.join(", ")}`;
          item.append(states);
        }
        sources.querySelector("ul").append(item);
      });
      bubble.append(sources);
    }

    const footer = document.createElement("div");
    footer.className = "footer-row";
    [`${message.seconds} s`, ...(message.tools || [])].forEach((label, i) => {
      const chip = document.createElement("span");
      if (i > 0) chip.className = "chip";
      chip.textContent = label;
      footer.append(chip);
    });
    const actions = document.createElement("div");
    actions.className = "actions";
    const copy = actionButton("⧉ Copy", "Copy the answer", () => copyAnswer(message, copy));
    actions.append(copy);
    if (message.traceId) {
      [["up", "👍", "This answer helped"], ["down", "👎", "This answer didn't help"]].forEach(([value, label, title]) => {
        const button = actionButton(label, title, () => sendFeedback(message, value));
        if (message.feedback === value) button.classList.add("chosen");
        button.disabled = Boolean(message.feedback);
        actions.append(button);
      });
    }
    footer.append(actions);
    bubble.append(footer);
    if (message.feedback || message.feedbackError) {
      const note = document.createElement("div");
      note.className = message.feedbackError ? "footer-row error" : "footer-row";
      note.textContent = message.feedbackError || "Thanks: your feedback is recorded on this answer's trace in MLflow.";
      bubble.append(note);
    }
    return row;
  }

  // A bar chart drawn with Chart.js, in the page's own colours; horizontal when the labels are long.
  function chartBlock(chart) {
    const block = document.createElement("div");
    block.className = "chart";
    block.innerHTML = '<h4></h4><div class="canvas"><canvas></canvas></div>';
    block.querySelector("h4").textContent = chart.title;
    if (typeof Chart === "undefined") return block;
    const style = getComputedStyle(document.documentElement);
    const color = (name) => style.getPropertyValue(name).trim();
    const horizontal = chart.labels.some((label) => String(label).length > 18);
    const palette = [color("--accent"), color("--good"), color("--muted")];
    requestAnimationFrame(() => new Chart(block.querySelector("canvas"), {
      type: "bar",
      data: {
        labels: chart.labels,
        datasets: chart.series.map((series, i) => ({
          label: series.name, data: series.values, backgroundColor: palette[i % palette.length], borderRadius: 4,
        })),
      },
      options: {
        indexAxis: horizontal ? "y" : "x", maintainAspectRatio: false,
        plugins: { legend: { display: chart.series.length > 1, labels: { color: color("--text") } } },
        scales: {
          x: { ticks: { color: color("--muted") }, grid: { color: color("--line") } },
          y: { ticks: { color: color("--muted") }, grid: { color: color("--line") } },
        },
      },
    }));
    return block;
  }

  function render() {
    renderSidebar();
    const conversation = current();
    document.getElementById("session").textContent = conversation.session;
    list.replaceChildren();
    if (!conversation.messages.length) list.append(welcome());
    conversation.messages.forEach((message) => {
      list.append(message.role === "user" ? userMessage(message.text) : agentMessage(message));
    });
    thread.scrollTop = thread.scrollHeight;
  }

  async function ask(question) {
    if (!question || send.disabled) return;
    const conversation = current();
    if (!conversation.messages.length && !conversation.renamed) {
      conversation.title = question.length > 60 ? question.slice(0, 57) + "…" : question;
    }
    conversation.messages.push({ role: "user", text: question });
    const reply = { role: "agent", pending: true, question };
    conversation.messages.push(reply);
    conversation.updated = Date.now();
    textarea.value = ""; textarea.style.height = "";
    send.disabled = true;
    saveState(); render();
    const started = Date.now();
    try {
      const response = await fetch("responses", {
        method: "POST",
        headers: { "Content-Type": "application/json", "x-mlflow-return-trace-id": "true" },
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
        const body = await response.json();
        const output = body.output || [];
        reply.text = output.filter((item) => item.type === "message")
          .flatMap((item) => item.content || []).filter((part) => part.type === "output_text")
          .map((part) => part.text).join("\n");
        reply.sources = sourcesFor(output, reply.text);
        reply.passages = passagesOf(output).map(({ reporting_year, page, citation_url }) => ({ reporting_year, page, citation_url }));
        const returned = toolText(output);
        reply.unchecked = uncheckedFigures(reply.text, returned);
        reply.charts = [
          ...genieTables(output).map(chartFor),
          ...answerTables(reply.text).map((table) => tableChart(table, returned)),
        ].filter(Boolean);
        reply.tools = toolsUsed(output);
        reply.traceId = (body.metadata || {}).trace_id || null;
      }
    } catch (error) {
      reply.error = "The request didn't reach the App: " + error;
    } finally {
      delete reply.pending;
      reply.seconds = ((Date.now() - started) / 1000).toFixed(0);
      send.disabled = false;
      saveState(); render();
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
    const empty = Object.values(state.conversations).find((conversation) => !conversation.messages.length);
    addSession(empty || newConversation());
    saveState(); render();
    textarea.focus();
  });
  document.addEventListener("click", closeMenu);
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeMenu(); });
  document.getElementById("toggle").addEventListener("click", () => app.classList.toggle("collapsed"));
  if (window.matchMedia("(max-width: 760px)").matches) app.classList.add("collapsed");

  render();
  textarea.focus();
</script>
</body>
</html>
"""
