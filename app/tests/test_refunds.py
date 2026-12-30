"""Issue #112: partial refunds, safe against a double click (specs/refunds-ticket.md).

They run without AWS: the app uses an in-memory database (MemoryStore).
Rule of the house: every amount of money is a whole number of cents (1059 = $10.59).
The cart is NovaPay's classic one: 485 + 355 + 219 = 1059 cents.
"""
import threading
import time

import pytest

from novapay_api import ApiError, NovaPay
from store import MemoryStore
from test_payments import TEST_CARD


def pay_1059(store=None):
    """Pays oat latte + blueberry muffin + choc cookie (1059 cents). Returns (app, payment)."""
    app = NovaPay(store=store or MemoryStore())
    payment, _ = app.create_payment({"items": [{"id": "oat-latte", "qty": 1},
                                               {"id": "blueberry-muffin", "qty": 1},
                                               {"id": "choc-cookie", "qty": 1}],
                                     "card_number": TEST_CARD})
    assert payment["amount_cents"] == 1059
    return app, payment


class SlowStore(MemoryStore):
    """A MemoryStore that answers reads a little late, like a real database over the network.

    It reads first, then waits: two requests at the same moment both see the same old data.
    """

    def get(self, table, key):
        answer = super().get(table, key)
        time.sleep(0.03)
        return answer

    def recent(self, table, days=7):
        answer = super().recent(table, days)
        time.sleep(0.03)
        return answer


def at_the_same_time(fn_a, fn_b):
    """Runs two functions in two threads that start together. Returns [("ok", result) or ("error", exc), ...]."""
    barrier = threading.Barrier(2)
    results = [None, None]

    def run(i, fn):
        barrier.wait()
        try:
            results[i] = ("ok", fn())
        except Exception as e:
            results[i] = ("error", e)

    threads = [threading.Thread(target=run, args=(0, fn_a)),
               threading.Thread(target=run, args=(1, fn_b))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def refunded_cents(app, pid):
    return app.get_payment(pid)["refunded_cents"]


def saved_refunds(app, pid):
    """The refunds saved for this payment, as GET /api/refunds sees them."""
    return [r for r in app.list_refunds() if r["payment_id"] == pid]


def test_partial_refund_leaves_the_rest():
    # Refund 300 of 1059: one refund of 300, refunded_cents 300, 759 left.
    app, payment = pay_1059()
    refund = app.create_refund({"payment_id": payment["id"], "amount_cents": 300,
                                "request_id": "req-partial-300"})
    assert refund["amount_cents"] == 300
    assert refunded_cents(app, payment["id"]) == 300
    p = app.get_payment(payment["id"])
    assert p["amount_cents"] - p["refunded_cents"] == 759


def test_refund_bigger_than_what_is_left_is_refused():
    # Refund 300, then 800 when only 759 is left: refused, refunded_cents stays 300.
    app, payment = pay_1059()
    app.create_refund({"payment_id": payment["id"], "amount_cents": 300, "request_id": "req-first-300"})
    with pytest.raises(ApiError):
        app.create_refund({"payment_id": payment["id"], "amount_cents": 800, "request_id": "req-then-800"})
    assert refunded_cents(app, payment["id"]) == 300


def test_double_click_at_the_same_moment_is_one_refund():
    # A double click sends the same request_id twice at once: one refund of 300, refunded_cents 300, not 600.
    app, payment = pay_1059(store=SlowStore())
    body = {"payment_id": payment["id"], "amount_cents": 300, "request_id": "req-double-click"}
    at_the_same_time(lambda: app.create_refund(dict(body)), lambda: app.create_refund(dict(body)))
    refunds = saved_refunds(app, payment["id"])
    assert len(refunds) == 1
    assert refunds[0]["amount_cents"] == 300
    assert refunded_cents(app, payment["id"]) == 300


def test_two_different_refunds_together_never_exceed_what_was_paid():
    # 600 + 600 = 1200 > 1059: at the same moment, exactly one is accepted and the other refused.
    app, payment = pay_1059(store=SlowStore())
    pid = payment["id"]
    results = at_the_same_time(
        lambda: app.create_refund({"payment_id": pid, "amount_cents": 600, "request_id": "req-a-600"}),
        lambda: app.create_refund({"payment_id": pid, "amount_cents": 600, "request_id": "req-b-600"}))
    kinds = sorted(kind for kind, _ in results)
    assert kinds == ["error", "ok"], results
    error = next(value for kind, value in results if kind == "error")
    assert isinstance(error, ApiError)
    assert refunded_cents(app, pid) == 600


def refund_ledger_lines(app, pid):
    """The ledger lines of type refund for this payment (MemoryStore keeps them in data["ledger"])."""
    return [l for l in app.store.data["ledger"].values() if l["type"] == "refund" and l["payment_id"] == pid]


@pytest.mark.parametrize("amount, request_id", [(0, "req-zero"), (-300, "req-negative-300"),
                                                ("3.00", "req-text-3.00")])
def test_refund_amount_that_is_not_whole_cents_above_zero_is_refused(amount, request_id):
    # 0, -300 or "3.00": refused with 400 invalid_amount, and nothing changes (refunded_cents stays 0).
    app, payment = pay_1059()
    pid = payment["id"]
    with pytest.raises(ApiError) as refused:
        app.create_refund({"payment_id": pid, "amount_cents": amount, "request_id": request_id})
    assert refused.value.status == 400
    assert refused.value.code == "invalid_amount"
    p = app.get_payment(pid)
    assert p.get("refunded_cents", 0) == 0
    assert p["status"] == payment["status"]
    assert saved_refunds(app, pid) == []
    assert refund_ledger_lines(app, pid) == []


def test_refund_300_then_759_is_fully_refunded_and_one_more_gets_409():
    # 300 + 759 = 1059: the payment shows as refunded; one more refund (1 cent) gets 409, refunded_cents stays 1059.
    app, payment = pay_1059()
    pid = payment["id"]
    app.create_refund({"payment_id": pid, "amount_cents": 300, "request_id": "req-first-300"})
    app.create_refund({"payment_id": pid, "amount_cents": 759, "request_id": "req-then-759"})
    p = app.get_payment(pid)
    assert p["status"] == "refunded"
    assert p["refunded_cents"] == 1059
    with pytest.raises(ApiError) as refused:
        app.create_refund({"payment_id": pid, "amount_cents": 1, "request_id": "req-one-more-1"})
    assert refused.value.status == 409
    assert refunded_cents(app, pid) == 1059
