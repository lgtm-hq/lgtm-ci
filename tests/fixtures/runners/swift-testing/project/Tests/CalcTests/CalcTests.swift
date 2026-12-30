import Calc
import Testing

@Suite struct Passed {
    @Test func adds() {
        #expect(add(2, 2) == 4)
    }

    @Test func divides() throws {
        #expect(try divide(6, 3) == 2)
    }
}

@Suite struct Mixed {
    @Test func adds() {
        #expect(add(2, 2) == 4)
    }

    @Test func divides() throws {
        #expect(try divide(6, 3) == 2)
    }

    @Test func addsWrongly() {
        #expect(add(2, 2) == 5)
    }

    @Test(.disabled("not on this platform")) func isSkipped() {
        #expect(add(1, 1) == 2)
    }
}
