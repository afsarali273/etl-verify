"""Synthetic, intentionally imperfect customer load for the offline CLI demo."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal


class Demo:
    def __init__(self):
        stamp = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        self.data = {"incoming": [
            dict(customer_id=i, segment=seg, region=region, loaded_at=stamp, balance=Decimal(bal))
            for i, seg, region, bal in [(11, "Retail", "GB", "12.30"), (12, "Business", "SG", "54.00"),
                                        (13, "Retail", "US", "44.90"), (14, "Retail", "AU", "17.34")]]}
        target = [dict(r) for r in self.data["incoming"][:3]]
        target[0].update(balance=Decimal("-2.30"), region="US")
        target[1].update(segment="Wholesale")
        target.append(dict(target[2], customer_id=15))
        self.data["exceptions"] = []
        self.data.update(dimension=target, original=[dict(r) for r in self.data["incoming"][:2]],
                         history=[dict(customer_id=11, valid_from="2025-01-01", valid_to="2025-04-02", is_current=False),
                                  dict(customer_id=11, valid_from="2025-04-01", valid_to=None, is_current=True)])

    def rows(self, table, columns):
        return ({k: row[k] for k in columns} for row in self.data[table])

    def count(self, table):
        return len(self.data[table])

    def ping(self, name):
        return "Warehouse (demo)"

    def schema(self, table):
        types = {"customer_id": "int", "segment": "nvarchar", "balance": "decimal", "region": "nvarchar",
                 "loaded_at": "datetime2"}
        result = {}
        for ordinal, (name, typ) in enumerate(types.items(), 1):
            result[name] = dict(type=typ, ordinal=ordinal, nullable=False, max_length=40 if typ == "nvarchar" else 8,
                                precision=18 if typ == "decimal" else 0, scale=2 if typ == "decimal" else 0)
        if table == "dimension":
            result["segment"]["max_length"] = 60
        return result

    def objects(self, table):
        return {"index [IX_Customer_Segment]": {"type_desc": "NONCLUSTERED", "is_unique": False}}

    def health(self, table, kind):
        if kind == "constraint_health":
            return [dict(name="CK_DimCustomer_Balance", disabled=False, untrusted=True)]
        return []
