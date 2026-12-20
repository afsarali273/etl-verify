# unique: are there duplicates

Checklist name: `No duplicates`. Without settings it uses the file's `key`. Each repeated value is one finding with its count. Two NULLs count as a duplicate.

## Without a file

Business key:

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id
```

Composite key:

```console
etl-verify check "No duplicates" --target dbo.FactInvoice --key company_id invoice_no
```

One current row in SCD2:

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id --where "is_current = 1"
```

Source, before the load:

```console
etl-verify check "No duplicates" --source stage.Customer --key customer_id
```

Surrogate key:

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --columns customer_sk
```

Unique when present:

```console
etl-verify check "No duplicates" --target dbo.DimCustomer --key customer_id --columns tax_number --where "tax_number IS NOT NULL" --set allow_empty=true
```

Same file line loaded twice:

```console
etl-verify check "No duplicates" --target stage.Orders --columns source_file line_number
```

## Business key of the target

```yaml
tests:
  - No duplicates
```

## Composite key

```yaml
tests:
  - No duplicates: [company_id, invoice_no, line_no]
```

## Duplicates in the source before loading

```yaml
tests:
  - No duplicates: {table: source, columns: [customer_id]}
```

## Surrogate key

```yaml
tests:
  - No duplicates: {title: Surrogate key is unique, columns: [customer_sk]}
```

## One current row per business key in SCD2

```yaml
tests:
  - No duplicates: {title: One current row per customer, columns: [customer_id], where: 'is_current = 1'}
```

## One version per start date in SCD2

```yaml
tests:
  - No duplicates: {title: One version per start, columns: [customer_id, valid_from]}
```

## Entire row repeated

```yaml
tests:
  - No duplicates: {title: No fully duplicated rows, columns: ['*'], exclude: [row_id, loaded_at]}
```

## Unique when present

```yaml
tests:
  - No duplicates: {title: Tax numbers are unique, columns: [tax_number], where: 'tax_number IS NOT NULL', allow_empty: true}
```

## Same file loaded twice

```yaml
tests:
  - No duplicates: {title: Each file line loaded once, columns: [source_file, line_number]}
```

## Duplicates that differ only by case or spaces

```yaml
tests:
  - Custom SQL:
      title: Emails that differ only by case or spaces
      query: |
        SELECT LOWER(LTRIM(RTRIM(email))) AS email_key, COUNT_BIG(*) AS copies
        FROM dbo.DimCustomer WHERE email IS NOT NULL
        GROUP BY LOWER(LTRIM(RTRIM(email))) HAVING COUNT_BIG(*) > 1
      key: [email_key]
```

## Possible duplicate people under different keys

```yaml
tests:
  - Custom SQL:
      title: Same name and birth date, different customer
      query: |
        SELECT full_name, birth_date, COUNT_BIG(DISTINCT customer_id) AS customers
        FROM dbo.DimCustomer WHERE birth_date IS NOT NULL
        GROUP BY full_name, birth_date HAVING COUNT_BIG(DISTINCT customer_id) > 1
      key: [full_name, birth_date]
```
