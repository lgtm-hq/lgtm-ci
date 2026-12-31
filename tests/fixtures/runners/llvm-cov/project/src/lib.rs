//! The sample crate the cargo-llvm-cov coverage fixtures measure.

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

/// Return the larger value: one function, with an instance for each type.
pub fn larger<T: PartialOrd>(left: T, right: T) -> T {
    if left > right {
        left
    } else {
        right
    }
}

/// Return every positive value doubled: both closures begin on one line.
pub fn doubled(all: &[i64]) -> Vec<i64> {
    all.iter().map(|n| n * 2).filter(|n| *n > 0).collect()
}

/// Return the values above a limit: the closure ends on a line of its function.
pub fn above(all: &[i64], limit: i64) -> Vec<i64> {
    all.iter()
        .filter(|n| {
            let value = **n;
            value > limit
        })
        .copied()
        .collect()
}
