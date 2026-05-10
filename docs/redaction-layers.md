# Redaction Layers

NOPHI uses a defense-in-depth strategy consisting of three distinct redaction layers. Each layer targets a different type of PHI exposure.

---

## Layer 1: Rule-Based (Structural)

**File**: `app/redaction/layer1.py`

This layer is the most precise and uses the **Metadata Governance** defined in the Governance DB.

- **Mechanism**: It uses the column origins resolved by `sqlglot` during the parsing phase.
- **Matching**: 
    - **Exact Match**: If the origin of a column is known (e.g., `table="patients", column="ssn"`), it checks for a `RedactionRule` matching that specific pair.
    - **Fuzzy Match**: If the origin is ambiguous (e.g., from a function like `UPPER(col)` or a complex `UNION`), it falls back to matching against the output column name only.
- **Action**: Entire columns are replaced with `[REDACTED]` if a rule matches.

---

## Layer 2: Regex-Based (Patterned)

**File**: `app/redaction/layer2.py`

Layer 2 performs a high-speed scan over all string values in the result set to catch PHI that might not be covered by structural rules.

- **Patterns Detected**:
    - **SSN**: Matches standard Social Security Number formats (Dashed, Dotted, or Space-separated).
    - **Financial**: Credit card numbers (Visa, Mastercard, Amex, Discover).
    - **Contact**: US Phone numbers and Email addresses.
    - **Dates**: Common date formats (MM/DD/YYYY, YYYY-MM-DD) which are often considered PHI in healthcare context (DOBs).
- **Action**: Matches are replaced in-place within the string (e.g., `"Contact: 555-0199"` becomes `"Contact: [REDACTED]"`).

---

## Layer 3: ML-Based (Contextual)

**File**: `app/redaction/layer3.py`

The final layer uses a local Machine Learning model to catch complex PHI that escaped the previous two layers, such as names in free-text notes or non-patterned addresses.

- **Model**: `openai/privacy-filter` (or equivalent token classifier).
- **Technology**: Built using the `transformers` library and runs locally on the NOPHI server (no data is sent to an external ML API).
- **Capabilities**:
    - Identifies **PERSON**, **LOCATION**, **ORGANIZATION**, and **GPE** (Geopolitical Entities) entities.
    - Context-aware: Understands that "John Doe" is a name even without a preceding "Name:" label.
- **Action**: Detected tokens are replaced with their entity type (e.g., `[PERSON]`).

---

## Redaction Breakdown

When NOPHI returns results, it includes a summary of what was redacted and by which layer:

```json
{
  "rows": [...],
  "redaction_summary": {
    "redacted_count": 5,
    "redacted_by": {
        "l1_rules": 2,
        "l2_regex": 2,
        "l3_model": 1
    }
  }
}
```
This allows developers to see exactly why certain pieces of information were hidden.
