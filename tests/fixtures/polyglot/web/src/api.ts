import type { Order } from "./types";

const BASE = "/api";

export interface Page<T> {
  items: T[];
  next?: string;
}

export type OrderId = number | string;

export enum Mode {
  Read = "read",
  Write = "write",
}

/** Reads one order. */
export async function loadOrder(id: OrderId): Promise<Order> {
  const answer = await fetch(`${BASE}/orders/${id}`);
  return parse(answer);
}

function parse(answer: Response): Promise<Order> {
  return answer.json();
}

export const saveOrder = async (order: Order): Promise<Order> => {
  const answer = await fetch(`${BASE}/orders`, { method: "POST", body: encode(order) });
  return parse(answer);
};

const encode = (order: Order) => JSON.stringify(order);

export abstract class Client {
  private retries = 3;

  constructor(readonly base: string) {}

  @logged
  get(path: string): Promise<Response> {
    return this.send(path);
  }

  protected abstract send(path: string): Promise<Response>;
}
