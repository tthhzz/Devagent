# CSV parsing

Fix `parse_records(text)` using Python's standard `csv` module.

- The first row is the header and each later row becomes a dict.
- Correctly support quoted commas, escaped double quotes, CRLF and LF.
- Ignore completely blank rows.
- Empty input returns an empty list.
- If a data row has a different number of columns than the header, raise `ValueError`.
- Preserve the public function name.
