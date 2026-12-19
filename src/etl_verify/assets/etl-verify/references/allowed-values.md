# allowed_values: is a code from the agreed list

Checklist name: `Allowed values`. Comparison is exact, including case and trailing spaces. NULL is ignored, so add [not_null](not-null.md) when it is not allowed.

## Without a file

Codes:

```console
etl-verify check "Allowed values" --target dbo.DimCustomer --key customer_id --set column=status --set "values=Active,Closed"
```

Numbers:

```console
etl-verify check "Allowed values" --target dbo.DimCustomer --key customer_id --set column=is_deleted --set "values=0,1"
```

Yes and No:

```console
etl-verify check "Allowed values" --target dbo.DimCustomer --key customer_id --set column=is_subscribed --set "values=Yes,No"
```

Leading zeros are kept:

```console
etl-verify check "Allowed values" --target dbo.DimCustomer --key customer_id --set column=branch_code --set "values=001,002,010"
```

Source, before the load:

```console
etl-verify check "Allowed values" --source stage.Orders --key order_id --set column=currency --set "values=SGD,USD,EUR"
```

Only for some rows:

```console
etl-verify check "Allowed values" --target dbo.DimCustomer --key customer_id --set column=risk_grade --set "values=A,B,C" --where "segment = 'Retail'" --set allow_empty=true
```

## Status codes

```yaml
tests:
  - Allowed values: {column: status, values: [Active, Closed, Pending]}
```

## Codes that must also be present

```yaml
tests:
  - Required columns: [status]
  - Allowed values: {column: status, values: [Active, Closed]}
```

## Yes/No codes

Quote `'Yes'`, `'No'`, `'On'` and `'Off'`. YAML reads them as true or false otherwise.

```yaml
tests:
  - Allowed values: {column: is_subscribed, values: ['Yes', 'No']}
```

## Numbers and bit flags

```yaml
tests:
  - Allowed values: {column: priority, values: [1, 2, 3]}
  - Allowed values: {title: Deleted flag is set, column: is_deleted, values: [0, 1]}
```

## Codes with leading zeros

```yaml
tests:
  - Allowed values: {column: branch_code, values: ['001', '002', '010']}
```

## Check the source before loading

```yaml
tests:
  - Allowed values: {table: source, column: currency, values: [SGD, USD, EUR]}
```

## A value allowed only for some rows

```yaml
tests:
  - Allowed values: {title: Retail risk grades, column: risk_grade, values: [A, B, C], where: "segment = 'Retail'", allow_empty: true}
```

## Padded char column

```yaml
tests:
  - Allowed values:
      column: status
      values: [A, C]
      inputs:
        table: {query: 'SELECT customer_id, RTRIM(status) AS status FROM dbo.DimCustomer'}
```

## The list lives in a lookup table

Use [reference](reference.md), or SQL on the same server:

```yaml
tests:
  - Custom SQL:
      title: Country codes missing from the lookup
      query: |
        SELECT DISTINCT c.country_code FROM dbo.DimCustomer c
        WHERE c.country_code IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM ref.Country r WHERE r.country_code = c.country_code)
      key: [country_code]
```

## Source codes were mapped correctly

```yaml
tests:
  - Custom SQL:
      title: Gender codes mapped wrongly
      query: |
        SELECT s.customer_id, s.gender_code, t.gender
        FROM stage.Customer s JOIN dbo.DimCustomer t ON t.customer_id = s.customer_id
        WHERE t.gender <> CASE s.gender_code WHEN 'M' THEN 'Male' WHEN 'F' THEN 'Female' ELSE 'Unknown' END
      key: [customer_id]
```

## Invalid status change

```yaml
tests:
  - Custom SQL:
      title: Closed accounts that reopened
      query: |
        WITH changes AS (
          SELECT customer_id, valid_from, status,
                 LAG(status) OVER (PARTITION BY customer_id ORDER BY valid_from) AS previous_status
          FROM dbo.DimCustomerHistory)
        SELECT customer_id, valid_from, previous_status, status FROM changes
        WHERE previous_status = 'Closed' AND status <> 'Closed'
      key: [customer_id, valid_from]
```
