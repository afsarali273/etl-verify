# not_null: are required columns filled

Checklist name: `Required columns`. Each NULL is one finding. An empty string is not NULL.

## Without a file

Required columns:

```console
etl-verify check "Required columns" --target dbo.DimCustomer --key customer_id --columns customer_id segment
```

Source, before the load:

```console
etl-verify check "Required columns" --source stage.Customer --key customer_id --columns customer_id email
```

Every column except some:

```console
etl-verify check "Required columns" --target dbo.DimCustomer --key customer_id --columns "*" --set "exclude=middle_name,closed_at"
```

Only for some rows:

```console
etl-verify check "Required columns" --target dbo.DimCustomer --key customer_id --columns closed_at --where "status = 'Closed'" --set allow_empty=true
```

Accept up to 5 percent:

```console
etl-verify check "Required columns" --target dbo.DimCustomer --key customer_id --columns email --set max_percent=5
```

## Required columns in the target

```yaml
tests:
  - Required columns: [customer_id, segment]
```

## Check the source before loading

```yaml
tests:
  - Required columns: {table: source, columns: [customer_id, email]}
```

## Every column, with exceptions

```yaml
tests:
  - Required columns: {columns: ['*'], exclude: [middle_name, closed_at]}
```

## Columns that share a naming pattern

```yaml
tests:
  - Required columns: {title: No NULL surrogate keys, columns: ['*_sk']}
```

## Required only in some cases

```yaml
tests:
  - Required columns: {title: Closed accounts have a close date, columns: [closed_at], where: "status = 'Closed'", allow_empty: true}
```

`allow_empty` lets the check pass when no account is closed.

## Must be NULL in some cases

```yaml
tests:
  - Custom SQL:
      title: Open accounts must not have a close date
      query: SELECT customer_id, closed_at FROM dbo.DimCustomer WHERE status = 'Open' AND closed_at IS NOT NULL
      key: [customer_id]
```

## Blank strings count as missing

```yaml
tests:
  - Custom SQL:
      title: Blank names
      query: SELECT customer_id FROM dbo.DimCustomer WHERE NULLIF(LTRIM(RTRIM(customer_name)), '') IS NULL
      key: [customer_id]
```

## At least one contact method

```yaml
tests:
  - Custom SQL:
      title: No email and no phone
      query: SELECT customer_id FROM dbo.DimCustomer WHERE COALESCE(email, phone) IS NULL
      key: [customer_id]
```

## Allow a small percentage of NULLs

```yaml
tests:
  - Required columns: {columns: [email], max_percent: 5}
```

## The load turned values into NULL

```yaml
tests:
  - Custom SQL:
      title: Source had a value, target is NULL
      query: |
        SELECT s.customer_id, s.birth_date AS source_value
        FROM stage.Customer s JOIN dbo.DimCustomer t ON t.customer_id = s.customer_id
        WHERE s.birth_date IS NOT NULL AND t.birth_date IS NULL
      key: [customer_id]
```
