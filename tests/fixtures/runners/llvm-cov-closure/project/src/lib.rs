pub fn inc(x: &[i32]) -> Vec<i32> {
    x.iter().map(|n| n + 1).collect()
}

#[test]
fn empty() {
    inc(&[]);
}
