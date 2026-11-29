"""A one-page form for asking the App a question from the browser.

The browser is already signed in to the App through Databricks, so the page calls /responses on the same
origin with no token. Questions asked from one page load share a session, so a follow-up works as in a
conversation; reloading starts a new session.
"""

ASK_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FCR Curator</title>
<style>
  :root { color-scheme: light dark; --line: #8884; }
  body { font: 15px/1.5 system-ui, sans-serif; max-width: 46rem; margin: 2rem auto; padding: 0 1rem; }
  textarea { width: 100%; min-height: 4.5rem; font: inherit; padding: .5rem; box-sizing: border-box; }
  button { font: inherit; padding: .4rem 1rem; margin-top: .5rem; }
  .turn { border-top: 1px solid var(--line); padding: .75rem 0; white-space: pre-wrap; }
  .question { font-weight: 600; }
  .meta { opacity: .7; font-size: 13px; }
</style>
</head>
<body>
<h1>FCR Curator</h1>
<p>Ask about the Financial Condition Reports of Bermuda insurers and reinsurers.
Each answer is traced in MLflow; the session id below finds this conversation's traces.</p>
<p class="meta">Session <code id="session"></code></p>
<form id="ask">
  <textarea id="question" required>How did Wilton Re's solvency compare with its enhanced capital requirement in 2024?</textarea>
  <button>Ask</button>
</form>
<div id="turns"></div>
<script>
  const session = "ui-" + crypto.randomUUID();
  document.getElementById("session").textContent = session;
  const form = document.getElementById("ask");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = document.getElementById("question").value.trim();
    const turn = document.createElement("div");
    turn.className = "turn";
    turn.innerHTML = '<div class="question"></div><div class="answer">Thinking…</div>';
    turn.querySelector(".question").textContent = question;
    document.getElementById("turns").prepend(turn);
    form.querySelector("button").disabled = true;
    const started = Date.now();
    try {
      const response = await fetch("responses", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          input: [{role: "user", content: question}],
          custom_inputs: {session_id: session, request_id: "req-" + crypto.randomUUID()},
        }),
      });
      const body = await response.json();
      const text = (body.output || [])
        .filter((item) => item.type === "message")
        .flatMap((item) => item.content || [])
        .filter((part) => part.type === "output_text")
        .map((part) => part.text).join("\\n");
      const seconds = ((Date.now() - started) / 1000).toFixed(0);
      turn.querySelector(".answer").textContent =
        (response.ok ? text : "HTTP " + response.status + ": " + JSON.stringify(body)) + "\\n";
      const meta = document.createElement("div");
      meta.className = "meta";
      meta.textContent = "HTTP " + response.status + " in " + seconds + " s";
      turn.append(meta);
    } catch (error) {
      turn.querySelector(".answer").textContent = "Request failed: " + error;
    } finally {
      form.querySelector("button").disabled = false;
    }
  });
</script>
</body>
</html>
"""
