// An answer in Markdown becomes the text of a paper: every citation a numbered footnote, and the
// sentence before it the claim that the footnote rests on.
import { h } from "./dom.js";
import { findCitations } from "./citations.js";

const INLINE = /`([^`]+)`|\*\*(.+?)\*\*|(?<![\w*])\*([^*\s][^*]*)\*(?!\w)|\[([^\]]+)\]\((?:[^)\s]+)\)/g;

/** What is still being written at the end of a stream is held back until it is whole. */
export function settled(text) {
  const open = text.lastIndexOf("[");
  if (open > text.lastIndexOf("]") && text.length - open < 400) text = text.slice(0, open);
  const line = text.slice(text.lastIndexOf("\n") + 1);
  if ((line.match(/`/g) ?? []).length % 2) text = text.slice(0, text.lastIndexOf("`"));
  if ((line.match(/\*\*/g) ?? []).length % 2) text = text.slice(0, text.lastIndexOf("**"));
  return text.trimEnd();
}

/** The text cut at its footnotes: strings, and {refs: [n, ...]} where footnotes stand. */
function cut(text, citations, offset) {
  const parts = [];
  let at = 0;
  let i = 0;
  const inside = citations.filter((c) => c.from >= offset && c.to <= offset + text.length);
  while (i < inside.length) {
    // citations that follow each other with nothing but a separator are one group
    let last = i;
    while (
      last + 1 < inside.length &&
      /^\s*[;,]?\s*$/.test(text.slice(inside[last].to - offset, inside[last + 1].from - offset))
    )
      last += 1;
    let from = inside[i].from - offset;
    let to = inside[last].to - offset;
    const refs = inside.slice(i, last + 1).map((c) => c.n);
    const open = text.lastIndexOf("[", from);
    const close = text.indexOf("]", to);
    const bracketed = open >= at && close >= 0 && !text.slice(open, from).includes("]");
    let spare = "";
    let shown = null;
    if (bracketed) {
      spare = (text.slice(open + 1, from) + text.slice(to, close)).replace(/^[\s;,]+|[\s;,]+$/g, "");
      from = open;
      to = close + 1;
    } else {
      // named in the sentence itself: the path stays, the lines become the footnote
      if (text[from - 1] === "`" && text[to] === "`") [from, to] = [from - 1, to + 1];
      shown = "`" + inside[i].path + "`";
    }
    parts.push(text.slice(at, from) + (shown ?? ""), { refs });
    if (spare) parts.push(` (${spare})`);
    at = to;
    i = last + 1;
  }
  parts.push(text.slice(at));
  return parts;
}

function inline(text) {
  const nodes = [];
  let at = 0;
  for (const match of text.matchAll(INLINE)) {
    nodes.push(text.slice(at, match.index));
    if (match[1]) nodes.push(h("code", {}, match[1]));
    else if (match[2]) nodes.push(h("strong", {}, inline(match[2])));
    else if (match[3]) nodes.push(h("em", {}, inline(match[3])));
    else nodes.push(match[4]);
    at = match.index + match[0].length;
  }
  nodes.push(text.slice(at));
  return nodes.filter((node) => node !== "");
}

/** Where the last sentence of a text begins (a period inside code does not end one). */
function lastSentence(text) {
  const plain = text.replace(/`[^`]*`/g, (code) => "x".repeat(code.length)).trimEnd();
  let start = 0;
  for (const match of plain.matchAll(/[.?!:](?:\*\*)?\s+/g))
    if (match.index + match[0].length < plain.length) start = match.index + match[0].length;
  // bold markers must not be torn apart
  return (text.slice(0, start).match(/\*\*/g) ?? []).length % 2 ? 0 : start;
}

function line(text, offset, citations, ref) {
  const nodes = [];
  let claim = null;
  const parts = cut(text, citations, offset);
  parts.forEach((part, i) => {
    if (typeof part !== "string") {
      nodes.push(h("span", { class: "refs" }, part.refs.map((n) => ref(n, claim ?? n))));
      return;
    }
    const next = parts[i + 1];
    if (next?.refs === undefined) return nodes.push(...inline(part));
    const trimmed = part.trimEnd();
    const [, lead] = i ? trimmed.match(/^([.,;:)]*\s*)/) : ["", ""];
    const body = trimmed.slice(lead.length);
    const from = lastSentence(body);
    nodes.push(...inline(lead + body.slice(0, from)));
    if (body.slice(from)) {
      claim = next.refs[0];
      nodes.push(h("span", { class: "claim", "data-claim": claim }, inline(body.slice(from))));
    }
  });
  return nodes;
}

/** Blocks of the Markdown a model writes: paragraphs, headings, nested lists, fenced code. */
function blocks(text) {
  const out = [];
  const stack = []; // open lists, innermost last: {indent, list}
  let at = 0;
  let paragraph = null;
  let fence = null;
  for (const raw of text.split("\n")) {
    const offset = at;
    at += raw.length + 1;
    if (fence) {
      if (/^\s*```/.test(raw)) fence = null;
      else fence.text += raw + "\n";
      continue;
    }
    if (/^\s*```/.test(raw)) {
      out.push((fence = { kind: "code", text: "" }));
      paragraph = null;
      continue;
    }
    if (!raw.trim()) {
      paragraph = null;
      continue;
    }
    const heading = raw.match(/^(#{1,6})\s+/);
    const bullet = raw.match(/^(\s*)([-*+]|\d+[.)])\s+/);
    if (heading) {
      out.push({ kind: "heading", text: raw.slice(heading[0].length), offset: offset + heading[0].length });
      stack.length = 0;
      paragraph = null;
    } else if (bullet) {
      const indent = bullet[1].length;
      while (stack.length && stack.at(-1).indent > indent) stack.pop();
      let open = stack.at(-1);
      if (!open || open.indent < indent) {
        const list = { kind: "list", ordered: /\d/.test(bullet[2]), start: parseInt(bullet[2]) || 1, items: [] };
        (open ? open.list.items.at(-1).children : out).push(list);
        stack.push((open = { indent, list }));
      }
      paragraph = { kind: "item", text: raw.slice(bullet[0].length), offset: offset + bullet[0].length, children: [] };
      open.list.items.push(paragraph);
    } else if (paragraph) {
      paragraph.text += "\n" + raw; // the same length as in the source, so offsets hold
    } else {
      if (!/^\s/.test(raw)) stack.length = 0;
      paragraph = { kind: "paragraph", text: raw, offset };
      (stack.length ? stack.at(-1).list.items.at(-1).children : out).push(paragraph);
    }
  }
  return out;
}

/**
 * The nodes of an answer and its citations, numbered from 1.
 * `ref(n, claim)` makes the element of footnote n, whose claim is marked `claim`.
 */
export function render(text, ref) {
  const citations = findCitations(text).map((citation, i) => ({ ...citation, n: i + 1 }));
  const make = (block) => {
    const content = () => line(block.text, block.offset, citations, ref);
    if (block.kind === "code") return h("pre", { class: "sample" }, h("code", {}, block.text));
    if (block.kind === "heading") return h("h3", {}, content());
    if (block.kind === "paragraph") return h("p", {}, content());
    return h(
      block.ordered ? "ol" : "ul",
      { start: block.ordered && block.start > 1 ? block.start : null },
      block.items.map((item) =>
        h("li", {}, h("div", {}, line(item.text, item.offset, citations, ref)), item.children.map(make)),
      ),
    );
  };
  return { nodes: blocks(text).map(make), citations };
}
