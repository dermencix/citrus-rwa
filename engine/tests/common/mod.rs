//! Test helpers: engines, orders and keys. Traders are Anvil's public test mnemonic accounts.
#![allow(dead_code)]

use alloy_primitives::{Address, U256, address};
use alloy_signer::SignerSync;
use alloy_signer_local::{MnemonicBuilder, PrivateKeySigner, coins_bip39::English};
use citrus_engine::engine::{Command, Config, Engine, Event};
use citrus_engine::order::{self, BUY, Order, SELL};

pub const MNEMONIC: &str = "test test test test test test test test test test test junk";
pub const CONTRACT: Address = address!("000000000000000000000000000000000000c175");
pub const LOT: u64 = 1;
pub const EXPIRY: u32 = 60;
/// 25 SIM/kg in wei per gram.
pub const P25: u128 = 25_000_000_000_000_000;
pub const TICK: u128 = 10_000_000_000_000;

pub fn signer(index: u32) -> PrivateKeySigner {
    MnemonicBuilder::<English>::default()
        .phrase(MNEMONIC)
        .index(index)
        .unwrap()
        .build()
        .unwrap()
}

pub fn config(verify: bool) -> Config {
    Config {
        domain: order::domain(31_337, CONTRACT),
        fee_bps: 100,
        verify_signatures: verify,
    }
}

/// A verifying engine with lot 1 registered (expiry day 60).
pub fn engine() -> Engine {
    let mut e = Engine::new(config(true));
    e.apply(&Command::RegisterLot {
        lot_id: U256::from(LOT),
        expiry_day: EXPIRY,
    })
    .unwrap();
    e
}

pub fn order(trader: Address, side: u8, grams: u64, price: u128, salt: u64) -> Order {
    Order {
        trader,
        side,
        lot_id: U256::from(LOT),
        amount: U256::from(grams),
        price_per_gram: U256::from(price),
        valid_until_day: u32::MAX,
        epoch: 0,
        salt: U256::from(salt),
        post_only: false,
    }
}

pub fn bid(trader: Address, grams: u64, price: u128, salt: u64) -> Order {
    order(trader, BUY, grams, price, salt)
}

pub fn ask(trader: Address, grams: u64, price: u128, salt: u64) -> Order {
    order(trader, SELL, grams, price, salt)
}

pub fn sign(e: &Engine, o: &Order, key: &PrivateKeySigner) -> Vec<u8> {
    key.sign_hash_sync(&e.order_hash(o)).unwrap().as_bytes().to_vec()
}

/// Places an order signed by its trader (who must be one of `keys`).
pub fn place(e: &mut Engine, o: &Order, keys: &[&PrivateKeySigner]) -> Vec<Event> {
    try_place(e, o, keys).unwrap_or_else(|r| panic!("rejected: {r}"))
}

pub fn try_place(
    e: &mut Engine,
    o: &Order,
    keys: &[&PrivateKeySigner],
) -> Result<Vec<Event>, citrus_engine::engine::Reject> {
    let key = keys
        .iter()
        .find(|k| k.address() == o.trader)
        .expect("a key for the trader");
    let signature = sign(e, o, key);
    e.apply(&Command::PlaceOrder {
        order: o.clone(),
        signature,
    })
    .map(|a| a.events)
}

/// (maker trader, taker trader, grams, price) of every fill event.
pub fn fills(events: &[Event]) -> Vec<(Address, Address, U256, U256)> {
    events
        .iter()
        .filter_map(|ev| match ev {
            Event::Filled {
                maker_side,
                buyer,
                seller,
                amount,
                price_per_gram,
                ..
            } => {
                let (maker, taker) = if *maker_side == BUY {
                    (*buyer, *seller)
                } else {
                    (*seller, *buyer)
                };
                Some((maker, taker, *amount, *price_per_gram))
            }
            _ => None,
        })
        .collect()
}

/// Registers a lot, places three signed orders (one fill), moves the day, busts the fill: six
/// logged commands. A seventh, rejected one is not logged.
pub async fn play<L: citrus_engine::log::EventLog>(service: &citrus_engine::service::Service<L>) {
    use citrus_engine::engine::Culprit;
    use citrus_engine::service::SubmitError;

    let (a, b) = (signer(4), signer(5));
    service
        .submit(Command::RegisterLot {
            lot_id: U256::from(LOT),
            expiry_day: EXPIRY,
        })
        .await
        .unwrap();
    let e = service.read(Clone::clone).await;
    for (o, key) in [
        (ask(a.address(), 3_000, P25, 1), &a),
        (bid(b.address(), 1_000, P25, 2), &b),
        (bid(b.address(), 1_000, P25 - TICK, 3), &b),
    ] {
        let signature = sign(&e, &o, key);
        service
            .submit(Command::PlaceOrder { order: o, signature })
            .await
            .unwrap();
    }
    service.submit(Command::AdvanceDay { day: 2 }).await.unwrap();
    service
        .submit(Command::BustFill {
            fill_id: 0,
            culprit: Culprit::Taker,
        })
        .await
        .unwrap();
    assert!(matches!(
        service.submit(Command::AdvanceDay { day: 2 }).await,
        Err(SubmitError::Rejected(_))
    ));
}
