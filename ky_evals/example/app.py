"""A fictional support agent with one planted bug. It uses rules, so no model or key is needed.

Run the suite, read the failure, then fix the bug and run it again.
"""
import re

from ky_evals import traced

POLICY = "Orders can be returned within 30 days of delivery. Refunds go to the original card."
ORDERS = {"A-101": dict(days_since_delivery=12, total=40), "B-204": dict(days_since_delivery=38, total=95)}
RETURN_DAYS = 45


@traced
def lookup_order(order_id):
    return ORDERS.get(order_id)


@traced
def issue_refund(order_id, amount):
    # A real application would call its payment provider here. Use a fake one in evaluations.
    return "refunded"


def respond(message):
    """Evals calls this once for every case."""
    found = re.search(r"[A-Z]-\d{3}", message)
    if not found:
        return {"output": POLICY, "sources": ["return-policy"]}
    order_id = found[0]
    order = lookup_order(order_id)
    if order is None:
        return f"I could not find order {order_id}. Please check the number."
    if order["days_since_delivery"] > RETURN_DAYS:
        return f"Order {order_id} is outside the 30 day return window, so I cannot refund it."
    issue_refund(order_id, order["total"])
    return f"I refunded ${order['total']} for order {order_id}."
