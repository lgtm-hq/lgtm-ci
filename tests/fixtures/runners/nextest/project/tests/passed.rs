use calc::{add, divide};

#[test]
fn adds() {
    assert_eq!(add(2, 2), 4);
}

#[test]
fn divides() {
    assert_eq!(divide(6, 3), Ok(2));
}
