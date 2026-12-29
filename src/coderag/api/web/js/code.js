// Lines of the repository, as a note shows them.
import { h } from "./dom.js";
import { endpoint } from "./repo.js";

const KEYWORDS =
  "async|await|def|class|return|if|else|elif|not|or|and|raise|import|from|assert|None|True|False|for|in|is|with|as|yield|try|except|finally|while|lambda|pass|break|continue|global|nonlocal|del";
const TOKEN = new RegExp(
  `(?<s>[rbfRBF]{0,2}(?:"(?:[^"\\\\\\n]|\\\\.)*"|'(?:[^'\\\\\\n]|\\\\.)*'))|(?<c>#.*)|(?<d>^\\s*@[\\w.]+)|(?<k>\\b(?:${KEYWORDS})\\b)`,
  "g",
);
const TRIPLE = /"""|'''/g;

/** The lines as nodes; a string over several lines is followed from line to line. `quote` closes
 * the string that the first line is inside of, if it is. */
function colored(lines, quote) {
  return lines.map((text) => {
    if (quote !== null) {
      const end = text.indexOf(quote);
      if (end < 0) return [h("span", { class: "s" }, text)];
      const cut = end + 3;
      quote = null;
      return [h("span", { class: "s" }, text.slice(0, cut)), ...tokens(text.slice(cut))];
    }
    const marks = [...text.matchAll(TRIPLE)];
    if (marks.length % 2 === 1) {
      const from = marks.at(-1).index;
      quote = marks.at(-1)[0];
      return [...tokens(text.slice(0, from)), h("span", { class: "s" }, text.slice(from))];
    }
    return tokens(text);
  });
}

function tokens(text) {
  const nodes = [];
  let at = 0;
  for (const match of text.matchAll(TOKEN)) {
    const kind = Object.keys(match.groups).find((name) => match.groups[name] !== undefined);
    nodes.push(text.slice(at, match.index), h("span", { class: kind }, match[0]));
    at = match.index + match[0].length;
  }
  nodes.push(text.slice(at));
  return nodes;
}

const kept = new Map();

/** The lines of a file from the service; asked once per range. */
export async function fetchCode(path, start, end) {
  const key = `${path}:${start}-${end}`;
  if (!kept.has(key)) {
    const query = new URLSearchParams({ path, start, end });
    const asked = fetch(endpoint(`/code?${query}`)).then(async (response) => {
      if (response.ok) return response.json();
      const { code } = await response.json().catch(() => ({}));
      throw new Error(
        {
          index_mismatch: "This file has changed since it was indexed, so its lines have moved.",
          not_found: "This file is not in the indexed code.",
          invalid: "These lines are not in the file.",
          indexing: "The index is being updated. Open the note again in a moment.",
        }[code] ?? "The code could not be loaded.",
      );
    });
    asked.catch(() => kept.delete(key)); // so that opening the note again asks again
    kept.set(key, asked);
  }
  return kept.get(key);
}

/** A listing; lines outside [from, to] are the surroundings and stay pale. */
export function listing(code, from = code.start_line, to = code.end_line) {
  let { lines, start_line: first, inside } = code;
  while (first < from && !lines[0].trim()) [lines, first] = [lines.slice(1), first + 1];
  while (first + lines.length - 1 > to && !lines.at(-1).trim()) lines = lines.slice(0, -1);
  const indents = lines.filter((text) => text.trim()).map((text) => text.match(/^ */)[0].length);
  const shared = indents.length ? Math.min(...indents) : 0;
  const rows = colored(lines.map((text) => text.slice(shared)), inside).map((nodes, i) => {
    const n = first + i;
    const around = n < from || n > to;
    return h("span", { class: around ? "row around" : "row" }, h("i", { "data-n": n }), h("b", {}, nodes, "\n"));
  });
  return h("pre", { class: "code", tabindex: "0", "aria-label": `${code.path}, lines ${from} to ${to}` }, h("code", {}, rows));
}
