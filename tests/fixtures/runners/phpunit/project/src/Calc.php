<?php

declare(strict_types=1);

/** The sample class the PHPUnit coverage fixtures measure. */
final class Calc
{
    public static function add(int $left, int $right): int
    {
        return $left + $right;
    }

    public static function divide(int $left, int $right): int
    {
        if ($right === 0) {
            throw new DivisionByZeroError('division by zero');
        }
        return intdiv($left, $right);
    }

    public static function unused(int $value): int
    {
        return $value * 2;
    }
}
