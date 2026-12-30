use calc::{add, divide};

#[test]
fn adds() {
    assert_eq!(add(2, 2), 4);
}

#[test]
fn divides() {
    assert_eq!(divide(6, 3), Ok(2));
}

#[test]
fn adds_wrongly() {
    assert_eq!(add(2, 2), 5);
}

#[test]
#[ignore = "not on this platform"]
fn is_skipped() {
    assert_eq!(add(1, 1), 2);
}
