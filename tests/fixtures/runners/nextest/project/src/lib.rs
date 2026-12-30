//! The sample crate the nextest runner fixtures measure.

/// Return the sum.
pub fn add(left: i64, right: i64) -> i64 {
    left + right
}

/// Return the quotient; refuse a zero divisor.
pub fn divide(left: i64, right: i64) -> Result<i64, String> {
    if right == 0 {
        return Err("division by zero".to_string());
    }
    Ok(left / right)
}

/// Stay uncalled, so that no test covers it.
pub fn unused(value: i64) -> i64 {
    value * 2
}
