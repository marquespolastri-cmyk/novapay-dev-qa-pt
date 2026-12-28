"""Where NovaPay keeps its data.

DynamoStore: the real thing in AWS (four DynamoDB tables + the receipts bucket + the EventBridge bus).
MemoryStore: a copy in memory for `novapay dev` and the tests (nothing leaves your computer).
"""
import json
import os
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

TABLES = ("payments", "refunds", "payouts", "ledger")
MERCHANT_ID = "bean-and-bloom"


def _cutoff(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _plain(v):
    if isinstance(v, list):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    return v


class MemoryStore:
    def __init__(self):
        self.data = {t: {} for t in TABLES}
        self.receipts = {}
        self.events = []
        self._lock = threading.Lock()

    def put(self, table, item):
        item.setdefault("merchant_id", MERCHANT_ID)
        self.data[table][item["id"]] = json.loads(json.dumps(item))

    def put_new(self, table, item):
        """Saves the item only if its id is new. Returns True if saved, False if the id was already there."""
        with self._lock:
            if item["id"] in self.data[table]:
                return False
            item.setdefault("merchant_id", MERCHANT_ID)
            self.data[table][item["id"]] = json.loads(json.dumps(item))
            return True

    def add_refunded(self, payment_id, amount_cents, payment_amount_cents):
        """Adds amount_cents to the payment's refunded_cents, but only if it stays <= what was paid.

        Check and add happen under one lock, so two refunds at once can never pass together.
        Returns the new refunded_cents (whole cents), or None if it would go over.
        """
        with self._lock:
            p = self.data["payments"][payment_id]
            limit = p["amount_cents"] - amount_cents
            if p.get("refunded_cents", 0) > limit:
                return None
            p["refunded_cents"] = p.get("refunded_cents", 0) + amount_cents
            if p["refunded_cents"] == p["amount_cents"]:
                p["status"] = "refunded"
            return p["refunded_cents"]

    def update_fields(self, table, key, fields):
        """Changes only these fields of one item."""
        with self._lock:
            self.data[table][key].update(json.loads(json.dumps(fields)))

    def get(self, table, key):
        v = self.data[table].get(key)
        return json.loads(json.dumps(v)) if v else None

    def recent(self, table, days=7):
        c = _cutoff(days)
        return [json.loads(json.dumps(v)) for v in self.data[table].values() if v["created_at"] >= c]

    def receipt_url(self, rid):
        return f"/local-receipts/{rid}.html"

    def put_receipt(self, rid, html):
        self.receipts[rid] = html

    def emit(self, detail_type, detail):
        self.events.append({"detail-type": detail_type, "detail": detail})

    def clear(self):
        self.__init__()


class DynamoStore:
    def __init__(self):
        import boto3
        self.prefix = os.environ.get("TABLE_PREFIX", "novapay-")
        self.ddb = boto3.resource("dynamodb")
        from botocore.config import Config
        self.s3 = boto3.client("s3", config=Config(max_pool_connections=32))
        self.events = boto3.client("events")
        self.bucket = os.environ.get("RECEIPTS_BUCKET", "")
        self.bus = os.environ.get("EVENT_BUS", "novapay")
        self._t = {}

    def table(self, name):
        if name not in self._t:
            self._t[name] = self.ddb.Table(self.prefix + name)
        return self._t[name]

    def put(self, table, item):
        item.setdefault("merchant_id", MERCHANT_ID)
        self.table(table).put_item(Item=item)

    def put_new(self, table, item):
        """Saves the item only if its id is new. Returns True if saved, False if the id was already there."""
        from botocore.exceptions import ClientError
        item.setdefault("merchant_id", MERCHANT_ID)
        try:
            self.table(table).put_item(Item=item, ConditionExpression="attribute_not_exists(id)")
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise
        return True

    def add_refunded(self, payment_id, amount_cents, payment_amount_cents):
        """Adds amount_cents to the payment's refunded_cents in one conditional update.

        DynamoDB checks "refunded_cents <= paid - amount" and adds in the same step, so two refunds
        at once can never go over what was paid. Returns the new refunded_cents, or None if it would go over.
        """
        from botocore.exceptions import ClientError
        limit = int(payment_amount_cents) - int(amount_cents)
        if limit < 0:  # more than was paid: refused even when refunded_cents is still missing
            return None
        try:
            r = self.table("payments").update_item(
                Key={"id": payment_id},
                UpdateExpression="SET refunded_cents = if_not_exists(refunded_cents, :zero) + :v",
                ConditionExpression="attribute_not_exists(refunded_cents) OR refunded_cents <= :limit",
                ExpressionAttributeValues={":zero": 0, ":v": int(amount_cents), ":limit": limit},
                ReturnValues="UPDATED_NEW")
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return None
            raise
        new_refunded = int(r["Attributes"]["refunded_cents"])
        if new_refunded == int(payment_amount_cents):
            self.table("payments").update_item(
                Key={"id": payment_id}, UpdateExpression="SET #s = :refunded",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":refunded": "refunded"})
        return new_refunded

    def update_fields(self, table, key, fields):
        """Changes only these fields of one item."""
        names = {f"#f{i}": k for i, k in enumerate(fields)}
        values = {f":v{i}": v for i, v in enumerate(fields.values())}
        sets = ", ".join(f"#f{i} = :v{i}" for i in range(len(fields)))
        self.table(table).update_item(Key={"id": key}, UpdateExpression="SET " + sets,
                                      ExpressionAttributeNames=names, ExpressionAttributeValues=values)

    def get(self, table, key):
        r = self.table(table).get_item(Key={"id": key})
        return _plain(r["Item"]) if "Item" in r else None

    def recent(self, table, days=7):
        from boto3.dynamodb.conditions import Key
        out, kw = [], {
            "IndexName": "by_merchant",
            "KeyConditionExpression": Key("merchant_id").eq(MERCHANT_ID) & Key("created_at").gte(_cutoff(days)),
        }
        while True:
            r = self.table(table).query(**kw)
            out.extend(_plain(i) for i in r.get("Items", []))
            if "LastEvaluatedKey" not in r:
                return out
            kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]

    def receipt_url(self, rid):
        return f"https://{self.bucket}.s3.amazonaws.com/receipts/{rid}.html"

    def put_receipt(self, rid, html):
        if self.bucket:
            self.s3.put_object(Bucket=self.bucket, Key=f"receipts/{rid}.html", Body=html.encode(),
                               ContentType="text/html; charset=utf-8")

    def emit(self, detail_type, detail):
        try:
            self.events.put_events(Entries=[{"Source": "novapay.api", "DetailType": detail_type,
                                             "Detail": json.dumps(detail), "EventBusName": self.bus}])
        except Exception as e:  # events are best effort: a payment never fails because of them
            print(json.dumps({"warn": "event_not_sent", "error": str(e)}))


_MEMORY = None


def from_env():
    global _MEMORY
    if os.environ.get("NOVAPAY_STORE", "dynamodb") == "memory":
        if _MEMORY is None:
            _MEMORY = MemoryStore()
        return _MEMORY
    return DynamoStore()
