# reference: does every key exist in the other table

Checklist name: `Source keys in target`. Each distinct source key missing from the target is one finding. NULL source keys are ignored. Here `source` is the child and `target` is the parent.

## Without a file

Orphan facts:

```console
etl-verify check "Source keys in target" --source dbo.FactOrder --target dbo.DimCustomer --key customer_sk
```

Every staged customer was loaded:

```console
etl-verify check "Source keys in target" --source stage.Customer --target dbo.DimCustomer --key customer_id
```

Composite key:

```console
etl-verify check "Source keys in target" --source dbo.FactLedger --target dbo.DimAccount --key company_id account_code
```

Parent must be active:

```console
etl-verify check "Source keys in target" --source dbo.FactOrder --target dbo.DimCustomer --key customer_id --set "inputs.target.where=status = 'Active'"
```

Padded or differently cased keys:

```console
etl-verify check "Source keys in target" --source stage.Ledger --target dbo.DimAccount --key account_code --set match.account_code.trim=trailing --set match.account_code.ignore_case=true
```

Target keys that left the source:

```console
etl-verify check "Source keys in target" --source dbo.DimCustomer --target stage.Customer --key customer_id
```

## Every staged customer exists in the dimension

```yaml
tests:
  - Source keys in target
```

## Orphan facts

```yaml
tables:
  orders: {connection: warehouse, schema: dbo, name: FactOrder}
  customers: {connection: warehouse, schema: dbo, name: DimCustomer}
checks:
  orphan_orders: {kind: reference, source: orders, target: customers, key: [customer_sk]}
```

## One fact against several dimensions

```yaml
tables:
  orders: {connection: warehouse, schema: dbo, name: FactOrder}
  customers: {connection: warehouse, schema: dbo, name: DimCustomer}
  products: {connection: warehouse, schema: dbo, name: DimProduct}
  dates: {connection: warehouse, schema: dbo, name: DimDate}
checks:
  order_customer: {kind: reference, source: orders, target: customers, key: [customer_sk]}
  order_product: {kind: reference, source: orders, target: products, key: [product_sk]}
  order_date: {kind: reference, source: orders, target: dates, key: [date_key]}
```

## Key names differ

```yaml
tables:
  orders: {connection: warehouse, schema: dbo, name: FactOrder, aliases: {customer: buyer_customer_id}}
  customers: {connection: warehouse, schema: dbo, name: DimCustomer, aliases: {customer: customer_id}}
checks:
  known_buyer: {kind: reference, source: orders, target: customers, key: [customer]}
```

## Composite key

```yaml
tests:
  - Source keys in target: {key: [company_id, account_code]}
```

## Parent must be active

```yaml
tests:
  - Source keys in target:
      title: Customers exist and are active
      inputs:
        target: {where: "status = 'Active'"}
```

## Padded or differently cased keys

```yaml
tests:
  - Source keys in target: {key: account_code, match: {account_code: {trim: trailing, ignore_case: true}}}
```

## NULL foreign keys are not allowed

```yaml
tests:
  - Source keys in target: {key: customer_id}
  - No null values: {table: source, columns: [customer_id]}
```

## Deletes: keys in the target that left the source

```yaml
checks:
  deleted_at_source: {kind: reference, source: target, target: source, key: [customer_id]}
```

## Parent without children

```yaml
tests:
  - Custom SQL:
      title: Order headers without lines
      query: |
        SELECT h.order_id FROM dbo.OrderHeader h
        WHERE NOT EXISTS (SELECT 1 FROM dbo.OrderLine l WHERE l.order_id = h.order_id)
      key: [order_id]
```

## Too many facts use the "unknown" member

```yaml
tests:
  - Custom SQL:
      title: More than 1 percent of orders have an unknown customer
      query: |
        SELECT COUNT_BIG(*) AS row_total, SUM(CASE WHEN customer_sk = -1 THEN 1 ELSE 0 END) AS unknown_rows
        FROM dbo.FactOrder
        HAVING SUM(CASE WHEN customer_sk = -1 THEN 1 ELSE 0 END) > COUNT_BIG(*) * ?
      params: [0.01]
```

## Parent and child hierarchy

```yaml
tests:
  - Custom SQL:
      title: Managers that do not exist
      query: |
        SELECT e.employee_id, e.manager_id FROM dbo.DimEmployee e
        WHERE e.manager_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM dbo.DimEmployee m WHERE m.employee_id = e.manager_id)
      key: [employee_id]
```
