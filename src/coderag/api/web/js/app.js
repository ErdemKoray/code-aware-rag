// The page: which question is on it, where its answer comes from, and what to say when it fails.
import { $, h, number, plural } from "./dom.js";
import { render, settled } from "./answer.js";
import { drawField } from "./field.js";
import { fillPack, RouteMap } from "./map.js";
import { Notes } from "./notes.js";
import { address, chooseRepo, endpoint, RECORDED, repo, repoName } from "./repo.js";
import { ask, ServiceProblem } from "./stream.js";

const FASTAPI = "https://github.com/fastapi/fastapi/blob";
const form = $("#ask");
const field = $("#question");
const send = $("#send");
const text = $("#text");
const message = $("#message");
const made = $("#made");

let chosen = null; // resolves when the repository is settled
let examples = [];
let revision = null; // the commit the recorded answers, and the index, were made from
let running = null; // AbortController of the question being answered
let size = { pieces: 0, source_pieces: 0 }; // of the repository, as the last answer told it
let page = null; // what is shown: {recorded, trace, sources, done, body, citations}

const map = new RouteMap($("#map"), (n) => {
  notes.open(n, true);
  $(`.ref[data-n="${n}"]`)?.focus({ preventScroll: true });
});
const notes = new Notes($("#notes"), text, (n) => map.mark(n));

// --- the question ---------------------------------------------------------------------------

/** A long question in smaller type, so that it stays a title and leaves room for its answer; the
 * same for a long name, which would be broken in the middle on a phone. */
function fit() {
  const { length } = field.value;
  const longest = Math.max(...field.value.split(/\s+/).map((word) => word.length));
  const sizes = ["large", "medium", "small"].slice(length > 170 ? 2 : length > 90 ? 1 : 0);
  for (const name of sizes) {
    form.dataset.size = name;
    if (longest * parseFloat(getComputedStyle(field).fontSize) * 0.53 <= field.clientWidth) break;
  }
  if (!CSS.supports("field-sizing", "content")) {
    field.style.height = "auto";
    field.style.height = `${field.scrollHeight}px`;
  }
}

function setQuestion(value) {
  field.value = value;
  fit();
}

function busy(on) {
  form.classList.toggle("busy", on);
  send.textContent = on ? "Stop" : "Ask";
}

// --- the answer -----------------------------------------------------------------------------

/** Says, above an answer, that the index it came from lacks part of the repository. */
function warn(incomplete) {
  const warning = $("#incomplete");
  warning.hidden = !incomplete;
  warning.textContent = incomplete
    ? "The index is incomplete: an index run did not finish, so this answer may miss part of the code."
    : "";
}

function clear() {
  notes.clear();
  text.replaceChildren();
  say(null);
  made.hidden = true;
  warn(false);
  page = { trace: null, sources: null, done: null, body: "", citations: [], recorded: false };
}

const blockIndex = ({ path, start, end }) =>
  page.trace?.blocks.findIndex((b) => b.path === path && b.start_line <= start && end <= b.end_line) ?? -1;

function show(final) {
  const { nodes, citations } = render(final ? page.body.trimEnd() : settled(page.body), (n, claim) => notes.ref(n, claim));
  page.citations = citations;
  notes.update(citations);
  text.replaceChildren(...nodes);
  notes.settle();
  if (final) explain();
}

const githubLink = ({ path, start, end }) =>
  revision && repo() === RECORDED
    ? // GitHub has line numbers for a Markdown file only in its plain view.
      `${FASTAPI}/${revision}/${path}${path.endsWith(".md") ? "?plain=1" : ""}#L${start}${end > start ? `-L${end}` : ""}`
    : null;

/** Everything that is known only when the answer is whole. */
function explain() {
  const cites = page.citations.map((citation) => ({ n: citation.n, block: blockIndex(citation) }));
  notes.explain((citation) => page.trace?.blocks[blockIndex(citation)], page.sources?.citations, githubLink);
  if (!page.trace) return;
  const cited = new Set(cites.map(({ block }) => block).filter((block) => block >= 0));
  made.hidden = false;
  story(cites, cited);
  map.show(page.trace, cites);
  fillPack($("#pack"), page.trace);
  drawField($("#field"), page.trace, cited);
}

function story(cites, cited) {
  const { trace, done } = page;
  const graph = trace.blocks.filter((block) => block.origin === "graph");
  const docs = trace.blocks.filter((block) => block.origin === "docs");
  const only = cites.filter(({ block }) => trace.blocks[block]?.origin === "graph").map(({ n }) => n);
  const listed = only.length > 1 ? `${only.slice(0, -1).join(", ")} and ${only.at(-1)}` : only[0];
  $("#made-search").textContent = [
    trace.pieces ? `The question was matched against ${number(trace.pieces)} pieces of code, by meaning and by exact words.` : "The question was matched against the code by meaning and by exact words.",
    `The first ${trace.seeds} results went in first.`,
    graph.length ? `The call graph added ${plural(graph.length, "block")} that those results are tied to.` : "",
    docs.length ? `${plural(docs.length, "block")} came from the documentation.` : "",
    only.length ? `The code behind ${only.length > 1 ? "footnotes" : "footnote"} ${listed} is there only because of the graph: it was not among the search results.` : "",
    `In all the model read ${plural(trace.blocks.length, "block")}, ${number(trace.tokens)} of at most ${number(trace.budget)} tokens, and cites ${cited.size} of them.`,
  ].filter(Boolean).join(" ");
  const failed = page.sources?.invalid_citations ?? 0;
  const total = cites.length;
  const check = !total
    ? "The answer has no footnotes, so nothing in it can be checked against the code."
    : failed
      ? `${total - failed} of ${plural(total, "footnote")} passed the check: their lines are in what the model read. ${failed === 1 ? "One failed and is" : `${failed} failed and are`} marked in red.`
      : `${total === 1 ? "The footnote" : `All ${total} footnotes`} passed the check: the lines are in what the model read.`;
  const model = done && modelName(done.model);
  const price = done?.cost_usd === null || !done ? "" : ` for $${done.cost_usd.toFixed(4)}`;
  $("#made-check").textContent = [
    check,
    total ? "The check is about place, not meaning. Whether the lines support the sentence is for you to judge." : "",
    done ? `${model} wrote the answer in ${done.seconds.toFixed(1)} seconds${price}.` : "",
    page.recorded ? "It was recorded beforehand and is shown as it was written." : done?.from_cache ? "It had been asked before, so this time it cost nothing." : "",
  ].filter(Boolean).join(" ");
}

/** claude-haiku-5-5 -> Claude Haiku 5.5 */
const modelName = (id) => id.replace(/-(\d+)-(\d+)$/, " $1.$2").split(/[- ]/).map((word) => word[0].toUpperCase() + word.slice(1)).join(" ");

/** The footnote to begin with: code only the graph found, if there is any. */
function firstNote() {
  const found = page.citations.find((citation) => page.trace?.blocks[blockIndex(citation)]?.origin === "graph");
  return found?.n ?? page.citations[0]?.n ?? null;
}

/** The field stands next to the question where there is room, and with the map where there is not. */
const roomy = matchMedia("(min-width: 1080px)");
function placeField() {
  if (roomy.matches) $(".opening").append($("#field"));
  else $("#made .key").before($("#field"));
}
roomy.addEventListener("change", placeField);
placeField();

// --- messages -------------------------------------------------------------------------------

function say(title, body = "", { retry = false, offer = false, tone = "problem" } = {}) {
  message.hidden = title === null;
  message.className = `message ${tone}`;
  if (title === null) return message.replaceChildren();
  message.replaceChildren(
    h("p", {}, h("strong", {}, title), body ? ` ${body}` : ""),
    ...(retry ? [h("button", { type: "button", onclick: () => form.requestSubmit() }, "Try again")] : []),
    ...(offer && examples.length
      ? [h("p", {}, `The ${examples.length} questions above are answered already and still work.`)]
      : []),
  );
}

function untilMidnight() {
  const now = new Date();
  const minutes = Math.ceil((Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1) - now) / 60000);
  const hours = Math.floor(minutes / 60);
  return hours ? `${plural(hours, "hour")} and ${plural(minutes % 60, "minute")}` : plural(minutes, "minute");
}

const DAY_USED = () => `It is refilled at midnight UTC, in ${untilMidnight()}.`;

function explainProblem({ code, message: detail }) {
  const problems = {
    spend_limit: /this month/.test(detail)
      ? ["This month’s budget for new questions is used up.", "It is refilled on the first of next month.", { offer: true }]
      : ["Today’s budget for new questions is used up.", DAY_USED(), { offer: true }],
    indexing: ["The index is being updated.", "New questions work again when that is done, usually within a few minutes.", { retry: true, offer: true }],
    no_results: ["The search found no code for this question.", `Try naming a function, a class or a behaviour of ${repoName()}.`],
    invalid: ["The question could not be read.", "It may have at most 4,000 characters."],
    embedding_failed: ["The search service did not answer.", "This is usually over in a moment.", { retry: true, offer: true }],
    generation_failed: ["The language model did not answer.", "This is usually over in a moment.", { retry: true, offer: true }],
    unreachable: ["The server cannot be reached.", "Check that it is running and that you are online.", { retry: true }],
    broken: ["The connection was lost before the answer was complete.", "", { retry: true }],
  };
  const setup = ["not_configured", "no_index", "no_graph", "index_locked", "index_mismatch", "not_allowed",
    "index_unavailable", "ledger_unavailable"];
  if (problems[code]) return say(...problems[code]);
  if (setup.includes(code)) return say("New questions are not set up on this server.", `The service says: ${detail}.`, { offer: true });
  say("Something failed on the server.", "The question was not answered.", { retry: true, offer: true });
}

// --- asking ---------------------------------------------------------------------------------

function current(slug) {
  for (const link of document.querySelectorAll("a[data-slug]"))
    if (link.dataset.slug === slug) link.setAttribute("aria-current", "true");
    else link.removeAttribute("aria-current");
}

async function askQuestion(question) {
  running?.abort();
  const mine = (running = new AbortController());
  current(null);
  await chosen;
  if (mine !== running) return;
  if (`${location.pathname}${location.search}` !== address()) history.pushState(null, "", address());
  clear();
  drawField($("#field"), { ...size, blocks: [] });
  busy(true);
  say(`Searching ${repoName()}’s code and reading the best matches.`, "", { tone: "wait" });
  let frame = 0;
  let whole = false;
  try {
    for await (const [name, data] of ask(question, mine.signal)) {
      if (mine !== running) return;
      if (name === "start") warn(Boolean(data.warning));
      else if (name === "trace") {
        page.trace = data;
        size = { pieces: data.pieces, source_pieces: data.source_pieces };
        drawField($("#field"), data);
      }
      else if (name === "delta") {
        page.body += data.text;
        if (!frame)
          frame = requestAnimationFrame(() => {
            frame = 0;
            if (mine !== running || whole) return;
            say(null);
            show(false);
          });
      } else if (name === "sources") page.sources = data;
      else if (name === "done") {
        page.done = data;
        whole = true;
      } else if (name === "error") throw new ServiceProblem(data.code, data.detail);
    }
    if (!whole) throw new ServiceProblem("broken", "");
    say(null);
    show(true);
    finish();
    if (innerWidth >= 1080) notes.open(firstNote());
  } catch (error) {
    if (mine !== running) return;
    if (page.body) show(true);
    if (error.name === "AbortError") say("Stopped.", page.body ? "The answer below is not complete." : "", { tone: "plain" });
    else if (error instanceof ServiceProblem) {
      if (page.body && error.code !== "broken") say("The answer broke off here.", "The language model stopped before it was complete.", { retry: true });
      else explainProblem(error);
    } else {
      console.error(error);
      say("The answer could not be shown.", "", { retry: true });
    }
  } finally {
    if (mine === running) {
      cancelAnimationFrame(frame);
      running = null;
      busy(false);
    }
  }
}

/** What a complete answer says about itself. */
function finish() {
  if (page.done.status === "NOT_FOUND")
    say("The code that was found does not answer this.", "The model says so instead of guessing.", { tone: "plain" });
  else if (page.done.stop_reason === "max_tokens")
    say("This answer reached its length limit.", "Its end is missing.", { tone: "plain" });
}

// --- the recorded answers -------------------------------------------------------------------

function exampleLink({ slug, label }) {
  return h(
    "a",
    {
      href: address({ example: slug }),
      "data-slug": slug,
      onclick: (event) => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.button) return;
        event.preventDefault();
        history.pushState(null, "", address({ example: slug }));
        openExample(slug).then(() => {
          if (scrollY > form.offsetTop) form.scrollIntoView();
        });
      },
    },
    label,
  );
}

async function openExample(slug) {
  running?.abort();
  running = null;
  busy(false);
  current(slug);
  let answer;
  try {
    const response = await fetch(endpoint(`/examples/${encodeURIComponent(slug)}`));
    if (!response.ok) throw new Error(response.status);
    answer = await response.json();
  } catch {
    clear();
    return say("The recorded answer could not be loaded.", "The server cannot be reached.");
  }
  if ($(`#examples a[data-slug="${slug}"]`)?.getAttribute("aria-current") !== "true" || running) return; // another was chosen meanwhile
  clear();
  setQuestion(answer.question);
  size = { pieces: answer.trace.pieces, source_pieces: answer.trace.source_pieces };
  Object.assign(page, { recorded: true, trace: answer.trace, sources: answer.sources, done: answer.done, body: answer.text });
  show(true);
  finish();
  notes.open(firstNote());
}

// --- what the service can do now ------------------------------------------------------------

async function checkHealth() {
  const notice = $("#notice");
  let health, held;
  try {
    health = await (await fetch("/health")).json();
    const response = await fetch(endpoint());
    held = response.ok ? await response.json() : { index_exists: false };
  } catch {
    return;
  }
  let words = "";
  if (health.indexing) words = "The index is being updated, so new questions have to wait a few minutes.";
  else if (!health.anthropic_configured || !health.voyage_configured || !held.index_exists)
    words = "New questions are not set up on this server.";
  else if (health.spent_month_usd >= health.monthly_limit_usd) words = "This month’s budget for new questions is used up.";
  else if (health.spent_today_usd >= health.daily_limit_usd) words = `Today’s budget for new questions is used up. ${DAY_USED()}`;
  if (words && examples.length) words += " The ones below are answered already and still work.";
  if (!words && held.warning) words = "The index is incomplete: an index run did not finish, so answers may miss code.";
  notice.hidden = !words;
  notice.textContent = words;
}

// --- the repository -------------------------------------------------------------------------

/** The page's words are about the recorded repository; for another one they name it instead. */
function aboutRepository(listed) {
  if (listed.length > 1) {
    const select = $("#repo");
    select.append(...listed.map(({ id }) => h("option", { value: id }, id)));
    select.value = repo();
    select.addEventListener("change", () => location.assign(select.value === listed.find((item) => item.default)?.id ? "/" : `/?repo=${encodeURIComponent(select.value)}`));
    $("#repositories").hidden = false;
  }
  if (repo() === RECORDED) return;
  const name = repoName();
  document.title = `Code-Aware RAG: ask how ${name} works`;
  $("h1").textContent = `Ask how ${name} works. The answer is written from its source code and documentation, with footnotes that open the lines it rests on.`;
  $("label[for=question]").textContent = `Your question about ${name}’s code`;
  field.placeholder = `Ask about ${name}’s code`;
  $("footer p").textContent = `Answers are about the repository ${name}. They are written by a language model and can be wrong: open the footnotes.`;
  for (const element of document.querySelectorAll("[data-recorded]")) element.hidden = true;
}

// --- the page begins ------------------------------------------------------------------------

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (running) return running.abort();
  const question = field.value.trim();
  if (question) askQuestion(question);
  else field.focus();
});
field.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  if (!running) form.requestSubmit();
});
field.addEventListener("input", fit);
addEventListener("resize", fit);
// The title of a recorded answer is there to be replaced: the first click selects all of it.
field.addEventListener("focus", () => page?.recorded && field.select());
addEventListener("popstate", () => fromAddress());
addEventListener("keydown", (event) => {
  if (event.key === "Escape" && notes.active !== null) notes.open(null);
});

function fromAddress() {
  const wanted = new URLSearchParams(location.search).get("example");
  const slug = examples.some((example) => example.slug === wanted) ? wanted : examples[0]?.slug;
  if (slug) openExample(slug);
}

chosen = chooseRepo().then(aboutRepository);
try {
  await chosen;
  const listed = await (await fetch(endpoint("/examples"))).json();
  examples = listed.examples;
  revision = listed.source.revision?.split("@")[1] ?? null;
  $("#examples ul").append(...examples.map((example) => h("li", {}, exampleLink(example))));
  $("#examples").hidden = !examples.length;
  fromAddress();
} catch {
  say("The page could not be loaded.", "The server cannot be reached.");
}
checkHealth();
