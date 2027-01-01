// The footnotes: in the margin next to their claims on a wide page, under the claim on a narrow one.
import { $, h } from "./dom.js";
import { fetchCode, listing } from "./code.js";

const AROUND = 2; // lines of surroundings shown with a citation
const SPACE = 12; // between two notes of the margin
const wide = matchMedia("(min-width: 1080px)");
const calm = matchMedia("(prefers-reduced-motion: reduce)");

export const lines = (start, end) => (start === end ? `line ${start}` : `lines ${start}–${end}`);

export const linesOf = (start, end) => h("span", { class: "lines-of" }, lines(start, end));

/** How a block came into the context, in a visitor's words. */
export function origin(block) {
  if (!block) return "";
  if (block.origin === "docs") return "From the documentation";
  if (block.origin !== "graph") return `Search result ${block.result}`;
  const link = block.links[0];
  const other = link.of.split("::").pop();
  const relation = {
    callee: `called by ${other}`,
    caller: `calls ${other}`,
    class: `the class of ${other}`,
    dependency: `a dependency of ${other}`,
    screen: `the screen of ${other}`,
    request: `the request of ${other}`,
    endpoint: `the endpoint of ${other}`,
    service: `a service of ${other}`,
    data: `the data of ${other}`,
  }[link.relation];
  return `Added by the call graph: ${relation}`;
}

/** The code of a block or citation, put into `target` when it arrives. */
export async function showCode(target, path, start, end, around = 0) {
  target.replaceChildren(h("p", { class: "wait" }, "Loading the code"));
  try {
    const code = await fetchCode(path, Math.max(1, start - around), end + around);
    target.replaceChildren(listing(code, start, end));
  } catch (error) {
    const text = error instanceof TypeError ? "The server cannot be reached." : error.message;
    target.replaceChildren(h("p", { class: "wait" }, text));
  }
}

export class Notes {
  /** `list` is the margin, `text` the answer; `opened(n | null)` hears which note is open. */
  constructor(list, text, opened) {
    Object.assign(this, { list, text, opened });
    this.items = new Map();
    this.active = null;
    this.source = null;
    addEventListener("resize", () => this.arrange());
    wide.addEventListener("change", () => this.settle());
    document.fonts.ready.then(() => this.layout());
  }

  clear() {
    for (const { node } of this.items.values()) node.remove();
    this.items.clear();
    this.active = null;
    this.list.style.height = "";
  }

  /** The element of footnote n in the text. */
  ref(n, claim) {
    return h(
      "a", // and not a button, so that a line never breaks between a claim and its number
      {
        href: `#note-${n}`,
        role: "button",
        class: "ref",
        "data-n": n,
        "data-of": claim,
        "aria-expanded": String(this.active === n),
        "aria-controls": `note-${n}`,
        "aria-label": `Footnote ${n}`,
        onclick: (event) => {
          event.preventDefault();
          this.toggle(n);
        },
        onkeydown: (event) => {
          if (event.key !== " ") return;
          event.preventDefault();
          this.toggle(n);
        },
      },
      String(n),
    );
  }

  /** One note for each citation; what is there already stays, so an open note stays open. */
  update(citations) {
    this.home(); // a note opened inside the text must survive the text being replaced
    for (const citation of citations) {
      const known = this.items.get(citation.n);
      if (known && known.path === citation.path && known.start === citation.start && known.end === citation.end)
        continue;
      known?.node.remove();
      this.items.set(citation.n, { ...citation, ...this.make(citation) });
    }
    for (const [n, item] of this.items)
      if (n > citations.length) {
        item.node.remove();
        this.items.delete(n);
      }
    this.home();
  }

  make({ n, path, start, end }) {
    const why = h("p", { class: "why" });
    const code = h("div");
    const body = h("div", { class: "body", hidden: true }, code, why);
    const head = h(
      "button",
      { type: "button", class: "head", "aria-expanded": "false", onclick: () => this.toggle(n) },
      h("b", {}, String(n)),
      h("span", {}, breakable(path), ", ", linesOf(start, end)),
    );
    const node = h("li", { class: "note", id: `note-${n}` }, head, body);
    return { node, head, body, code, why, shown: false };
  }

  /** What the server and the trace say about each citation. */
  explain(blockOf, verdicts, link) {
    for (const item of this.items.values()) {
      const verdict = verdicts?.[item.n - 1];
      const same = verdict && verdict.path === item.path && verdict.start_line === item.start;
      const failed = same && !verdict.valid;
      const url = link?.(item);
      item.node.classList.toggle("failed", failed);
      item.why.replaceChildren(
        failed
          ? h("strong", {}, `Failed the check: ${verdict.reason}. `)
          : origin(blockOf(item)),
        url ? h("a", { href: url, rel: "noopener" }, "On GitHub") : "",
      );
      this.text.querySelector(`.ref[data-n="${item.n}"]`)?.classList.toggle("failed", failed);
    }
    this.layout();
  }

  toggle(n) {
    this.open(this.active === n ? null : n, true);
  }

  open(n, asked = false) {
    this.active = this.items.has(n) ? n : null;
    this.settle();
    this.opened(this.active);
    const item = this.items.get(this.active);
    if (!item) return;
    if (!item.shown) {
      item.shown = true;
      showCode(item.code, item.path, item.start, item.end, AROUND).then(() => {
        item.shown = $(".code", item.code) !== null; // a failure may be tried again
        this.layout();
        if (asked) this.reveal(item);
      });
    } else if (asked) this.reveal(item);
  }

  reveal(item) {
    if (this.active !== item.n) return;
    const box = item.node.getBoundingClientRect();
    if (box.bottom > innerHeight || box.top < 0)
      item.node.scrollIntoView({ block: "nearest", behavior: calm.matches ? "auto" : "smooth" });
  }

  /** The marks in the text and the open note, as `active` says. */
  settle() {
    this.home();
    for (const item of this.items.values()) {
      const on = item.n === this.active;
      item.node.classList.toggle("on", on);
      item.body.hidden = !on;
      item.head.setAttribute("aria-expanded", String(on));
    }
    let claim = null;
    for (const ref of this.text.querySelectorAll(".ref")) {
      const on = Number(ref.dataset.n) === this.active;
      ref.classList.toggle("on", on);
      ref.setAttribute("aria-expanded", String(on));
      if (on) claim = ref.dataset.of;
    }
    for (const span of this.text.querySelectorAll(".claim"))
      span.classList.toggle("on", span.dataset.claim === claim);
    if (!wide.matches && this.active !== null) {
      // under the paragraph or list item that makes the claim
      const ref = this.text.querySelector(`.ref[data-n="${this.active}"]`);
      ref?.closest("p, li > div, h3")?.after(this.items.get(this.active).node);
    }
    this.layout();
  }

  /** Every note back in the list, in order. */
  home() {
    this.list.append(...[...this.items.values()].sort((a, b) => a.n - b.n).map((item) => item.node));
  }

  arrange() {
    cancelAnimationFrame(this.frame);
    this.frame = requestAnimationFrame(() => this.layout());
  }

  /** Each note level with its footnote; the open one first, the others make room for it. */
  layout() {
    const items = [...this.items.values()].sort((a, b) => a.n - b.n);
    if (!wide.matches) {
      this.list.style.height = "";
      for (const { node } of items) node.style.top = "";
      return;
    }
    const base = this.list.getBoundingClientRect().top;
    const places = items.map(({ n, node }) => {
      const ref = this.text.querySelector(`.ref[data-n="${n}"]`);
      return { want: ref ? ref.getBoundingClientRect().top - base - 4 : 0, height: node.offsetHeight };
    });
    let floor = 0;
    for (const place of places) {
      place.top = Math.max(place.want, floor);
      floor = place.top + place.height + SPACE;
    }
    const at = items.findIndex(({ n }) => n === this.active);
    if (at > 0) {
      // push the notes above the open one up, as far as there is room, to bring it to its claim
      const above = places.slice(0, at).reduce((sum, place) => sum + place.height + SPACE, 0);
      places[at].top = Math.max(places[at].want, above);
      for (let i = at - 1; i >= 0; i--)
        places[i].top = Math.min(places[i].top, places[i + 1].top - places[i].height - SPACE);
      for (let i = at + 1; i < places.length; i++)
        places[i].top = Math.max(places[i].want, places[i - 1].top + places[i - 1].height + SPACE);
    }
    items.forEach(({ node }, i) => (node.style.top = `${Math.round(places[i].top)}px`));
    const last = places.at(-1);
    this.list.style.height = last ? `${Math.ceil(last.top + last.height)}px` : "";
  }
}

/** A path that may break after a slash or an underscore. */
export function breakable(path) {
  return path.split(/(?<=[/_])/).flatMap((part, i) => (i ? [h("wbr"), part] : [part]));
}
