// The way from the question to the citations. One list of the blocks, which on a wide page
// stands between the two searches and the footnotes, with the lines drawn from where things are.
import { h, plural, svg } from "./dom.js";
import { breakable, linesOf, origin, showCode } from "./notes.js";

const GRAPH_ROWS = 6; // uncited blocks of the graph shown before "and n more"
const wide = matchMedia("(min-width: 1080px)");

const ordinal = (n) => {
  const tens = n % 100;
  return n + ((tens < 11 || tens > 13) && { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th");
};
const nameOf = (block) => {
  const names = block.names.filter((name) => name !== "<module>");
  if (!names.length) return "module code";
  return names.length > 1 ? `${names[0]} and ${names.length - 1} more` : names[0];
};
/** The higher the place in a search, the thicker its line. */
const width = (rank) => 1.2 + 5.5 / (1 + (rank - 1) / 4);

export class RouteMap {
  /** `choose(n)` opens footnote n. */
  constructor(root, choose) {
    Object.assign(this, { root, choose });
    this.active = null;
    new ResizeObserver(() => this.draw()).observe(root);
    document.fonts.ready.then(() => this.draw());
  }

  /** `cites` is [{n, block}], block an index into the trace or -1 when the check failed. */
  show(trace, cites) {
    Object.assign(this, { trace, cites });
    const cited = new Map();
    for (const { n, block } of cites) if (block >= 0) cited.set(block, [...(cited.get(block) ?? []), n]);
    const all = trace.blocks.map((block, i) => ({ block, i, notes: cited.get(i) ?? [] }));
    const byResult = (a, b) => a.block.result - b.block.result;
    const search = all.filter(({ block }) => block.origin === "search").sort(byResult);
    const graph = all
      .filter(({ block }) => block.origin === "graph")
      .sort((a, b) => !a.notes.length - !b.notes.length || a.block.links[0].result - b.block.links[0].result);
    const fill = all.filter(({ block }) => block.origin === "fill").sort(byResult);
    const docs = all.filter(({ block }) => block.origin === "docs");
    const graphShown = graph.filter(({ notes }, i) => notes.length || i < GRAPH_ROWS);
    const fillShown = fill.filter(({ notes }) => notes.length);

    const group = (title, rows, rest) =>
      rows.length || rest
        ? h("li", { class: "group" }, h("h3", {}, title), h("ol", {}, rows.map((row) => this.row(row))), rest ? h("p", {}, rest) : null)
        : null;
    const more = graph.length - graphShown.length;
    this.stations = h(
      "ol",
      { class: "stations" },
      group("The first results of the search", search),
      group("Added by the call graph", graphShown, more ? `and ${more} more` : ""),
      group("From the documentation", docs),
      group(
        fillShown.length ? "Further results that filled the budget, those cited" : "Further results that filled the budget",
        fillShown,
        fill.length - fillShown.length ? `${fillShown.length ? "and " : ""}${plural(fill.length - fillShown.length, "block")} the answer does not cite` : "",
      ),
    );
    this.start = h(
      "div",
      { class: "start", "aria-hidden": "true" },
      h("span", { class: "node question" }, "Question"),
      h("span", { class: "node meaning" }, "Meaning"),
      h("span", { class: "node words" }, "Exact words"),
    );
    this.badges = h(
      "div",
      { class: "badges" },
      cites.map(({ n, block }) =>
        h(
          "button",
          { type: "button", class: block < 0 ? "badge failed" : "badge", "data-n": n, "aria-label": `Open footnote ${n}`, onclick: () => this.choose(n) },
          String(n),
        ),
      ),
    );
    this.lines = svg("svg", { "aria-hidden": "true" });
    this.root.replaceChildren(this.lines, this.start, this.stations, this.badges);
    this.mark(this.active);
  }

  row({ block, i, notes }) {
    const ranks = [
      block.dense_rank && h("span", { class: "meaning" }, `${ordinal(block.dense_rank)} by meaning`),
      block.sparse_rank && h("span", { class: "words" }, `${ordinal(block.sparse_rank)} by words`),
      block.origin === "graph" && h("span", { class: "graph" }, origin(block).replace("Added by the call graph: ", "")),
    ].filter(Boolean);
    const row = h(
      "li",
      { class: `station ${block.origin}${notes.length ? " cited" : ""}`, "data-block": i },
      h("div", {}, h("b", {}, breakable(nameOf(block))), h("span", { class: "file" }, breakable(block.path), ", ", linesOf(block.start_line, block.end_line))),
      h("p", { class: "ranks" }, ranks),
      notes.length
        ? h("p", { class: "chips" }, notes.map((n) => h("button", { type: "button", class: "badge", "data-n": n, "aria-label": `Open footnote ${n}`, onclick: () => this.choose(n) }, String(n))))
        : null,
    );
    row.addEventListener("pointerenter", () => this.focus(i));
    row.addEventListener("pointerleave", () => this.focus(null));
    return row;
  }

  /** Follow one footnote back to the question. */
  mark(n) {
    this.active = n;
    if (!this.trace) return;
    const block = this.cites.find((cite) => cite.n === n)?.block;
    for (const badge of this.root.querySelectorAll(".badge")) badge.classList.toggle("on", Number(badge.dataset.n) === n);
    for (const row of this.root.querySelectorAll(".station")) row.classList.toggle("on", Number(row.dataset.block) === block);
    this.draw();
  }

  /** While the pointer is on a block only its own lines stay strong. */
  focus(block) {
    this.lines.classList.toggle("focused", block !== null);
    for (const path of this.lines.children)
      path.classList.toggle("near", block !== null && path.dataset.blocks.split(" ").includes(String(block)));
  }

  /** The block of a search result, which may have been merged into a larger one. */
  blockOfResult({ result, of }) {
    const [path, name] = of.split("::");
    const { blocks } = this.trace;
    const exact = blocks.findIndex((block) => block.result === result);
    return exact >= 0 ? exact : blocks.findIndex((block) => block.path === path && block.names.includes(name));
  }

  draw() {
    if (!this.trace || !this.lines) return;
    this.lines.replaceChildren();
    if (!wide.matches) return;
    const base = this.root.getBoundingClientRect();
    if (!base.width) return;
    this.lines.setAttribute("viewBox", `0 0 ${base.width} ${base.height}`);
    const at = (node, side) => {
      const box = node.getBoundingClientRect();
      return [(side === "left" ? box.left : side === "right" ? box.right : (box.left + box.right) / 2) - base.left, (box.top + box.bottom) / 2 - base.top];
    };
    const add = (d, kind, weight, blocks) =>
      this.lines.append(svg("path", { d, class: kind, "stroke-width": weight.toFixed(1), "data-blocks": blocks.join(" ") }));
    const curve = ([x1, y1], [x2, y2]) => {
      const middle = (x1 + x2) / 2;
      return `M${x1} ${y1}C${middle} ${y1} ${middle} ${y2} ${x2} ${y2}`;
    };
    const rows = new Map([...this.stations.querySelectorAll(".station")].map((row) => [Number(row.dataset.block), row]));
    const [question, meaning, words] = this.start.children;
    const left = (row, shift = 0) => {
      const [x, y] = at(row, "left");
      return [x + 7, y + shift];
    };
    const every = [...rows.keys()];
    add(curve(at(question, "right"), at(meaning, "left")), "meaning", 6, every);
    add(curve(at(question, "right"), at(words, "left")), "words", 6, every);
    for (const [i, row] of rows) {
      const { dense_rank: dense, sparse_rank: sparse, origin: from, links } = this.trace.blocks[i];
      if (from !== "graph") {
        if (dense) add(curve(at(meaning, "right"), left(row, -3)), "meaning", width(dense), [i]);
        if (sparse) add(curve(at(words, "right"), left(row, 3)), "words", width(sparse), [i]);
      } else {
        const source = this.blockOfResult(links[0]);
        if (!rows.has(source) || source === i) continue;
        const [x, y1] = left(rows.get(source));
        const [, y2] = left(row);
        const reach = Math.min(120, 40 + Math.abs(y2 - y1) / 6);
        add(`M${x} ${y1}C${x - reach} ${y1} ${x - reach} ${y2} ${x} ${y2}`, "graph", row.classList.contains("cited") ? 4 : 1.8, [i, source]);
      }
    }
    for (const badge of this.badges.children) {
      const { n, block } = this.cites.find((cite) => cite.n === Number(badge.dataset.n));
      if (!rows.has(block)) continue;
      const d = curve(at(rows.get(block), "right"), at(badge, "left"));
      if (n === this.active) add(d, "under", 11, [block]);
      add(d, n === this.active ? "cite on" : "cite", n === this.active ? 2.6 : 1.4, [block]);
    }
  }
}

/** Every block the model was given, in the order it got them; each opens its code. */
export function fillPack(details, trace) {
  details.open = false;
  details.querySelector("summary").textContent = `All ${plural(trace.blocks.length, "block")} the model read`;
  details.querySelector("ol").replaceChildren(
    ...trace.blocks.map((block) => {
      const code = h("div");
      const item = h("details", {}, h("summary", {}, h("b", {}, breakable(nameOf(block))), h("span", {}, breakable(block.path), ", ", linesOf(block.start_line, block.end_line)), h("span", { class: "why" }, origin(block))), code);
      item.addEventListener("toggle", () => {
        if (item.open && !code.querySelector(".code")) showCode(code, block.path, block.start_line, block.end_line);
      });
      return h("li", {}, item);
    }),
  );
}
