use std::fmt;

/// A price in cents.
#[derive(Debug, Clone)]
pub struct Price {
    cents: i64,
}

pub enum Discount {
    None,
    Percent(u8),
}

pub trait Priced {
    fn price(&self) -> Price;

    fn is_free(&self) -> bool {
        self.price().cents == 0
    }
}

impl Price {
    pub fn new(cents: i64) -> Self {
        Price { cents }
    }

    /// Applies a discount.
    #[inline]
    pub fn discounted(&self, discount: &Discount) -> Price {
        Price::new(apply(self.cents, discount))
    }
}

impl fmt::Display for Price {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "{}", self.cents)
    }
}

fn apply(cents: i64, discount: &Discount) -> i64 {
    match discount {
        Discount::None => cents,
        Discount::Percent(p) => cents - cents * (*p as i64) / 100,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn free_stays_free() {
        assert_eq!(apply(0, &Discount::Percent(10)), 0);
    }
}
