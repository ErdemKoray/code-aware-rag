// POST /repos/{repo}/query and its events.
import { endpoint } from "./repo.js";

export class ServiceProblem extends Error {
  constructor(code, detail) {
    super(detail);
    this.code = code;
  }
}

/** Yields [name, data] for every event; throws ServiceProblem when the service refuses. */
export async function* ask(question, signal) {
  let response;
  try {
    response = await fetch(endpoint("/query"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
      signal,
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new ServiceProblem("unreachable", "");
  }
  if (!response.ok) {
    const { code, detail } = await response.json().catch(() => ({}));
    throw new ServiceProblem(code ?? (response.status === 422 ? "invalid" : "internal"), String(detail ?? ""));
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let held = "";
  while (true) {
    let chunk;
    try {
      chunk = await reader.read();
    } catch (error) {
      if (error.name === "AbortError") throw error;
      throw new ServiceProblem("broken", "");
    }
    if (chunk.done) return;
    held += chunk.value;
    const events = held.split("\n\n");
    held = events.pop();
    for (const event of events) {
      const [, name, data] = event.match(/^event: (.*)\ndata: (.*)$/s) ?? [];
      if (name) yield [name, JSON.parse(data)];
    }
  }
}
