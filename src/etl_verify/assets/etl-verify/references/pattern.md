# pattern: does text have the right format

Checklist name: `Column pattern`. Uses a Python regular expression that must match the **whole** value. NULL is ignored. Put the expression in single quotes. A non-text column, such as `int`, always fails, so convert it in a query.

## Without a file

Country code:

```console
etl-verify check "Column pattern" --target dbo.DimCustomer --key customer_id --set column=country_code --set "regex=[A-Z]{2}"
```

Email shape:

```console
etl-verify check "Column pattern" --target dbo.DimCustomer --key customer_id --set column=email --set "regex=[^@\s]+@[^@\s]+\.[^@\s]+"
```

Prefix and digits:

```console
etl-verify check "Column pattern" --target dbo.DimCustomer --key customer_id --set column=customer_code --set "regex=CUST-\d{6}"
```

No outer spaces:

```console
etl-verify check "Column pattern" --target dbo.DimCustomer --key customer_id --set column=customer_name --set "regex=\S(.*\S)?"
```

Postal code of one country:

```console
etl-verify check "Column pattern" --target dbo.DimCustomer --key customer_id --set column=postal_code --set "regex=\d{6}" --where "country_code = 'SG'" --set allow_empty=true
```

## Email shape

```yaml
tests:
  - Column pattern: {column: email, regex: '[^@\s]+@[^@\s]+\.[^@\s]+'}
```

## Country and currency codes

```yaml
tests:
  - Column pattern: {column: country_code, regex: '[A-Z]{2}'}
  - Column pattern: {title: Currency code, column: currency, regex: '[A-Z]{3}'}
```

## Fixed prefix and digits

```yaml
tests:
  - Column pattern: {column: customer_code, regex: 'CUST-\d{6}'}
```

## Phone number in international format

```yaml
tests:
  - Column pattern: {column: phone, regex: '\+[1-9]\d{7,14}'}
```

## Postal code per country

```yaml
tests:
  - Column pattern: {title: Singapore postal code, column: postal_code, regex: '\d{6}', where: "country_code = 'SG'", allow_empty: true}
  - Column pattern: {title: US ZIP code, column: postal_code, regex: '\d{5}(-\d{4})?', where: "country_code = 'US'", allow_empty: true}
```

## Dates stored as text

```yaml
tests:
  - Column pattern: {title: File dates are YYYY-MM-DD, table: source, column: order_date_text, regex: '\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])'}
  - Custom SQL:
      title: Text dates that do not exist
      query: SELECT order_id, order_date_text FROM stage.Orders WHERE order_date_text IS NOT NULL AND TRY_CONVERT(date, order_date_text, 23) IS NULL
      key: [order_id]
```

## No leading or trailing spaces

```yaml
tests:
  - Column pattern: {title: Names are trimmed, column: customer_name, regex: '\S(.*\S)?'}
```

## No control characters or line breaks

```yaml
tests:
  - Column pattern: {title: No control characters, column: customer_name, regex: '[^\x00-\x1f]*'}
```

## Masked data in a test environment

```yaml
tests:
  - Column pattern: {title: Emails are masked, column: email, regex: '.*@example\.(com|test)'}
  - Column pattern: {title: Only the last four digits are visible, column: card_number, regex: '\*+\d{4}'}
```

## A numeric column with a fixed length

```yaml
tests:
  - Column pattern:
      column: account_no
      regex: '\d{10}'
      inputs:
        table: {query: 'SELECT customer_id, CONVERT(varchar(20), account_no) AS account_no FROM dbo.DimCustomer'}
```

## Truncated text

```yaml
tests:
  - Custom SQL:
      title: Text was cut during the load
      query: |
        SELECT s.customer_id, LEN(s.address) AS source_length, LEN(t.address) AS target_length
        FROM stage.Customer s JOIN dbo.DimCustomer t ON t.customer_id = s.customer_id
        WHERE LEN(t.address) < LEN(s.address)
      key: [customer_id]
```

## Characters lost in conversion

```yaml
tests:
  - Custom SQL:
      title: Unicode characters became question marks
      query: |
        SELECT s.customer_id, s.customer_name AS source_name, t.customer_name AS target_name
        FROM stage.Customer s JOIN dbo.DimCustomer t ON t.customer_id = s.customer_id
        WHERE CHARINDEX('?', t.customer_name) > 0 AND CHARINDEX('?', s.customer_name) = 0
      key: [customer_id]
```
