package shop;

import java.util.List;

/**
 * An invoice of several lines.
 */
public class Invoice implements Priced {
    private final List<Integer> lines;

    public Invoice(List<Integer> lines) {
        this.lines = lines;
    }

    @Override
    public int total() {
        int sum = 0;
        for (int line : lines) {
            sum += line;
        }
        return Taxes.withTax(sum);
    }

    static class Builder {
        Invoice build() {
            return new Invoice(List.of());
        }
    }
}

interface Priced {
    int total();
}

enum Rate {
    LOW(5), HIGH(20);

    private final int percent;

    Rate(int percent) {
        this.percent = percent;
    }
}
