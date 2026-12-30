use calc::add;

#[test]
fn adds() {
    assert_eq!(add(2, 2), 4);
}

#[test]
fn passes_on_second_try() {
    let attempt = std::env::var("NEXTEST_ATTEMPT").unwrap_or_default();
    assert_ne!(attempt, "1");
}
