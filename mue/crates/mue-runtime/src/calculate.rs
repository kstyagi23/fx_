use crate::{Tool, ToolContext, ToolFuture};
use mue_core::{Error, Result, ToolDefinition, ToolOutput};
use num_bigint::BigInt;
use num_rational::BigRational;
use num_traits::{One, Signed, ToPrimitive, Zero};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{collections::BTreeMap, io::Read, str::FromStr};

pub(crate) struct Calculate;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    expression: Option<Value>,
    #[serde(default)]
    expressions: BTreeMap<String, Value>,
    #[serde(default)]
    data: Value,
    path: Option<String>,
}

impl Tool for Calculate {
    fn definition(&self) -> ToolDefinition {
        ToolDefinition {
            name: "calculate".into(),
            description: "Read-only native exact arithmetic, available to reviewers. expression is a number/decimal string, array, {ref:'/JSON/pointer'} (supports * array/object selection), or {op:'add|sub|mul|div|sum|min|max|mean|count|round|abs|eq|lt|le|gt|ge',args:[expressions]}. round takes [value,decimal_places] and rounds half-up. Comparisons return 1/0. Supply expression OR named expressions for a batch, plus optional data or workspace JSON/CSV path. Use strings for large/precise decimals. Results contain exact fractions and labeled decimal approximations; no shell or Python required.".into(),
            input_schema: json!({"type":"object","properties":{
                "expression":{},"expressions":{"type":"object"},"data":{},"path":{"type":"string"}
            },"additionalProperties":false}),
            idempotent: true, writes: false,
        }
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
                    let mut reader = csv::Reader::from_reader(raw);
                    let headers = reader
                        .headers()
                        .map_err(|e| Error::new("calculate_csv", e.to_string()))?
                        .clone();
                    let mut rows = Vec::new();
                    for row in reader.records().take(10_001) {
                        let row = row.map_err(|e| Error::new("calculate_csv", e.to_string()))?;
                        rows.push(Value::Object(
                            headers
                                .iter()
                                .zip(row.iter())
                                .map(|(k, v)| (k.to_owned(), json!(v)))
                                .collect(),
                        ));
                    }
                    if rows.len() > 10_000 {
                        return Err(Error::new("calculate_limit", "too many CSV rows"));
                    }
                    Value::Array(rows)
                } else {
                    serde_json::from_slice(raw)
                        .map_err(|e| Error::new("calculate_json", e.to_string()))?
                };
            }
            let mut fuel = 4096;
            let mut results = serde_json::Map::new();
            let expressions = if let Some(expression) = args.expression {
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
            let content = json!({"results":results,"source":source}).to_string();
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
