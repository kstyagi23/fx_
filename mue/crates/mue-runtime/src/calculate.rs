use crate::{Tool, ToolContext, ToolFuture};
use mue_core::{Error, Result, ToolDefinition, ToolOutput};
use num_bigint::BigInt;
use num_rational::BigRational;
use num_traits::{One, Signed, ToPrimitive, Zero};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet, btree_map::Entry},
    io::Read,
    str::FromStr,
};

mod formula;

pub(crate) enum Calculate {
    Full,
    Compact,
    CompactRows,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    expression: Option<Value>,
    #[serde(default)]
    expressions: BTreeMap<String, Value>,
    #[serde(default)]
    data: Value,
    path: Option<String>,
    #[serde(default)]
    filter: BTreeMap<String, Value>,
    unique_by: Option<String>,
}

impl Tool for Calculate {
    fn strict_json_arguments(&self) -> bool {
        true
    }

    fn definition(&self) -> ToolDefinition {
        let mut definition = if !matches!(self, Self::Full) {
            // Keep routine arithmetic prompts small. The expanded view is
            // useful when a task calls for selection or deduplication.
            let (description, formula) = if matches!(self, Self::CompactRows) {
                (
                    "Compute exact arithmetic, e.g. (12.5 + 3) * 4. For CSV or JSON use sum(column) and the given file path. Supports sum, mean, min, max, count, abs, round. No code.",
                    "Arithmetic only, e.g. round(sum(price) * 1.2, 2).",
                )
            } else {
                (
                    "Compute exact arithmetic, e.g. (12.5 + 3) * 4. For CSV use sum(column) and the given file path. Supports sum, mean, min, max, count, abs, round. No code.",
                    "Numbers, + - * /, parentheses or a function such as sum(price).",
                )
            };
            ToolDefinition {
                name: "calculate".into(),
                description: description.into(),
                input_schema: json!({"type":"object","properties":{
                    "expression":{"type":"string","description":formula},
                    "path":{"type":"string","description":"Workspace CSV or JSON file, only for data formulas."}
                },"required":["expression"],"additionalProperties":false}),
                idempotent: true,
                writes: false,
            }
        } else {
            ToolDefinition {
                name: "calculate".into(),
                description: "Read-only exact arithmetic. Use expression=\"(12.5 + 3) * 4\" or expression=\"sum(column)\" with the given CSV path. Also accepts a number/decimal string, array, {ref:'/JSON/pointer'} (* selects members), or {op:'add|sub|mul|div|sum|min|max|mean|count|round|abs|eq|lt|le|gt|ge',args:[expressions]}. round takes [value,decimal_places], halves away from zero. Comparisons return 1/0. Supply expression OR named expressions for a batch, plus optional data or workspace JSON/CSV path. Use strings for precise decimals. Returns exact fractions and decimal approximations.".into(),
                input_schema: json!({"type":"object","properties":{
                    "expression":{},"expressions":{"type":"object"},"data":{},"path":{"type":"string"}
                },"additionalProperties":false}),
                idempotent: true, writes: false,
            }
        };
        if matches!(self, Self::Compact) {
            return definition;
        }
        let properties = &mut definition.input_schema["properties"];
        properties["filter"] = json!({
            "type":"object","description":"Optional. Exact row conditions, e.g. {\"active\":true}. CSV values are strings.",
            "maxProperties":8,"additionalProperties":{"type":["string","number","boolean"]}
        });
        properties["unique_by"] = json!({
            "type":"string","description":"Optional key column. Count each key once after filtering. Conflicting rows fail."
        });
        definition
    }

    fn execute<'a>(
        &'a self,
        _id: &'a str,
        input: Value,
        context: &'a ToolContext,
    ) -> ToolFuture<'a> {
        Box::pin(async move {
            let args: Input = serde_json::from_value(input)
                .map_err(|e| Error::new("calculate_input", e.to_string()))?;
            if args.expression.is_some() == !args.expressions.is_empty()
                || args.expressions.len() > 64
            {
                return Err(Error::new(
                    "calculate_input",
                    "supply one expression or up to 64 named expressions",
                ));
            }
            let mut data = args.data;
            let mut source = Value::Null;
            if let Some(path) = args.path {
                if !data.is_null() {
                    return Err(Error::new("calculate_input", "choose data or path"));
                }
                let resolved = context.resolve(&path, false)?;
                let mut bytes = Vec::new();
                std::fs::File::open(&resolved)
                    .map_err(|e| crate::io_error("read calculator data", e))?
                    .take(1_048_577)
                    .read_to_end(&mut bytes)
                    .map_err(|e| crate::io_error("read calculator data", e))?;
                if bytes.len() > 1_048_576 {
                    return Err(Error::new("calculate_limit", "data exceeds 1 MiB"));
                }
                source = json!({"path":path,"sha256":crate::git::digest(&bytes)});
                let raw = bytes.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(&bytes);
                data = if resolved
                    .extension()
                    .is_some_and(|s| s.eq_ignore_ascii_case("csv"))
                {
                    csv_rows(raw)?
                } else {
                    checked_json(raw, "calculate_json")?
                };
            }
            let selection = if args.filter.is_empty() && args.unique_by.is_none() {
                None
            } else {
                Some(select_rows(
                    &mut data,
                    &args.filter,
                    args.unique_by.as_deref(),
                )?)
            };
            let mut fuel = 4096;
            let mut results = serde_json::Map::new();
            let expressions = if let Some(mut expression) = args.expression {
                // Parse only the explicit top-level argument. Source data, batch
                // expressions and pinned acceptance checks keep their old grammar.
                if let Value::String(text) = &expression
                    && number(&expression).is_err()
                {
                    expression = formula::parse(text, &data)?;
                }
                BTreeMap::from([("result".into(), expression)])
            } else {
                args.expressions
            };
            for (name, expression) in expressions {
                let values = evaluate(&expression, &data, &mut fuel, 0)?;
                let values: Vec<_> = values.iter().map(describe).collect();
                results.insert(
                    name,
                    if values.len() == 1 {
                        values[0].clone()
                    } else {
                        json!(values)
                    },
                );
            }
            let mut output = json!({"results":results,"source":source});
            if let Some(selection) = selection {
                output["selection"] = selection;
            }
            let content = output.to_string();
            if content.len() > context.max_output_bytes {
                return Err(Error::new(
                    "calculate_limit",
                    "result exceeds tool output bound; aggregate or select fewer values",
                ));
            }
            Ok(ToolOutput::success(content))
        })
    }
}

pub(crate) fn csv_rows(raw: &[u8]) -> Result<Value> {
    // A short input can expand many times when copying column names into
    // every record. Bound both the number of cells and the copied names.
    const MAX_CELLS: usize = 262_144;
    const MAX_NAMES: usize = 4 * 1024 * 1024;
    let mut reader = csv::Reader::from_reader(raw);
    let invalid = |e: csv::Error| Error::new("calculate_csv", e.to_string());
    let headers = reader.headers().map_err(invalid)?.clone();
    if headers.len() > MAX_CELLS {
        return Err(Error::new("calculate_limit", "too many CSV columns"));
    }
    if headers.iter().collect::<BTreeSet<_>>().len() != headers.len() {
        return Err(Error::new("calculate_csv", "duplicate CSV column name"));
    }
    let limit = 10_000
        .min(MAX_CELLS / headers.len().max(1))
        .min(MAX_NAMES / headers.as_slice().len().max(1));
    let mut rows = Vec::new();
    for row in reader.records() {
        if rows.len() == limit {
            return Err(Error::new(
                "calculate_limit",
                "CSV exceeds 10000 rows, 262144 cells or 4 MiB of expanded column names",
            ));
        }
        let row = row.map_err(invalid)?;
        rows.push(Value::Object(
            headers
                .iter()
                .zip(row.iter())
                .map(|(k, v)| (k.to_owned(), json!(v)))
                .collect(),
        ));
    }
    Ok(Value::Array(rows))
}

pub(crate) fn validate_selection(
    filter: &BTreeMap<String, Value>,
    unique_by: Option<&str>,
) -> Result<()> {
    let valid_key = |key: &str| !key.is_empty() && key.len() <= 256;
    if filter.len() > 8
        || filter.iter().any(|(name, value)| {
            !valid_key(name)
                || !matches!(value, Value::Bool(_) | Value::Number(_) | Value::String(_))
                || value.as_str().is_some_and(|s| s.len() > 1024)
        })
        || unique_by.is_some_and(|name| !valid_key(name))
    {
        return Err(Error::new(
            "calculate_filter",
            "use up to eight exact scalar fields and a nonempty key column",
        ));
    }
    Ok(())
}

/// A bounded row selection before arithmetic. Conditions compare literal
/// fields. Neither keys nor values are expressions or JSON pointers.
pub(crate) fn select_rows(
    data: &mut Value,
    filter: &BTreeMap<String, Value>,
    unique_by: Option<&str>,
) -> Result<Value> {
    validate_selection(filter, unique_by)?;
    let rows = data.as_array_mut().ok_or_else(|| {
        Error::new(
            "calculate_filter",
            r#"Set path to a CSV or JSON array file. Pass separate arguments, e.g. {"path":"items.json","expression":"sum(cost)","filter":{"active":true},"unique_by":"sku"}."#,
        )
    })?;
    let total = rows.len();
    if total > 10_000 {
        return Err(Error::new("calculate_limit", "too many rows"));
    }
    let mut matched = 0;
    let mut seen = BTreeMap::new();
    for row in std::mem::take(rows) {
        if !row.is_object() {
            return Err(Error::new("calculate_filter", "each row must be an object"));
        }
        let mut keep = true;
        for (field, expected) in filter {
            let value = row.get(field).ok_or_else(|| {
                if field == "unique_by" {
                    Error::new("calculate_filter",
                        r#"No column named unique_by. Put unique_by beside expression and path, outside filter. Example: {"path":"stock.csv","expression":"sum(qty)","unique_by":"lot"}."#)
                } else {
                    Error::new("calculate_filter", format!("missing filter field: {field}"))
                }
            })?;
            keep &= value == expected;
        }
        if !keep {
            continue;
        }
        matched += 1;
        if let Some(key) = unique_by {
            let cell = &row[key];
            if !(cell.is_i64()
                || cell.is_u64()
                || cell
                    .as_str()
                    .is_some_and(|s| !s.is_empty() && s.len() <= 1024))
            {
                return Err(Error::new(
                    "calculate_filter",
                    "unique_by needs a nonempty string or integer key on every selected row",
                ));
            }
            // Encoding keeps an integer distinct from its string spelling.
            match seen.entry(cell.to_string()) {
                Entry::Occupied(entry) => {
                    if rows[*entry.get()] != row {
                        return Err(Error::new(
                            "calculate_conflict",
                            "different rows share a unique_by key; inspect the source",
                        ));
                    }
                    continue;
                }
                Entry::Vacant(slot) => {
                    slot.insert(rows.len());
                }
            }
        }
        rows.push(row);
    }
    if rows.is_empty() {
        return Err(Error::new(
            "calculate_filter",
            "no rows matched; check field names and values. CSV uses strings. For JSON booleans use true or false without quotes. Omit filter to include all rows.",
        ));
    }
    Ok(json!({"total":total,"matched":matched,"used":rows.len()}))
}

fn spend(fuel: &mut usize) -> Result<()> {
    if *fuel == 0 {
        return Err(Error::new("calculate_limit", "operation budget exhausted"));
    }
    *fuel -= 1;
    Ok(())
}

fn bounded(value: BigRational) -> Result<BigRational> {
    if value.numer().bits() > 8192 || value.denom().bits() > 8192 {
        Err(Error::new(
            "calculate_limit",
            "intermediate exceeds 8192 bits",
        ))
    } else {
        Ok(value)
    }
}

fn number(value: &Value) -> Result<BigRational> {
    let text = match value {
        Value::Number(n) => n.to_string(),
        Value::String(s) if s.len() <= 2048 => s.trim().to_owned(),
        _ => {
            return Err(Error::new(
                "calculate_number",
                "expected a number or decimal string",
            ));
        }
    };
    if let Some((left, right)) = text.split_once('/') {
        let left = BigInt::from_str(left)
            .map_err(|_| Error::new("calculate_number", "invalid fraction numerator"))?;
        let right = BigInt::from_str(right)
            .map_err(|_| Error::new("calculate_number", "invalid fraction denominator"))?;
        if right.is_zero() {
            return Err(Error::new("calculate_zero", "zero fraction denominator"));
        }
        return bounded(BigRational::new(left, right));
    }
    let (mantissa, exponent) = match text.split_once(['e', 'E']) {
        Some((m, e)) => (
            m,
            e.parse::<i32>()
                .map_err(|_| Error::new("calculate_number", "invalid exponent"))?,
        ),
        None => (text.as_str(), 0),
    };
    if exponent.unsigned_abs() > 1000 {
        return Err(Error::new("calculate_limit", "exponent exceeds 1000"));
    }
    let (integer, decimals) = mantissa.split_once('.').unwrap_or((mantissa, ""));
    if decimals.contains('.') || !decimals.bytes().all(|b| b.is_ascii_digit()) {
        return Err(Error::new("calculate_number", "invalid decimal"));
    }
    let digits = format!("{integer}{decimals}");
    let numerator =
        BigInt::from_str(&digits).map_err(|_| Error::new("calculate_number", "invalid number"))?;
    let scale = decimals.len() as i32 - exponent;
    bounded(if scale >= 0 {
        BigRational::new(numerator, BigInt::from(10).pow(scale as u32))
    } else {
        BigRational::from_integer(numerator * BigInt::from(10).pow((-scale) as u32))
    })
}

/// Validate the original bytes before passing an unambiguous Value to a
/// calculator, a contract check or a native object-valued tool transport.
/// The regular parser validates syntax, Unicode and depth. In valid JSON each
/// unquoted colon introduces one member; a duplicate (even an escaped key)
/// always reduces the number of members in the decoded tree. Check numeric
/// spellings against the same decimal representation used by `number` too.
pub(crate) fn checked_json(bytes: &[u8], code: &'static str) -> Result<Value> {
    fn members(value: &Value) -> usize {
        match value {
            Value::Object(map) => map.len() + map.values().map(members).sum::<usize>(),
            Value::Array(array) => array.iter().map(members).sum(),
            _ => 0,
        }
    }
    let parsed: Value =
        serde_json::from_slice(bytes).map_err(|e| Error::new(code, e.to_string()))?;
    let mut count = 0;
    let mut iter = bytes.iter().copied().enumerate().peekable();
    while let Some((start, byte)) = iter.next() {
        match byte {
            b'"' => {
                while let Some((_, ch)) = iter.next() {
                    match ch {
                        b'\\' => {
                            iter.next();
                        }
                        b'"' => break,
                        _ => {}
                    }
                }
            }
            b':' => count += 1,
            b'-' | b'0'..=b'9' => {
                while iter
                    .next_if(|(_, b)| matches!(b, b'0'..=b'9' | b'.' | b'e' | b'E' | b'+' | b'-'))
                    .is_some()
                {}
                let end = iter.peek().map_or(bytes.len(), |(end, _)| *end);
                let token = &bytes[start..end];
                // Short integers are already represented exactly by serde_json.
                if token.len() <= 18 && !token.iter().any(|b| matches!(b, b'e' | b'E' | b'.')) {
                    continue;
                }
                let precision = || {
                    Error::new(
                        code,
                        "JSON number loses precision; use a decimal string for exact data",
                    )
                };
                if token.len() > 2048 {
                    return Err(precision());
                }
                let text = std::str::from_utf8(token).map_err(|_| precision())?;
                let converted = serde_json::from_str::<Value>(text)
                    .map_err(|_| precision())?
                    .to_string();
                if converted != text
                    && number(&Value::String(text.into())).map_err(|_| precision())?
                        != number(&Value::String(converted)).map_err(|_| precision())?
                {
                    return Err(precision());
                }
            }
            _ => {}
        }
    }
    if count != members(&parsed) {
        return Err(Error::new(code, "duplicate JSON field"));
    }
    Ok(parsed)
}

fn select<'a>(
    value: &'a Value,
    segments: &[&str],
    out: &mut Vec<&'a Value>,
    fuel: &mut usize,
) -> Result<()> {
    spend(fuel)?;
    if segments.is_empty() {
        out.push(value);
        return Ok(());
    }
    let key = segments[0].replace("~1", "/").replace("~0", "~");
    if key == "*" {
        match value {
            Value::Array(values) => {
                for child in values {
                    select(child, &segments[1..], out, fuel)?;
                }
            }
            Value::Object(values) => {
                for child in values.values() {
                    select(child, &segments[1..], out, fuel)?;
                }
            }
            _ => return Err(Error::new("calculate_ref", "* requires an array or object")),
        }
    } else {
        let child = match value {
            Value::Array(a) => key.parse::<usize>().ok().and_then(|i| a.get(i)),
            Value::Object(o) => o.get(&key),
            _ => None,
        }
        .ok_or_else(|| Error::new("calculate_ref", format!("missing field/index: {key}")))?;
        select(child, &segments[1..], out, fuel)?;
    }
    Ok(())
}

fn evaluate(
    value: &Value,
    data: &Value,
    fuel: &mut usize,
    depth: usize,
) -> Result<Vec<BigRational>> {
    spend(fuel)?;
    if depth > 48 {
        return Err(Error::new("calculate_limit", "expression depth exceeds 48"));
    }
    match value {
        Value::Number(_) | Value::String(_) => Ok(vec![number(value)?]),
        Value::Array(values) => {
            let mut out = Vec::new();
            for value in values {
                out.extend(evaluate(value, data, fuel, depth + 1)?);
            }
            Ok(out)
        }
        Value::Object(object) if object.contains_key("ref") => {
            if object.len() != 1 {
                return Err(Error::new("calculate_ref", "reference accepts only ref"));
            }
            let pointer = object["ref"]
                .as_str()
                .ok_or_else(|| Error::new("calculate_ref", "ref must be a JSON pointer"))?;
            let segments: Vec<_> = if pointer.is_empty() {
                vec![]
            } else {
                pointer
                    .strip_prefix('/')
                    .ok_or_else(|| Error::new("calculate_ref", "ref must start with /"))?
                    .split('/')
                    .collect()
            };
            if segments.len() > 48 {
                return Err(Error::new("calculate_ref", "pointer is too deep"));
            }
            let mut selected = Vec::new();
            select(data, &segments, &mut selected, fuel)?;
            let mut out = Vec::new();
            for value in selected {
                // Data is numeric input, never an executable expression.
                if let Value::Array(a) = value {
                    for value in a {
                        spend(fuel)?;
                        out.push(number(value)?);
                    }
                } else {
                    out.push(number(value)?);
                }
            }
            Ok(out)
        }
        Value::Object(object) => {
            if object.len() != 2 {
                return Err(Error::new(
                    "calculate_input",
                    "operator requires op and args",
                ));
            }
            let op = object["op"]
                .as_str()
                .ok_or_else(|| Error::new("calculate_input", "missing op"))?;
            let args = object["args"]
                .as_array()
                .ok_or_else(|| Error::new("calculate_input", "args must be an array"))?;
            let mut values = Vec::new();
            for arg in args {
                values.extend(evaluate(arg, data, fuel, depth + 1)?);
            }
            let binary = || -> Result<(&BigRational, &BigRational)> {
                if values.len() != 2 {
                    return Err(Error::new(
                        "calculate_arity",
                        "operator requires two scalar values",
                    ));
                }
                Ok((&values[0], &values[1]))
            };
            let result = match op {
                "add" | "sum" => values
                    .iter()
                    .try_fold(BigRational::zero(), |a, b| bounded(a + b))?,
                "mul" => values
                    .iter()
                    .try_fold(BigRational::one(), |a, b| bounded(a * b))?,
                "sub" => {
                    let (a, b) = binary()?;
                    a - b
                }
                "div" => {
                    let (a, b) = binary()?;
                    if b.is_zero() {
                        return Err(Error::new("calculate_zero", "division by zero"));
                    }
                    a / b
                }
                "min" => values
                    .iter()
                    .min()
                    .cloned()
                    .ok_or_else(|| Error::new("calculate_arity", "min requires values"))?,
                "max" => values
                    .iter()
                    .max()
                    .cloned()
                    .ok_or_else(|| Error::new("calculate_arity", "max requires values"))?,
                "mean" => {
                    if values.is_empty() {
                        return Err(Error::new("calculate_arity", "mean requires values"));
                    }
                    values
                        .iter()
                        .try_fold(BigRational::zero(), |a, b| bounded(a + b))?
                        / BigInt::from(values.len())
                }
                "count" => BigRational::from_integer(BigInt::from(values.len())),
                "abs" if values.len() == 1 => values[0].abs(),
                "round" => {
                    let (a, b) = binary()?;
                    let places = b
                        .to_integer()
                        .to_u32()
                        .filter(|n| *n <= 18 && b.is_integer())
                        .ok_or_else(|| {
                            Error::new("calculate_round", "decimal places must be 0..18")
                        })?;
                    let factor = BigInt::from(10).pow(places);
                    BigRational::new(round_integer(&(a * &factor)), factor)
                }
                "eq" | "lt" | "le" | "gt" | "ge" => {
                    let (a, b) = binary()?;
                    BigRational::from_integer(BigInt::from(match op {
                        "eq" => a == b,
                        "lt" => a < b,
                        "le" => a <= b,
                        "gt" => a > b,
                        _ => a >= b,
                    } as u8))
                }
                _ => {
                    return Err(Error::new(
                        "calculate_op",
                        "unknown operator or invalid arity",
                    ));
                }
            };
            Ok(vec![bounded(result)?])
        }
        _ => Err(Error::new("calculate_input", "unsupported expression")),
    }
}

fn round_integer(value: &BigRational) -> BigInt {
    let magnitude = value.abs();
    let rounded: BigInt = (magnitude.numer() * 2 + magnitude.denom()) / (magnitude.denom() * 2);
    if value.is_negative() {
        -rounded
    } else {
        rounded
    }
}

fn describe(value: &BigRational) -> Value {
    let exact = format!("{}/{}", value.numer(), value.denom());
    let result = if value.is_integer() {
        value
            .numer()
            .to_i64()
            .map(|n| json!(n))
            .or_else(|| value.numer().to_u64().map(|n| json!(n)))
            .unwrap_or_else(|| json!(value.numer().to_string()))
    } else {
        json!(exact)
    };
    let scaled = round_integer(&(value * BigInt::from(10).pow(12)));
    let magnitude = scaled.abs().to_string();
    let padded = format!("{magnitude:0>13}");
    let split = padded.len() - 12;
    json!({"value":result,"numerator":value.numer().to_string(),"denominator":value.denom().to_string(),
        "decimal_approx":format!("{}{}.{}",if scaled.is_negative() {"-"} else {""},&padded[..split],&padded[split..])})
}

pub(crate) fn check(expression: &Value, expected: &Value, data: &Value) -> Result<Value> {
    let result = evaluate(expression, data, &mut 4096, 0)?;
    let expected = evaluate(expected, data, &mut 4096, 0)?;
    if result != expected {
        let observed: Vec<_> = result
            .iter()
            .take(8)
            .map(describe)
            .map(|v| v["value"].clone())
            .collect();
        let wanted: Vec<_> = expected
            .iter()
            .take(8)
            .map(describe)
            .map(|v| v["value"].clone())
            .collect();
        return Err(Error::new(
            "fact_mismatch",
            format!("expected {}, computed {}", json!(wanted), json!(observed)),
        ));
    }
    Ok(json!(result.iter().map(describe).collect::<Vec<_>>()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn csv_limits_count_expanded_keys_before_allocating_more_rows() {
        let header = "k".repeat(64 * 1024);
        let source = format!("{header},field\n{}", "A,1\n".repeat(64));
        assert_eq!(
            csv_rows(source.as_bytes()).unwrap_err().code,
            "calculate_limit"
        );
        let rows = csv_rows(b"item,price\n\"a,b\",.5\n").unwrap();
        assert_eq!(rows, json!([{"item":"a,b","price":".5"}]));
        assert_eq!(csv_rows(b"a,b\n1\n").unwrap_err().code, "calculate_csv");
    }

    #[test]
    fn misplaced_unique_by_is_explained_without_reinterpreting_literal_columns() {
        let filter = BTreeMap::from([("unique_by".to_owned(), json!("key"))]);
        let error = select_rows(&mut json!([{"key":1}]), &filter, None).unwrap_err();
        assert_eq!(error.code, "calculate_filter");
        assert!(error.message.contains("outside filter"));
        let mut data = json!([{"unique_by":"key"}, {"unique_by":"other"}]);
        let selection = select_rows(&mut data, &filter, None).unwrap();
        assert_eq!(selection, json!({"total":2, "matched":1, "used":1}));
        assert_eq!(data, json!([{"unique_by":"key"}]));
    }

    #[test]
    fn row_selection_keeps_types_and_rejects_ambiguous_input() {
        let mut data = json!([
            {"key":1,"region":"A","on":true,"weight":"2.5"},
            {"key":"1","region":"A","on":true,"weight":"4.5"},
            {"key":1,"region":"A","on":true,"weight":"2.5"},
            {"key":1,"region":"B","on":true,"weight":"3.5"},
            {"key":1,"region":"A","on":"true","weight":"3.5"}
        ]);
        let filter = BTreeMap::from([("region".into(), json!("A")), ("on".into(), json!(true))]);
        let selection = select_rows(&mut data, &filter, Some("key")).unwrap();
        assert_eq!(selection, json!({"total":5,"matched":3,"used":2}));
        assert_eq!(data[0]["key"], 1);
        assert_eq!(data[1]["key"], "1");
        for (mut rows, filter, key, error) in [
            (
                json!([{"k":1,"x":2},{"k":1,"x":3}]),
                json!({}),
                Some("k"),
                "calculate_conflict",
            ),
            (json!([{"k":""}]), json!({}), Some("k"), "calculate_filter"),
            (
                json!([{"k":null}]),
                json!({}),
                Some("k"),
                "calculate_filter",
            ),
            (
                json!([{"k":123.5}]),
                json!({}),
                Some("k"),
                "calculate_filter",
            ),
            (json!([{"k":1}]), json!({"k":"1"}), None, "calculate_filter"),
            (
                json!([{"k":1}]),
                json!({"k":{"op":"add"}}),
                None,
                "calculate_filter",
            ),
            (json!([{"k":1}]), json!({"x":5}), None, "calculate_filter"),
            (json!([{"k":1}]), json!({}), Some("x"), "calculate_filter"),
            (json!({}), json!({}), Some("x"), "calculate_filter"),
            (
                Value::Array(vec![json!({"k":7}); 10_001]),
                json!({}),
                Some("k"),
                "calculate_limit",
            ),
        ] {
            let fields = serde_json::from_value(filter).unwrap();
            assert_eq!(
                select_rows(&mut rows, &fields, key).unwrap_err().code,
                error
            );
        }
    }

    #[tokio::test]
    async fn filtered_batches_and_single_formulas_use_the_same_rows() {
        let dir = tempfile::tempdir().unwrap();
        let context =
            ToolContext::new(dir.path(), tokio_util::sync::CancellationToken::new()).unwrap();
        let source = "lot,city,kg\nA,Riga,1.32\nB,Tallinn,1.76\nC,Riga,3.14\nC,Riga,3.14\n";
        std::fs::write(dir.path().join("stock.csv"), source).unwrap();
        for (tool, expr) in [
            (Calculate::Compact, json!({"expression":"sum(kg)"})),
            (
                Calculate::Full,
                json!({"expressions":{"result":{"op":"sum","args":[{"ref":"/*/kg"}]}}}),
            ),
        ] {
            let mut args = json!({"path":"stock.csv","filter":{"city":"Riga"},"unique_by":"lot"});
            args.as_object_mut()
                .unwrap()
                .extend(expr.as_object().unwrap().clone());
            let output = tool.execute("test", args, &context).await.unwrap();
            let receipt: Value = serde_json::from_str(&output.content).unwrap();
            assert_eq!(
                receipt["source"]["sha256"],
                crate::git::digest(source.as_bytes())
            );
            assert_eq!(
                receipt["selection"],
                json!({"total":4,"matched":3,"used":2})
            );
            assert_eq!(receipt["results"]["result"]["value"], "223/50");
        }
    }

    #[test]
    fn file_json_rejects_duplicate_names_and_rounding_during_decode() {
        for bad in [
            r#"{"due":0,"due":50.97}"#,
            r#"[{"due":{"a":5},"d\u0075e":3}]"#,
            r#"{"due":50.970000000000001}"#,
            r#"[1e-450]"#,
            r#"18446744073709551617"#,
            r#"{"broken":}"#,
        ] {
            assert_eq!(
                checked_json(bad.as_bytes(), "data").unwrap_err().code,
                "data",
                "{bad}"
            );
        }
        for valid in [
            r#"{"due":50.9700,"other":[{"due":5097e-2},-0.0]}"#,
            // Needs correctly rounded decimal input to preserve its spelling.
            r#"{"measurement":0.9682656507442321}"#,
            r#"{"x:y":"0.100000000000000001:\"q\":9\\","ok":true}"#,
            r#"["18446744073709551617",18446744073709551615,1e+2,-7]"#,
        ] {
            assert_eq!(
                checked_json(valid.as_bytes(), "data").unwrap(),
                serde_json::from_str::<Value>(valid).unwrap()
            );
        }
    }

    #[tokio::test]
    async fn file_calculations_reject_ambiguous_columns_and_lossy_json() {
        let dir = tempfile::tempdir().unwrap();
        let context =
            ToolContext::new(dir.path(), tokio_util::sync::CancellationToken::new()).unwrap();
        for (file, data, code) in [
            ("input.csv", "price,price\n8,9\n", "calculate_csv"),
            ("input.json", r#"[{"price":6,"price":7}]"#, "calculate_json"),
            (
                "input.json",
                r#"[{"price":1.00000000000000001}]"#,
                "calculate_json",
            ),
        ] {
            std::fs::write(dir.path().join(file), data).unwrap();
            let result = Calculate::Compact
                .execute(
                    "test",
                    json!({"path":file,"expression":"sum(price)"}),
                    &context,
                )
                .await;
            assert_eq!(result.unwrap_err().code, code);
        }
    }

    #[test]
    fn exact_money_and_half_up_do_not_use_float_arithmetic() {
        let values = evaluate(
            &json!({"op":"round","args":[{"op":"mul","args":["987750","0.01"]},0]}),
            &Value::Null,
            &mut 4096,
            0,
        )
        .unwrap();
        assert_eq!(describe(&values[0])["value"], 9878);
        let values = evaluate(&json!({"op":"sub","args":["100000000000000000000000000000001","100000000000000000000000000000000"]}),
            &Value::Null, &mut 4096, 0).unwrap();
        assert_eq!(describe(&values[0])["value"], 1);
        assert!(
            evaluate(
                &json!({"op":"div","args":[1,0]}),
                &Value::Null,
                &mut 4096,
                0
            )
            .is_err()
        );
    }
    #[test]
    fn aggregate_references_do_not_evaluate_data_as_code() {
        let values = evaluate(
            &json!({"op":"sum","args":[{"ref":"/rows/*/amount"}]}),
            &json!({"rows":[{"amount":"0.1"},{"amount":"0.2"}]}),
            &mut 4096,
            0,
        )
        .unwrap();
        assert_eq!(describe(&values[0])["numerator"], "3");
        assert_eq!(describe(&values[0])["denominator"], "10");
        assert!(
            evaluate(
                &json!({"ref":"/payload"}),
                &json!({"payload":{"op":"sum","args":[1,2]}}),
                &mut 4096,
                0
            )
            .is_err()
        );
    }
}
