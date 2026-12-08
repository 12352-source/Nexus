"""
Order and customer storage.

MemoryStore is used by tests; DynamoStore is used in AWS (one table, partition key "pk"):
    ORDER#<stripe event id>   one item per payment event (the unique key is what makes webhook retries harmless)
    CUST#<LICENSEE>           the customer's current expiry and contact email
No card or bank data is ever stored here (we never receive it).
"""
from datetime import date, datetime, timezone
from typing import Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MemoryStore:
    def __init__(self):
        self.orders = {}
        self.customers = {}

    def get_order(self, event_id):
        o = self.orders.get(event_id)
        return dict(o) if o else None

    def create_order(self, order) -> bool:
        """True if created, False if an order for this event already exists."""
        if order["event_id"] in self.orders:
            return False
        self.orders[order["event_id"]] = dict(order, created_at=_now())
        return True

    def mark_issued(self, event_id, key):
        self.orders[event_id].update(status="issued", key=key, issued_at=_now())

    def mark_emailed(self, event_id):
        self.orders[event_id].update(status="emailed", emailed_at=_now())

    def get_customer(self, licensee):
        c = self.customers.get(licensee)
        return dict(c) if c else None

    def upsert_customer(self, licensee, expiry: date, edition, email):
        cur = self.customers.get(licensee, {})
        newest = max(filter(None, [cur.get("current_expiry"), expiry.isoformat()]))
        self.customers[licensee] = dict(cur, licensee=licensee, current_expiry=newest, edition=edition,
                                        email=email or cur.get("email"), updated_at=_now())


class DynamoStore:
    def __init__(self, table_name: str, table=None):
        if table is None:
            import boto3
            table = boto3.resource("dynamodb").Table(table_name)
        self.table = table

    @staticmethod
    def _clean(item):
        if not item:
            return None
        out = dict(item)
        for k, v in list(out.items()):
            if hasattr(v, "as_tuple"):  # Decimal -> int
                out[k] = int(v)
        return out

    def get_order(self, event_id):
        return self._clean(self.table.get_item(Key={"pk": f"ORDER#{event_id}"}, ConsistentRead=True).get("Item"))

    def create_order(self, order) -> bool:
        item = {k: v for k, v in dict(order, created_at=_now()).items() if v is not None}
        item["pk"] = f"ORDER#{order['event_id']}"
        try:
            self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")
            return True
        except Exception as e:  # botocore.exceptions.ClientError (checked by code so botocore need not be imported here)
            if getattr(e, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False
            raise

    def mark_issued(self, event_id, key):
        self.table.update_item(
            Key={"pk": f"ORDER#{event_id}"},
            UpdateExpression="SET #s = :s, #k = :k, issued_at = :t",
            ExpressionAttributeNames={"#s": "status", "#k": "key"},
            ExpressionAttributeValues={":s": "issued", ":k": key, ":t": _now()})

    def mark_emailed(self, event_id):
        self.table.update_item(
            Key={"pk": f"ORDER#{event_id}"},
            UpdateExpression="SET #s = :s, emailed_at = :t",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":s": "emailed", ":t": _now()})

    def get_customer(self, licensee):
        return self._clean(self.table.get_item(Key={"pk": f"CUST#{licensee}"}, ConsistentRead=True).get("Item"))

    def upsert_customer(self, licensee, expiry: date, edition, email):
        cur = self.get_customer(licensee) or {}
        newest = max(filter(None, [cur.get("current_expiry"), expiry.isoformat()]))
        item = {"pk": f"CUST#{licensee}", "licensee": licensee, "current_expiry": newest, "edition": edition,
                "updated_at": _now()}
        email = email or cur.get("email")
        if email:
            item["email"] = email
        self.table.put_item(Item=item)
