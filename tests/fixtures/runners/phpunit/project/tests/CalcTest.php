<?php

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class CalcTest extends TestCase
{
    public function testAdds(): void
    {
        self::assertSame(4, Calc::add(2, 2));
    }

    public function testDivides(): void
    {
        self::assertSame(2, Calc::divide(6, 3));
    }
}
