"""Home page for the local evaluation studio."""
from html import escape

from . import shell
from .run_ui import EXAMPLES

TOOLS = (
    ("/design", "Write test cases", "Describe your app and pick the situations worth testing."),
    ("/providers", "Compare models", "Ask several models the same questions and see where they disagree."),
    ("/calibrate", "Check your grader", "If an AI marks your answers, find out how often it misses a mistake."),
    ("/", "Check a release", "Compare a new version with the one you trust, and pass or block it."),
)


def page(preview):
    expected, observed = map(escape, EXAMPLES["answers"])
    links = "".join(f'<li><a href="{url}"><b>{index}</b><span><strong>{title}</strong>{about}</span>'
                    f'{shell.icon("arrow")}</a></li>' for index, (url, title, about) in enumerate(TOOLS, 1))
    return shell.page("/dashboard", "Home", f"""<div class="hero"><div>
<h1>Catch what your AI app gets wrong before you release it</h1>
<p>Studio reads recorded conversations, finds the turn where your assistant went wrong,
and tells you whether the new version is safe to release.</p>
<p class="go"><a class="button" href="/try">Start the 2-minute demo {shell.icon("arrow")}</a></p>
<p class="hint">Sample data. No account or API key.</p></div>
<div>{preview}<p class="hint">A real check on sample data. <a href="/">See the full result</a></p></div></div>
<section class="demo"><div><h2>Would you ship this answer?</h2>
<p>A wrong answer can sound fine. Evals compares it with what you know is right.</p></div>
<div class="chat"><p><small>Customer</small>How long do I have to return my order?</p>
<p class="said"><small>Assistant</small>{observed}</p>
<details><summary>Check it against the policy</summary>
<p>The policy says <strong>{expected}</strong>, so this answer is wrong. The demo shows how a check catches it.</p>
</details></div></section>
<section><h2 id="tools" tabindex="-1">From first test to release</h2><ol class="tools">{links}</ol></section>""")
