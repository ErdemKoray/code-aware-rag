import { useEffect, useState } from "react";
import { loadOrder } from "./api";

type Props = { id: number };

export function OrderCard({ id }: Props) {
  const [order, setOrder] = useState(null);

  useEffect(() => {
    loadOrder(id).then(setOrder);
  }, [id]);

  return <Panel title="Order">{order ? order.total : "..."}</Panel>;
}

const Panel = ({ title, children }) => (
  <section>
    <h2>{title}</h2>
    {children}
  </section>
);

export default function App() {
  return <OrderCard id={1} />;
}
