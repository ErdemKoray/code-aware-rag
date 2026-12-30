require "json"

module Shop
  # Writes the daily report.
  class Report
    attr_reader :rows

    def initialize(rows)
      @rows = rows
    end

    def to_s
      JSON.generate(summary(rows))
    end

    def self.build(rows)
      new(rows)
    end

    private

    def summary(rows)
      { count: rows.size }
    end
  end
end

def run_report(rows)
  Shop::Report.build(rows).to_s
end
