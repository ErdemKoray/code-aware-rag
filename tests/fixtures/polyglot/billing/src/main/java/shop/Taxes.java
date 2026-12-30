package shop;

record Tax(int percent) {}

final class Taxes {
    static int withTax(int amount) {
        return amount + amount / 5;
    }
}
