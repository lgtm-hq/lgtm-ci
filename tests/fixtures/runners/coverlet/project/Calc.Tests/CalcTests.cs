using Sample;
using Xunit;

public class CalcTests
{
    [Fact]
    public void Adds()
    {
        Assert.Equal(4, Calc.Add(2, 2));
    }

    [Fact]
    public void Divides()
    {
        Assert.Equal(2, Calc.Divide(6, 3));
    }
}
