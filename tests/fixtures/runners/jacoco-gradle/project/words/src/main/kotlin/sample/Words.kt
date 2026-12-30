package sample

/** Return the sum as text; the Java module does the adding. */
fun sum(left: Int, right: Int): String = Calc.add(left, right).toString()

/** Return the word with a mark, in capitals when it is loud. */
fun shout(word: String, loud: Boolean = true): String {
    val marked = if (word.endsWith("!")) word else "$word!"
    return when {
        loud -> marked.uppercase()
        else -> marked
    }
}

/** Stay uncalled, so that no test covers it. */
fun unused(word: String): Int = word.length
