from fastapi import FastAPI
from server.orders import cancel

app = FastAPI()


@app.post("/api/orders/{order_id}/cancel")
def cancel_order(order_id: int):
    return cancel(order_id)
