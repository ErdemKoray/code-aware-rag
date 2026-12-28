// The citations of an answer, found the way the server finds them (generate/citations.py), so the
// third footnote here is the third citation there. The server's check stays the only check.

const CITATION =
  /(?<![\w./-])(?<path>\w[\w./-]*\.\w+):(?<l>L)?(?<start>\d+)(?:\s*[-\u2013]\s*L?(?<end>\d+))?/g;
const MORE = /\s*[;,]\s*L(?<start>\d+)(?:\s*[-\u2013]\s*L?(?<end>\d+))?/y;
const SOURCES = new Set(["py", "pyi", "md", "rst", "toml", "cfg", "ini", "txt", "json", "yml", "yaml"]);

/** [{path, start, end, from, to}], where from and to are places in the text. */
export function findCitations(text) {
  const found = [];
  for (const match of text.matchAll(CITATION)) {
    const { path, l, start, end } = match.groups;
    if (!l && !SOURCES.has(path.split(".").pop().toLowerCase())) continue;
    let to = match.index + match[0].length;
    found.push({ path, start: +start, end: +(end ?? start), from: match.index, to });
    while (l) {
      MORE.lastIndex = to;
      const more = MORE.exec(text);
      if (!more) break;
      const from = to;
      to = MORE.lastIndex;
      found.push({ path, start: +more.groups.start, end: +(more.groups.end ?? more.groups.start), from, to });
    }
  }
  return found;
}
