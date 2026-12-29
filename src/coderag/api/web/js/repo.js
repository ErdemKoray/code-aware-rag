// Which repository the page asks about: ?repo=<id>, else the default of the service.

/** The repository the page's own words and the recorded answers are about. */
export const RECORDED = "fastapi";

let chosen = RECORDED;
let fallback = RECORDED;

export const repo = () => chosen;
export const repoName = () => (chosen === RECORDED ? "FastAPI" : chosen);

/** The address of one of the repository's endpoints. */
export const endpoint = (path = "") => `/repos/${encodeURIComponent(chosen)}${path}`;

/** The address of this page with these parameters, keeping the repository. */
export function address(params = {}) {
  const query = new URLSearchParams({ ...(chosen === fallback ? {} : { repo: chosen }), ...params }).toString();
  return query ? `/?${query}` : "/";
}

/** Settles the repository and returns the registered ones. */
export async function chooseRepo() {
  let listed = [];
  try {
    const response = await fetch("/repos");
    if (response.ok) listed = (await response.json()).repositories;
  } catch {
    // The page still shows its recorded answers.
  }
  fallback = listed.find((item) => item.default)?.id ?? RECORDED;
  const wanted = new URLSearchParams(location.search).get("repo");
  chosen = wanted === RECORDED || listed.some((item) => item.id === wanted) ? wanted : fallback;
  return listed;
}
