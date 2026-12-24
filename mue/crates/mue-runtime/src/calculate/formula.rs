//! A small arithmetic grammar compiled to the calculator's existing JSON tree.
//! No host-language evaluator, dynamic lookup, or evaluation of file contents.
use mue_core::{Error, Result};
use serde_json::{Value, json};

pub(super) fn parse(input: &str, data: &Value) -> Result<Value> {
    if input.len() > 2048 {
        return Err(syntax());
    }
    let mut parser = Parser {
        rest: input,
        data,
        fuel: 48,
    };
    let value = parser.expression(0)?;
    if !parser.rest.trim().is_empty() {
        return Err(syntax());
    }
    Ok(value)
}

fn syntax() -> Error {
    Error::new(
        "calculate_formula",
        r#"Use numbers, + - * / and parentheses. For columns, pass separate arguments, e.g. {"path":"items.csv","expression":"round(sum(cost) * 1.2, 2)"}. Use filter for row conditions and unique_by for duplicates. No SQL or filenames in expression."#,
    )
}

fn operation(name: &str, args: Vec<Value>, data: &Value) -> Result<Value> {
    // The JSON operators flatten lists. In a formula, `price * 2` must never
    // silently multiply every price together. Require an explicit aggregate.
    if !matches!(name, "sum" | "mean" | "min" | "max" | "count") {
        let arity = if name == "abs" { 1 } else { 2 };
        if args.len() != arity {
            return Err(Error::new(
                "calculate_arity",
                format!("{name} needs {arity} scalar arguments"),
            ));
        }
        if args
            .iter()
            .filter_map(|v| v["ref"].as_str())
            .any(|pointer| {
                pointer.starts_with("/*/") || data.pointer(pointer).is_some_and(Value::is_array)
            })
        {
            return Err(Error::new(
                "calculate_arity",
                "Aggregate a column first, e.g. sum(price) * 2.",
            ));
        }
    }
    let mut node = json!({"op":name});
    node["args"] = Value::Array(args);
    Ok(node)
}

struct Parser<'a> {
    rest: &'a str,
    data: &'a Value,
    // Limits both stack depth and the number of nodes in left-associative chains.
    fuel: usize,
}

impl Parser<'_> {
    fn field(&self, name: &str) -> Result<Value> {
        // Only the array prefix supplied here can be a wildcard. Even a
        // quoted name containing '/' or '~' identifies one literal column.
        if name.is_empty() || name == "*" || name.chars().any(char::is_control) {
            return Err(syntax());
        }
        let key = name.replace('~', "~0").replace('/', "~1");
        let pointer = match self.data {
            Value::Array(_) => format!("/*/{key}"),
            Value::Object(_) => format!("/{key}"),
            _ => return Err(syntax()),
        };
        Ok(json!({"ref":pointer}))
    }

    fn consume(&mut self, token: char) -> bool {
        if let Some(rest) = self.rest.trim_start().strip_prefix(token) {
            self.rest = rest;
            true
        } else {
            false
        }
    }

    fn expression(&mut self, minimum: u8) -> Result<Value> {
        self.fuel = self
            .fuel
            .checked_sub(1)
            .ok_or_else(|| Error::new("calculate_limit", "formula is too complex"))?;
        let mut left = self.atom()?;
        loop {
            self.rest = self.rest.trim_start();
            let (op, precedence) = match self.rest.as_bytes().first() {
                Some(b'+') => ("add", 1),
                Some(b'-') => ("sub", 1),
                Some(b'*') => ("mul", 2),
                Some(b'/') => ("div", 2),
                _ => break,
            };
            if precedence < minimum {
                break;
            }
            self.rest = &self.rest[1..];
            let right = self.expression(precedence + 1)?;
            left = operation(op, vec![left, right], self.data)?;
        }
        Ok(left)
    }

    fn atom(&mut self) -> Result<Value> {
        self.rest = self.rest.trim_start();
        if self.consume('(') {
            let value = self.expression(0)?;
            return self.consume(')').then_some(value).ok_or_else(syntax);
        }
        if self.consume('-') {
            return operation("sub", vec![json!(0), self.expression(3)?], self.data);
        }
        if self.consume('+') {
            return self.expression(3);
        }
        if let Some(quote @ ('\'' | '"')) = self.rest.chars().next() {
            let (name, rest) = self.rest[1..].split_once(quote).ok_or_else(syntax)?;
            self.rest = rest;
            return self.field(name);
        }
        let bytes = self.rest.as_bytes();
        if bytes
            .first()
            .is_some_and(|c| c.is_ascii_digit() || *c == b'.')
        {
            let mut end = bytes
                .iter()
                .take_while(|c| c.is_ascii_digit() || **c == b'.')
                .count();
            if matches!(bytes.get(end), Some(b'e' | b'E')) {
                end += 1;
                if matches!(bytes.get(end), Some(b'+' | b'-')) {
                    end += 1;
                }
                end += bytes[end..]
                    .iter()
                    .take_while(|c| c.is_ascii_digit())
                    .count();
            }
            let (literal, rest) = self.rest.split_at(end);
            self.rest = rest;
            // Preserve the decimal spelling all the way to BigRational.
            return Ok(Value::String(literal.into()));
        }
        let end = bytes
            .iter()
            .take_while(|c| c.is_ascii_alphanumeric() || **c == b'_')
            .count();
        if end == 0 {
            return Err(syntax());
        }
        let (name, rest) = self.rest.split_at(end);
        self.rest = rest;
        if !self.consume('(') {
            return self.field(name);
        }
        let name = name.to_ascii_lowercase();
        if !matches!(
            name.as_str(),
            "sum" | "mean" | "min" | "max" | "count" | "abs" | "round"
        ) {
            return Err(syntax());
        }
        let mut args = vec![self.expression(0)?];
        while self.consume(',') {
            args.push(self.expression(0)?);
        }
        if !self.consume(')') {
            return Err(syntax());
        }
        operation(&name, args, self.data)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::calculate::evaluate;

    #[test]
    fn exact_precedence_decimal_signs_and_aggregates_use_the_same_evaluator() {
        let rows = json!([{"fee":"3.17"}, {"fee":"0.25"}]);
        for (formula, expected) in [
            ("(2837 + 156) * 47", "140671"),
            ("2 + 3 * 4 - 5", "9"),
            ("12/3/2", "2"),
            ("-2*-.5 + 4e-2", "26/25"),
            ("SUM(fee)", "171/50"),
            ("round(mean(fee) / 2, 2)", "43/50"),
            ("abs(-0.1 - 0.2)", "3/10"),
            ("9007199254740993 + 0.001 - 9007199254740993", "1/1000"),
        ] {
            let expression = parse(formula, &rows).unwrap();
            assert_eq!(
                evaluate(&expression, &rows, &mut 4096, 0).unwrap()[0].to_string(),
                expected
            );
        }
    }

    #[test]
    fn quoted_fields_are_literal_keys_and_obey_scalar_and_column_rules() {
        let rows = json!([{"units":3,"貸出 / ~1":5,"a/b":12,"a":{"b":19},"bad":"7*4"}]);
        for (formula, expected) in [
            ("sum('units')", "3"),
            (r#"sum("貸出 / ~1")"#, "5"),
            ("mean('a/b')", "12"),
        ] {
            let expression = parse(formula, &rows).unwrap();
            assert_eq!(
                evaluate(&expression, &rows, &mut 4096, 0).unwrap()[0].to_string(),
                expected
            );
        }
        for formula in [
            "sum('')",
            "sum('*')",
            "sum('units)",
            "sum('units'bad)",
            "'units' * 2",
            "sum('a\nb')",
            "sum('bad')",
            "sum('a/*')",
            "sum('units'); 2",
        ] {
            assert!(
                parse(formula, &rows)
                    .and_then(|expr| evaluate(&expr, &rows, &mut 4096, 0))
                    .is_err(),
                "{formula}"
            );
        }
        assert!(parse("'cost'", &Value::Null).is_err());
    }

    #[test]
    fn scalar_operators_never_flatten_columns_implicitly() {
        for data in [json!([{"price":"2"},{"price":"4"}]), json!({"price":[2,4]})] {
            for input in [
                "price * 2",
                "-price",
                "round(price)",
                "abs(price)",
                "sum(price + 1)",
            ] {
                assert_eq!(parse(input, &data).unwrap_err().code, "calculate_arity");
            }
            let expr = parse("sum(price) * 2", &data).unwrap();
            assert_eq!(
                evaluate(&expr, &data, &mut 4096, 0).unwrap()[0].to_string(),
                "12"
            );
        }
        let data = json!({"received":"2.55","damaged":"0.25"});
        let expr = parse("received - damaged", &data).unwrap();
        assert_eq!(
            evaluate(&expr, &data, &mut 4096, 0).unwrap()[0].to_string(),
            "23/10"
        );
    }

    #[test]
    fn rejects_code_malformed_input_unbounded_recursion_and_non_numeric_data() {
        let data = json!([{"bad":"3+4"}]);
        for input in [
            "",
            "1 2",
            "1.2.3+2",
            "3/0",
            "1e+",
            "(1+2",
            "eval(1)",
            "sum(bad)",
            "[1,2].reduce((a,b)=>a+b)",
            "2;3",
            "😀",
            &"(".repeat(512),
            &"1+".repeat(1025),
        ] {
            let result = parse(input, &data).and_then(|e| evaluate(&e, &data, &mut 4096, 0));
            assert!(result.is_err(), "{input}");
        }
    }
}
