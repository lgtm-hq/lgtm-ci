/// The sample module the Swift Testing runner fixtures measure.
public struct DivisionByZero: Error {}

/// Return the sum.
public func add(_ left: Int, _ right: Int) -> Int {
    left + right
}

/// Return the quotient; refuse a zero divisor.
public func divide(_ left: Int, _ right: Int) throws -> Int {
    if right == 0 {
        throw DivisionByZero()
    }
    return left / right
}

/// Stay uncalled, so that no test covers it.
public func unused(_ value: Int) -> Int {
    value * 2
}
