# The sample module the SimpleCov fixtures measure.
module Calc
  def self.add(left, right)
    left + right
  end

  def self.divide(left, right)
    if right.zero?
      raise ZeroDivisionError, "division by zero"
    end

    left / right
  end

  def self.unused(value)
    value * 2
  end
end
