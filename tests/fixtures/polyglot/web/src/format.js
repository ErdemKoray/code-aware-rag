"use strict";

const CURRENCY = "EUR";

function formatMoney(amount) {
  return `${round(amount)} ${CURRENCY}`;
}

const round = function (amount) {
  return Math.round(amount * 100) / 100;
};

class Cart {
  #items = [];

  add(item) {
    this.#items.push(item);
    return this.total();
  }

  total() {
    return formatMoney(this.#items.length);
  }

  clear = () => {
    this.#items = [];
  };
}

module.exports = { formatMoney, Cart };
