require "simplecov"
require "simplecov-cobertura"

SimpleCov.start do
  enable_coverage :branch
  add_filter "test_"
  formatter SimpleCov::Formatter::CoberturaFormatter
end

require "minitest/autorun"
require_relative "calc"

class CalcTest < Minitest::Test
  def test_adds
    assert_equal 4, Calc.add(2, 2)
  end

  def test_divides
    assert_equal 2, Calc.divide(6, 3)
  end
end
