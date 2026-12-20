# scd1: was the target overwritten with the latest values

Checklist name: `Latest values overwritten`. One target row per business key, equal to the source in the named columns. There is no history.

## Without a file

Full source:

```console
etl-verify check "Latest values overwritten" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment email
```

Incremental source:

```console
etl-verify check "Latest values overwritten" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment email --set ignore_target_only=true
```

One batch:

```console
etl-verify check "Latest values overwritten" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment --set ignore_target_only=true --set "inputs.source.where=batch_id = 42"
```

Source without its deleted rows:

```console
etl-verify check "Latest values overwritten" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment --set ignore_target_only=true --set "inputs.source.where=change_type <> 'D'"
```

Quiet day with no changes:

```console
etl-verify check "Latest values overwritten" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns segment --set ignore_target_only=true --set allow_empty=true
```

SCD1 column in an SCD2 table:

```console
etl-verify check "Latest values overwritten" --source stage.Customer --target dbo.DimCustomer --key customer_id --columns email --set "inputs.target.where=is_current = 1"
```

## Full source

```yaml
tests:
  - Latest values overwritten: [segment, email, phone]
  - No duplicates
```

## Incremental source with only new and changed rows

```yaml
tests:
  - Latest values overwritten: {columns: [segment, email], ignore_target_only: true}
```

## Incremental day with no changes

```yaml
tests:
  - Latest values overwritten: {columns: [segment], ignore_target_only: true, allow_empty: true}
```

## One batch

```yaml
parameters: {batch: 1}
tests:
  - Latest values overwritten:
      columns: [segment, email]
      ignore_target_only: true
      inputs:
        source: {where: 'batch_id = ?', params: [{param: batch}]}
```

## Source has several changes per key and the last one wins

```yaml
tests:
  - Latest values overwritten:
      columns: [segment]
      ignore_target_only: true
      inputs:
        source:
          query: |
            SELECT customer_id, segment FROM (
              SELECT customer_id, segment, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY changed_at DESC) AS position
              FROM stage.CustomerChange) ranked
            WHERE position = 1
```

## Source marks deletes

```yaml
tests:
  - Latest values overwritten:
      title: Active rows are up to date
      columns: [segment]
      ignore_target_only: true
      inputs:
        source: {where: "change_type <> 'D'"}
  - Custom SQL:
      title: Deleted at source but still active
      query: |
        SELECT s.customer_id FROM stage.Customer s
        JOIN dbo.DimCustomer t ON t.customer_id = s.customer_id
        WHERE s.change_type = 'D' AND t.is_deleted = 0
      key: [customer_id]
```

## SCD1 columns inside an SCD2 table

An SCD1 column is normally overwritten on **every** version, not only the current one.

```yaml
tests:
  - Latest values overwritten:
      columns: [email]
      inputs:
        target: {where: 'is_current = 1'}
  - Custom SQL:
      title: Email differs between versions
      query: |
        SELECT customer_id FROM dbo.DimCustomerHistory
        GROUP BY customer_id HAVING COUNT_BIG(DISTINCT COALESCE(email, '')) > 1
      key: [customer_id]
```

## Update time changed although the data did not

Needs a copy of the target taken before the load.

```yaml
tests:
  - Custom SQL:
      title: Rows updated without a change
      query: |
        SELECT t.customer_id FROM dbo.DimCustomer t
        JOIN audit.DimCustomer_Before b ON b.customer_id = t.customer_id
        WHERE t.updated_at <> b.updated_at
          AND EXISTS (SELECT t.segment, t.email INTERSECT SELECT b.segment, b.email)
      key: [customer_id]
```

## Type 3: previous value is kept in a column

```yaml
tests:
  - Custom SQL:
      title: Previous segment was not kept
      query: |
        SELECT t.customer_id, b.segment AS old_segment, t.previous_segment
        FROM dbo.DimCustomer t JOIN audit.DimCustomer_Before b ON b.customer_id = t.customer_id
        WHERE t.segment <> b.segment AND COALESCE(t.previous_segment, '') <> b.segment
      key: [customer_id]
```
