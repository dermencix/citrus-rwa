//! Matching rules of the engine (ADR-0009 and the M7.2 contract rules).
#![allow(clippy::many_single_char_names)] // traders a, b, c and the engine e read best short

mod common;

use alloy_primitives::{B256, U256};
use citrus_engine::engine::{CancelSource, Command, Culprit, Event, ExpiryReason, Reject, Status};
use common::*;

fn u(n: u128) -> U256 {
    U256::from(n)
}

struct Traders {
    a: alloy_signer_local::PrivateKeySigner,
    b: alloy_signer_local::PrivateKeySigner,
    c: alloy_signer_local::PrivateKeySigner,
}

fn traders() -> Traders {
    Traders {
        a: signer(4),
        b: signer(5),
        c: signer(6),
    }
}

impl Traders {
    fn keys(&self) -> Vec<&alloy_signer_local::PrivateKeySigner> {
        vec![&self.a, &self.b, &self.c]
    }
}

fn status(e: &citrus_engine::engine::Engine, o: &citrus_engine::order::Order) -> (Status, U256, U256) {
    let s = e.order(&e.order_hash(o)).expect("known order");
    (s.status, s.filled, s.remaining)
}

#[test]
fn price_time_priority_and_maker_price() {
    let t = traders();
    let mut e = engine();
    let (a, b, c) = (t.a.address(), t.b.address(), t.c.address());
    let ask1 = ask(a, 2_000, P25 + TICK, 1); // worse price, oldest
    let ask2 = ask(b, 2_000, P25, 2); // best price
    let ask3 = ask(a, 2_000, P25, 3); // best price, younger
    for o in [&ask1, &ask2, &ask3] {
        place(&mut e, o, &t.keys());
    }
    // A bid for 5 kg at 25.01 takes 25.00 (oldest first), then 25.01.
    let events = place(&mut e, &bid(c, 5_000, P25 + TICK, 4), &t.keys());
    assert_eq!(
        fills(&events),
        [
            (b, c, u(2_000), u(P25)),
            (a, c, u(2_000), u(P25)),
            (a, c, u(1_000), u(P25 + TICK))
        ]
    );
    assert_eq!(status(&e, &ask1), (Status::Open, u(1_000), u(1_000)));
    assert_eq!(status(&e, &ask2).0, Status::Filled);
    let lvl = e.levels(U256::from(LOT), false, 10).unwrap();
    assert_eq!(
        (lvl[0].price_per_gram, lvl[0].grams, lvl[0].orders),
        (u(P25 + TICK), u(1_000), 1)
    );
    e.check_invariants().unwrap();
}

#[test]
fn taker_rests_its_remainder_and_keeps_its_price_improvement() {
    let t = traders();
    let mut e = engine();
    place(&mut e, &ask(t.a.address(), 1_000, P25, 1), &t.keys());
    let b = bid(t.b.address(), 3_000, P25 + 5 * TICK, 2);
    let events = place(&mut e, &b, &t.keys());
    assert_eq!(fills(&events)[0].3, u(P25), "trades at the maker's price");
    assert!(matches!(events.last(), Some(Event::Rested { remaining, .. }) if *remaining == u(2_000)));
    assert_eq!(status(&e, &b), (Status::Open, u(1_000), u(2_000)));
    let bids = e.levels(U256::from(LOT), true, 10).unwrap();
    assert_eq!(bids[0].price_per_gram, u(P25 + 5 * TICK));
    e.check_invariants().unwrap();
}

#[test]
fn fee_preview_is_the_taker_fee() {
    let t = traders();
    let mut e = engine();
    place(&mut e, &ask(t.a.address(), 10_000, P25, 1), &t.keys());
    let events = place(&mut e, &bid(t.b.address(), 10_000, P25, 2), &t.keys());
    let Some(Event::Filled { fee_preview, .. }) = events.iter().find(|ev| matches!(ev, Event::Filled { .. }))
    else {
        panic!("no fill")
    };
    assert_eq!(*fee_preview, u(P25 * 10_000 / 100));
}

#[test]
fn a_fee_change_reaches_the_fills_that_follow() {
    // M7 review: the chain's `FeeSet` arrives as a logged `SetFee`; fills after it are previewed at
    // the new rate, fills before keep theirs (a replay reproduces both).
    let t = traders();
    let mut e = engine();
    assert_eq!(e.state().fee_bps, 100);
    assert_eq!(
        e.apply(&Command::SetFee { fee_bps: 100 }),
        Err(Reject::FeeUnchanged { fee_bps: 100 })
    );
    assert_eq!(
        e.apply(&Command::SetFee { fee_bps: 1_001 }),
        Err(Reject::InvalidFee { fee_bps: 1_001 })
    );
    let before = e.state().clone();
    assert!(e.apply(&Command::SetFee { fee_bps: 1_001 }).is_err());
    assert_eq!(e.state(), &before); // a rejected command changes nothing

    place(&mut e, &ask(t.a.address(), 20_000, P25, 1), &t.keys());
    let first = place(&mut e, &bid(t.b.address(), 10_000, P25, 2), &t.keys());
    let applied = e.apply(&Command::SetFee { fee_bps: 200 }).unwrap();
    assert_eq!(applied.events, vec![Event::FeeSet { fee_bps: 200 }]);
    let second = place(&mut e, &bid(t.b.address(), 10_000, P25, 3), &t.keys());
    let preview = |events: &[Event]| {
        events.iter().find_map(|ev| match ev {
            Event::Filled { fee_preview, .. } => Some(*fee_preview),
            _ => None,
        })
    };
    assert_eq!(preview(&first), Some(u(P25 * 10_000 / 100)));
    assert_eq!(preview(&second), Some(u(P25 * 10_000 * 2 / 100)));
    e.check_invariants().unwrap();
}

#[test]
fn post_only_that_would_cross_is_rejected_whole() {
    let t = traders();
    let mut e = engine();
    place(&mut e, &ask(t.a.address(), 1_000, P25, 1), &t.keys());
    let mut b = bid(t.b.address(), 1_000, P25, 2);
    b.post_only = true;
    let before = e.state().clone();
    assert_eq!(try_place(&mut e, &b, &t.keys()), Err(Reject::PostOnlyWouldCross));
    assert_eq!(e.state(), &before, "a rejection changes nothing");
    b.price_per_gram = u(P25 - TICK);
    let events = place(&mut e, &b, &t.keys());
    assert!(matches!(events.last(), Some(Event::Rested { .. })));
}

#[test]
fn self_trade_cancels_the_incoming_remainder() {
    let t = traders();
    let mut e = engine();
    let (a, b) = (t.a.address(), t.b.address());
    place(&mut e, &ask(b, 1_000, P25, 1), &t.keys());
    let own = ask(a, 1_000, P25 + TICK, 2);
    place(&mut e, &own, &t.keys());
    let incoming = bid(a, 3_000, P25 + TICK, 3);
    let events = place(&mut e, &incoming, &t.keys());
    assert_eq!(fills(&events), [(b, a, u(1_000), u(P25))]);
    assert!(events.iter().any(|ev| matches!(
        ev,
        Event::Cancelled { source: CancelSource::SelfTrade, remaining, .. } if *remaining == u(2_000)
    )));
    assert_eq!(status(&e, &incoming), (Status::Cancelled, u(1_000), u(2_000)));
    assert_eq!(status(&e, &own).0, Status::Open, "the resting order is untouched");
    e.check_invariants().unwrap();
}

#[test]
fn intake_rejections() {
    let t = traders();
    let mut e = engine();
    let a = t.a.address();
    let keys = t.keys();
    let mut o = ask(a, 1_000, P25, 1);
    o.side = 2;
    assert_eq!(try_place(&mut e, &o, &keys), Err(Reject::InvalidSide));
    assert_eq!(
        try_place(&mut e, &ask(a, 1_000, P25 + 1, 1), &keys),
        Err(Reject::InvalidPriceTick)
    );
    assert_eq!(
        try_place(&mut e, &ask(a, 1_000, 0, 1), &keys),
        Err(Reject::InvalidPriceTick)
    );
    assert_eq!(
        try_place(&mut e, &ask(a, 999, P25, 1), &keys),
        Err(Reject::OrderTooSmall)
    );
    let mut huge = ask(a, 1_000, P25, 1);
    huge.amount = U256::MAX;
    assert_eq!(try_place(&mut e, &huge, &keys), Err(Reject::ValueOverflow));
    let mut wrong_lot = ask(a, 1_000, P25, 1);
    wrong_lot.lot_id = u(9);
    assert_eq!(try_place(&mut e, &wrong_lot, &keys), Err(Reject::UnknownLot));
    let mut future_epoch = ask(a, 1_000, P25, 1);
    future_epoch.epoch = 1;
    assert_eq!(
        try_place(&mut e, &future_epoch, &keys),
        Err(Reject::StaleEpoch { order: 1, current: 0 })
    );

    // Signed by another key, or by the right key for another order.
    let good = ask(a, 1_000, P25, 1);
    let forged = sign(&e, &good, &t.b);
    assert_eq!(
        e.apply(&Command::PlaceOrder {
            order: good.clone(),
            signature: forged
        })
        .map(|_| ()),
        Err(Reject::InvalidSignature)
    );
    let other = sign(&e, &ask(a, 1_000, P25, 2), &t.a);
    assert_eq!(
        e.apply(&Command::PlaceOrder {
            order: good.clone(),
            signature: other
        })
        .map(|_| ()),
        Err(Reject::InvalidSignature)
    );
    assert_eq!(
        e.apply(&Command::PlaceOrder {
            order: good.clone(),
            signature: vec![1, 2, 3]
        })
        .map(|_| ()),
        Err(Reject::InvalidSignature)
    );
    assert_eq!(e.state().last_seq, 1, "only RegisterLot was logged");

    place(&mut e, &good, &keys);
    assert_eq!(try_place(&mut e, &good, &keys), Err(Reject::DuplicateOrder));
}

#[test]
fn order_and_lot_expiry_on_day_change() {
    let t = traders();
    let mut e = engine();
    let mut short = bid(t.a.address(), 1_000, P25, 1);
    short.valid_until_day = 5;
    let long = bid(t.b.address(), 1_000, P25 - TICK, 2);
    place(&mut e, &short, &t.keys());
    place(&mut e, &long, &t.keys());
    e.apply(&Command::AdvanceDay { day: 5 }).unwrap();
    assert_eq!(status(&e, &short).0, Status::Open, "valid on its last day");
    let events = e.apply(&Command::AdvanceDay { day: 6 }).unwrap().events;
    assert!(events.iter().any(|ev| matches!(
        ev,
        Event::Expired {
            reason: ExpiryReason::ValidUntil,
            ..
        }
    )));
    assert_eq!(status(&e, &short).0, Status::Expired);
    let mut late = bid(t.a.address(), 1_000, P25, 3);
    late.valid_until_day = 5;
    assert_eq!(
        try_place(&mut e, &late, &t.keys()),
        Err(Reject::OrderExpired {
            valid_until: 5,
            today: 6
        })
    );
    assert_eq!(
        e.apply(&Command::AdvanceDay { day: 6 }).map(|_| ()),
        Err(Reject::DayNotInFuture { day: 6, today: 6 })
    );

    e.apply(&Command::AdvanceDay { day: EXPIRY }).unwrap();
    assert_eq!(
        status(&e, &long).0,
        Status::Open,
        "the lot is valid on its last day"
    );
    let events = e.apply(&Command::AdvanceDay { day: EXPIRY + 1 }).unwrap().events;
    assert!(events.iter().any(|ev| matches!(
        ev,
        Event::Expired {
            reason: ExpiryReason::LotExpired,
            ..
        }
    )));
    assert!(events.iter().any(|ev| matches!(ev, Event::LotClosed { .. })));
    assert_eq!(
        try_place(&mut e, &bid(t.a.address(), 1_000, P25, 4), &t.keys()),
        Err(Reject::LotClosed)
    );
    e.check_invariants().unwrap();
}

#[test]
fn register_lot_rules() {
    let mut e = engine();
    assert_eq!(
        e.apply(&Command::RegisterLot {
            lot_id: u(1),
            expiry_day: 90
        })
        .map(|_| ()),
        Err(Reject::LotExists)
    );
    e.apply(&Command::AdvanceDay { day: 10 }).unwrap();
    assert_eq!(
        e.apply(&Command::RegisterLot {
            lot_id: u(2),
            expiry_day: 9
        })
        .map(|_| ()),
        Err(Reject::LotAlreadyExpired)
    );
    e.apply(&Command::RegisterLot {
        lot_id: u(2),
        expiry_day: 10,
    })
    .unwrap();
}

#[test]
fn epoch_change_expires_older_orders_only() {
    let t = traders();
    let mut e = engine();
    let mine = bid(t.a.address(), 1_000, P25, 1);
    let theirs = bid(t.b.address(), 1_000, P25, 2);
    place(&mut e, &mine, &t.keys());
    place(&mut e, &theirs, &t.keys());
    let events = e
        .apply(&Command::EpochChanged {
            trader: t.a.address(),
            epoch: 1,
        })
        .unwrap()
        .events;
    assert!(events.iter().any(|ev| matches!(
        ev,
        Event::Expired {
            reason: ExpiryReason::Epoch,
            ..
        }
    )));
    assert_eq!(status(&e, &mine).0, Status::Expired);
    assert_eq!(status(&e, &theirs).0, Status::Open);
    assert_eq!(
        e.apply(&Command::EpochChanged {
            trader: t.a.address(),
            epoch: 1
        })
        .map(|_| ()),
        Err(Reject::EpochNotIncreasing { epoch: 1, current: 1 })
    );
    let mut next = bid(t.a.address(), 1_000, P25, 3);
    assert_eq!(
        try_place(&mut e, &next, &t.keys()),
        Err(Reject::StaleEpoch { order: 0, current: 1 })
    );
    next.epoch = 1;
    place(&mut e, &next, &t.keys());
    e.check_invariants().unwrap();
}

#[test]
fn cancels_in_the_engine_and_on_chain() {
    let t = traders();
    let mut e = engine();
    let o = ask(t.a.address(), 1_000, P25, 1);
    place(&mut e, &o, &t.keys());
    let h = e.order_hash(&o);
    e.apply(&Command::Cancel { order_hash: h }).unwrap();
    assert_eq!(status(&e, &o).0, Status::Cancelled);
    assert_eq!(
        e.apply(&Command::Cancel { order_hash: h }).map(|_| ()),
        Err(Reject::OrderNotOpen)
    );
    assert_eq!(
        e.apply(&Command::Cancel {
            order_hash: B256::ZERO
        })
        .map(|_| ()),
        Err(Reject::UnknownOrder)
    );

    // Cancelled on chain before the engine saw it: never accepted.
    let unseen = ask(t.a.address(), 1_000, P25, 2);
    let events = e
        .apply(&Command::CancelOnChain {
            order_hash: e.order_hash(&unseen),
        })
        .unwrap()
        .events;
    assert!(matches!(events[..], [Event::CancelNoted { .. }]));
    assert_eq!(
        try_place(&mut e, &unseen, &t.keys()),
        Err(Reject::CancelledOnChain)
    );
    assert_eq!(
        e.apply(&Command::CancelOnChain {
            order_hash: e.order_hash(&unseen)
        })
        .map(|_| ()),
        Err(Reject::AlreadyCancelledOnChain)
    );

    // An open order cancelled on chain leaves the book.
    let open = ask(t.a.address(), 1_000, P25, 3);
    place(&mut e, &open, &t.keys());
    let events = e
        .apply(&Command::CancelOnChain {
            order_hash: e.order_hash(&open),
        })
        .unwrap()
        .events;
    assert!(matches!(
        events[..],
        [Event::Cancelled {
            source: CancelSource::Chain,
            ..
        }]
    ));
    e.check_invariants().unwrap();
}

fn first_fill_id(events: &[Event]) -> u64 {
    events
        .iter()
        .find_map(|ev| match ev {
            Event::Filled { fill_id, .. } => Some(*fill_id),
            _ => None,
        })
        .expect("a fill")
}

#[test]
fn busted_fill_taker_at_fault_maker_keeps_its_place() {
    let t = traders();
    let mut e = engine();
    let (a, b, c) = (t.a.address(), t.b.address(), t.c.address());
    let old = ask(a, 2_000, P25, 1);
    place(&mut e, &old, &t.keys());
    let taker = bid(b, 2_000, P25, 2);
    let fill_id = first_fill_id(&place(&mut e, &taker, &t.keys()));
    // A younger ask at the same price arrives after the fill.
    let young = ask(c, 2_000, P25, 3);
    place(&mut e, &young, &t.keys());

    let events = e
        .apply(&Command::BustFill {
            fill_id,
            culprit: Culprit::Taker,
        })
        .unwrap()
        .events;
    assert!(events.iter().any(|ev| matches!(ev, Event::Stale { .. })));
    assert_eq!(status(&e, &taker), (Status::Stale, u(0), u(2_000)));
    assert_eq!(status(&e, &old), (Status::Open, u(0), u(2_000)));

    // The restored ask is ahead of the younger one.
    let events = place(&mut e, &bid(b, 2_000, P25, 4), &t.keys());
    assert_eq!(fills(&events), [(a, b, u(2_000), u(P25))]);
    assert_eq!(
        e.apply(&Command::BustFill {
            fill_id,
            culprit: Culprit::Taker
        })
        .map(|_| ()),
        Err(Reject::FillAlreadyBusted)
    );
    assert_eq!(
        e.apply(&Command::BustFill {
            fill_id: 99,
            culprit: Culprit::None
        })
        .map(|_| ()),
        Err(Reject::UnknownFill)
    );
    e.check_invariants().unwrap();
}

#[test]
fn busted_fill_restored_order_trades_with_younger_crossing_orders() {
    let t = traders();
    let mut e = engine();
    let (a, b, c) = (t.a.address(), t.b.address(), t.c.address());
    // b's bid is filled by a; later c rests an ask below it (no bid left to take it).
    let resting_bid = bid(b, 1_000, P25 + 2 * TICK, 1);
    place(&mut e, &resting_bid, &t.keys());
    let fill_id = first_fill_id(&place(&mut e, &ask(a, 1_000, P25, 2), &t.keys()));
    let young_ask = ask(c, 1_000, P25 + TICK, 3);
    place(&mut e, &young_ask, &t.keys());

    // a was at fault: b's bid comes back and crosses c's younger ask; it trades at b's price.
    let events = e
        .apply(&Command::BustFill {
            fill_id,
            culprit: Culprit::Taker,
        })
        .unwrap()
        .events;
    assert_eq!(fills(&events), [(b, c, u(1_000), u(P25 + 2 * TICK))]);
    assert_eq!(status(&e, &young_ask).0, Status::Filled);
    e.check_invariants().unwrap();
}

#[test]
fn busted_fill_without_culprit_puts_both_back() {
    let t = traders();
    let mut e = engine();
    let maker = ask(t.a.address(), 1_000, P25, 1);
    place(&mut e, &maker, &t.keys());
    let taker = bid(t.b.address(), 1_000, P25, 2);
    let fill_id = first_fill_id(&place(&mut e, &taker, &t.keys()));
    let events = e
        .apply(&Command::BustFill {
            fill_id,
            culprit: Culprit::None,
        })
        .unwrap()
        .events;
    // Both come back and meet again: the same pair, maker first, as a new fill.
    assert_eq!(fills(&events), [(t.a.address(), t.b.address(), u(1_000), u(P25))]);
    assert_eq!(status(&e, &maker).0, Status::Filled);
    e.check_invariants().unwrap();
}

#[test]
fn busted_fill_does_not_revive_a_dead_order() {
    let t = traders();
    let mut e = engine();
    let mut maker = ask(t.a.address(), 1_000, P25, 1);
    maker.valid_until_day = 3;
    place(&mut e, &maker, &t.keys());
    let fill_id = first_fill_id(&place(&mut e, &bid(t.b.address(), 1_000, P25, 2), &t.keys()));
    e.apply(&Command::AdvanceDay { day: 4 }).unwrap();
    let events = e
        .apply(&Command::BustFill {
            fill_id,
            culprit: Culprit::Taker,
        })
        .unwrap()
        .events;
    assert!(events.iter().any(|ev| matches!(
        ev,
        Event::Expired {
            reason: ExpiryReason::ValidUntil,
            ..
        }
    )));
    assert_eq!(status(&e, &maker), (Status::Expired, u(0), u(1_000)));
    e.check_invariants().unwrap();
}

#[test]
fn commands_and_events_round_trip_as_json() {
    let t = traders();
    let mut e = engine();
    let o = ask(t.a.address(), 1_000, P25, 1);
    let cmd = Command::PlaceOrder {
        signature: sign(&e, &o, &t.a),
        order: o,
    };
    let json = serde_json::to_value(&cmd).unwrap();
    assert_eq!(json["type"], "place_order");
    assert_eq!(json["order"]["pricePerGram"], P25.to_string());
    assert_eq!(serde_json::from_value::<Command>(json).unwrap(), cmd);
    let events = e.apply(&cmd).unwrap().events;
    let back: Vec<Event> = serde_json::from_value(serde_json::to_value(&events).unwrap()).unwrap();
    assert_eq!(back, events);
    let day = serde_json::from_str::<Command>(r#"{"type":"advance_day","day":3}"#).unwrap();
    assert_eq!(day, Command::AdvanceDay { day: 3 });
    assert!(serde_json::from_str::<Command>(r#"{"type":"register_lot","lot_id":7,"expiry_day":3}"#).is_err());
}
