namespace Sample;

/// <summary>The sample class the coverlet coverage fixtures measure.</summary>
public static class Calc
{
    public static int Add(int left, int right)
    {
        return left + right;
    }

    public static int Divide(int left, int right)
    {
        if (right == 0)
        {
            throw new DivideByZeroException("division by zero");
        }
        return left / right;
    }

    public static int Unused(int value)
    {
        return value * 2;
    }
}
