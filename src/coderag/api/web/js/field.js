// Every piece of the repository as one small square; the ones an answer used stand out.
import { h, number, plural } from "./dom.js";
import { repoName } from "./repo.js";

const COLUMNS = 96;
const PITCH = 4;
const GAP = 7; // between the code and its tests

/** The colour of the way a block was found; of the two rankings, the one that placed it higher. */
function foundBy({ origin, dense_rank: dense, sparse_rank: sparse }) {
  if (origin === "graph") return "--graph";
  return sparse && (!dense || sparse < dense) ? "--words" : "--link";
}

/** Without `cited` the answer is still being written: what the model reads is known, not what it
 * will cite. A trace without blocks is the repository before the search. */
export function drawField(figure, trace, cited = new Set()) {
  figure.hidden = !trace?.pieces;
  if (figure.hidden) return;
  const canvas = figure.querySelector("canvas");
  const style = getComputedStyle(document.documentElement);
  const color = (name) => style.getPropertyValue(name).trim();
  const codeRows = Math.ceil(trace.source_pieces / COLUMNS);
  const testRows = Math.ceil((trace.pieces - trace.source_pieces) / COLUMNS);
  const width = COLUMNS * PITCH + 2;
  const height = (codeRows + testRows) * PITCH + GAP + 2;
  const scale = Math.max(2, Math.ceil(devicePixelRatio || 1));
  canvas.width = width * scale;
  canvas.height = height * scale;
  const pen = canvas.getContext("2d");
  pen.scale(scale, scale);
  const place = (piece) => {
    const test = piece >= trace.source_pieces;
    const i = test ? piece - trace.source_pieces : piece;
    return [1 + (i % COLUMNS) * PITCH, 1 + (Math.floor(i / COLUMNS) + (test ? codeRows : 0)) * PITCH + (test ? GAP : 0)];
  };
  pen.fillStyle = color("--unread");
  for (let piece = 0; piece < trace.pieces; piece++) pen.fillRect(...place(piece), 3, 3);
  const read = new Set();
  const blocks = trace.blocks.map((block, i) => ({ block, cited: cited.has(i) }));
  for (const { block, cited: isCited } of blocks.sort((a, b) => a.cited - b.cited))
    for (const piece of block.pieces) {
      read.add(piece);
      const [x, y] = place(piece);
      pen.fillStyle = color(isCited ? "--ink" : foundBy(block));
      pen.fillRect(x - 1, y - 1, 5, 5);
      if (isCited) {
        pen.fillStyle = color("--mark");
        pen.fillRect(x, y, 3, 3);
      }
    }
  const caption = `Every square is a piece of ${repoName()}, ${number(trace.pieces)} in all: its code above, its tests below.${read.size ? ` The model read ${number(read.size)}.` : ""}`;
  canvas.setAttribute("aria-label", caption);
  figure.querySelector("figcaption").replaceChildren(
    caption,
    cited.size ? h("span", {}, " The ", h("mark", {}, plural(cited.size, "block")), ` the answer cites ${cited.size === 1 ? "is" : "are"} marked.`) : "",
  );
}
