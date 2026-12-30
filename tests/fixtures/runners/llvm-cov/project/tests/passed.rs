use calc::{above, add, divide, doubled, larger};

#[test]
fn adds() {
    assert_eq!(add(2, 2), 4);
}

#[test]
fn divides() {
    assert_eq!(divide(6, 3), Ok(2));
}

#[test]
fn compares() {
    assert_eq!(larger(1, 2), 2);
    assert_eq!(larger("a", "b"), "b");
}

#[test]
fn doubles() {
    assert_eq!(doubled(&[1, 2]), vec![2, 4]);
}

#[test]
fn filters() {
    assert_eq!(above(&[1, 5], 2), vec![5]);
}
