//! One lot's order book: resting orders keyed by price, then acceptance sequence number.
//!
//! The key holds no amounts, so an order keeps its place while it is partially filled, and a busted
//! fill can put an order back at its original priority (ADR-0009, "Bozulan eşleşme").

use std::cmp::Reverse;
use std::collections::BTreeMap;

use alloy_primitives::{B256, U256};

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Book {
    /// Best (highest) price first, then oldest.
    bids: BTreeMap<(Reverse<U256>, u64), B256>,
    /// Best (lowest) price first, then oldest.
    asks: BTreeMap<(U256, u64), B256>,
}

/// A resting order as the book sees it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Entry {
    pub price: U256,
    pub seq: u64,
    pub hash: B256,
}

impl Book {
    pub fn insert(&mut self, buy: bool, price: U256, seq: u64, hash: B256) {
        if buy {
            self.bids.insert((Reverse(price), seq), hash);
        } else {
            self.asks.insert((price, seq), hash);
        }
    }

    pub fn remove(&mut self, buy: bool, price: U256, seq: u64) -> bool {
        if buy {
            self.bids.remove(&(Reverse(price), seq)).is_some()
        } else {
            self.asks.remove(&(price, seq)).is_some()
        }
    }

    /// The best resting order on one side.
    pub fn best(&self, buy: bool) -> Option<Entry> {
        if buy {
            self.bids
                .iter()
                .next()
                .map(|(&(Reverse(price), seq), &hash)| Entry { price, seq, hash })
        } else {
            self.asks
                .iter()
                .next()
                .map(|(&(price, seq), &hash)| Entry { price, seq, hash })
        }
    }

    /// One side in priority order.
    pub fn side(&self, buy: bool) -> Vec<Entry> {
        if buy {
            self.bids
                .iter()
                .map(|(&(Reverse(price), seq), &hash)| Entry { price, seq, hash })
                .collect()
        } else {
            self.asks
                .iter()
                .map(|(&(price, seq), &hash)| Entry { price, seq, hash })
                .collect()
        }
    }

    pub fn len(&self) -> usize {
        self.bids.len() + self.asks.len()
    }

    pub fn is_empty(&self) -> bool {
        self.bids.is_empty() && self.asks.is_empty()
    }

    /// Every resting order, oldest first.
    pub fn by_seq(&self) -> Vec<Entry> {
        let mut all = self.side(true);
        all.extend(self.side(false));
        all.sort_by_key(|e| e.seq);
        all
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn h(n: u8) -> B256 {
        B256::repeat_byte(n)
    }

    #[test]
    fn best_is_price_then_time() {
        let mut book = Book::default();
        book.insert(true, U256::from(10), 3, h(3));
        book.insert(true, U256::from(11), 5, h(5));
        book.insert(true, U256::from(11), 4, h(4));
        book.insert(false, U256::from(12), 7, h(7));
        book.insert(false, U256::from(12), 6, h(6));
        assert_eq!(book.best(true).unwrap().hash, h(4));
        assert_eq!(book.best(false).unwrap().hash, h(6));
        let order: Vec<_> = book.side(true).iter().map(|e| e.seq).collect();
        assert_eq!(order, [4, 5, 3]);
        assert!(book.remove(true, U256::from(11), 4));
        assert!(!book.remove(true, U256::from(11), 4));
        assert_eq!(book.best(true).unwrap().hash, h(5));
        assert_eq!(
            book.by_seq().iter().map(|e| e.seq).collect::<Vec<_>>(),
            [3, 5, 6, 7]
        );
        assert_eq!(book.len(), 4);
    }
}
