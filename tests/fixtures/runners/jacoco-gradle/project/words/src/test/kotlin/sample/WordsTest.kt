package sample

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

class WordsTest {
    @Test
    fun sums() {
        assertEquals("4", sum(2, 2))
    }

    @Test
    fun shouts() {
        assertEquals("HI!", shout("hi"))
    }
}
