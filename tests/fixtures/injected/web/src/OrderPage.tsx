import { useState } from "react";
import { cancelOrder } from "./api";

export function OrderPage({ orderId }: { orderId: number }) {
  const [state, setState] = useState("open");

  async function onCancel() {
    await cancelOrder(orderId);
    setState("cancelled");
  }

  return (
    <section>
      <p>Order {orderId} is {state}</p>
      <button onClick={onCancel}>Cancel the order</button>
    </section>
  );
}
