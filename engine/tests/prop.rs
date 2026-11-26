//! Random command sequences (proptest): the invariants hold after every step, a naive reference
//! matcher finds the same fills, and the same commands always give the same events and state.
//! Signatures are not checked here (no keys for random traders); `vector.rs` and `matching.rs`
//! cover that path.

mod common;

use alloy_primitives::{Address, B256, U256};
use citrus_engine::engine::{Command, Culprit, Engine, Event, Status};
use citrus_engine::order::{BUY, Order, SELL};
use proptest::prelude::*;

const TRADERS: usize = 4;
const LOTS: [(u64, u32); 2] = [(1, 20), (2, 40)];

fn trader(i: usize) -> Address {
    Address::with_last_byte(u8::try_from(i + 1).unwrap())
}

#[derive(Clone, Debug)]
enum Op {
    Place {
        trader: usize,
        buy: bool,
        lot: usize,
        grams: u64,
        ticks: u64,
        until: Option<u32>,
        post_only: bool,
        stale: bool,
    },
    Cancel {
        pick: usize,
    },
    CancelOnChain {
        pick: usize,
    },
    Advance {
        days: u32,
    },
    Epoch {
        trader: usize,
    },
    Bust {
        pick: usize,
        culprit: u8,
    },
    /// The chain's fee changes (M7 review): fills after it are previewed at the new rate.
    Fee {
        fee_bps: u16,
    },
}

fn op() -> impl Strategy<Value = Op> {
    prop_oneof![
        8 => (0..TRADERS, any::<bool>(), 0..LOTS.len(), 500u64..6_000, 2_490u64..2_511, prop::option::weighted(0.5, 0u32..12), prop::bool::weighted(0.15), prop::bool::weighted(0.05))
            .prop_map(|(trader, buy, lot, grams, ticks, until, post_only, stale)| Op::Place { trader, buy, lot, grams, ticks, until, post_only, stale }),
        2 => any::<usize>().prop_map(|pick| Op::Cancel { pick }),
        1 => any::<usize>().prop_map(|pick| Op::CancelOnChain { pick }),
        1 => (1u32..4).prop_map(|days| Op::Advance { days }),
        1 => (0..TRADERS).prop_map(|trader| Op::Epoch { trader }),
        2 => (any::<usize>(), 0u8..3).prop_map(|(pick, culprit)| Op::Bust { pick, culprit }),
        1 => prop_oneof![Just(0u16), Just(100), Just(250), Just(1_000), Just(1_001)].prop_map(|fee_bps| Op::Fee { fee_bps }),
    ]
}

fn new_engine() -> Engine {
    let mut e = Engine::new(common::config(false));
    for (lot, expiry) in LOTS {
        e.apply(&Command::RegisterLot {
            lot_id: U256::from(lot),
            expiry_day: expiry,
        })
        .unwrap();
    }
    e
}

/// Turns an op into a command against the engine's current state (picks known orders and fills).
fn command(e: &Engine, op: &Op, salt: usize) -> Command {
    let s = e.state();
    let hashes: Vec<B256> = s.orders.keys().copied().collect();
    let pick_hash = |pick: usize| {
        if hashes.is_empty() {
            B256::ZERO
        } else {
            hashes[pick % hashes.len()]
        }
    };
    match *op {
        Op::Place {
            trader: t,
            buy,
            lot,
            grams,
            ticks,
            until,
            post_only,
            stale,
        } => {
            let who = trader(t);
            let epoch = s.epochs.get(&who).copied().unwrap_or(0) + u64::from(stale);
            Command::PlaceOrder {
                order: Order {
                    trader: who,
                    side: if buy { BUY } else { SELL },
                    lot_id: U256::from(LOTS[lot].0),
                    amount: U256::from(grams),
                    price_per_gram: U256::from(ticks) * U256::from(10_000_000_000_000u64),
                    valid_until_day: until.map_or(u32::MAX, |d| s.day + d),
                    epoch,
                    salt: U256::from(salt),
                    post_only,
                },
                signature: Vec::new(),
            }
        }
        Op::Cancel { pick } => Command::Cancel {
            order_hash: pick_hash(pick),
        },
        Op::CancelOnChain { pick } => Command::CancelOnChain {
            order_hash: pick_hash(pick),
        },
        Op::Advance { days } => Command::AdvanceDay { day: s.day + days },
        Op::Epoch { trader: t } => Command::EpochChanged {
            trader: trader(t),
            epoch: s.epochs.get(&trader(t)).copied().unwrap_or(0) + 1,
        },
        Op::Bust { pick, culprit } => {
            let ids: Vec<u64> = s.fills.keys().copied().collect();
            Command::BustFill {
                fill_id: if ids.is_empty() { 0 } else { ids[pick % ids.len()] },
                culprit: [Culprit::Maker, Culprit::Taker, Culprit::None][usize::from(culprit)],
            }
        }
        Op::Fee { fee_bps } => Command::SetFee { fee_bps },
    }
}

/// Runs the ops; returns every command tried (with its outcome) and the applied ones.
/// Every command tried, with its events (`None`: rejected).
type Trace = Vec<(Command, Option<Vec<Event>>)>;

fn run(ops: &[Op]) -> (Engine, Trace) {
    let mut e = new_engine();
    let mut trace = Vec::new();
    for (i, op) in ops.iter().enumerate() {
        let cmd = command(&e, op, i);
        let out = e.apply(&cmd).ok().map(|a| a.events);
        if let Err(broken) = e.check_invariants() {
            panic!("after {cmd:?}: {broken}");
        }
        trace.push((cmd, out));
    }
    (e, trace)
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 256, ..ProptestConfig::default() })]

    /// Invariants after every step, and determinism: running the same commands again, or only
    /// the applied ones (what the log holds), gives the same events and the same state.
    #[test]
    fn invariants_and_replay(ops in prop::collection::vec(op(), 1..120)) {
        let (live, trace) = run(&ops);

        let mut again = new_engine();
        for (cmd, out) in &trace {
            prop_assert_eq!(&again.apply(cmd).ok().map(|a| a.events), out);
        }
        prop_assert_eq!(again.state(), live.state());

        let mut replayed = new_engine();
        for (cmd, out) in trace.iter().filter(|(_, out)| out.is_some()) {
            let events = replayed.apply(cmd).map(|a| a.events).ok();
            prop_assert_eq!(events.as_ref(), out.as_ref());
        }
        prop_assert_eq!(replayed.state(), live.state());
    }

    /// Places, cancels and day changes only: a naive matcher over a flat list finds the same fills.
    #[test]
    fn matches_the_reference_model(ops in prop::collection::vec(op().prop_filter("model ops", |o| matches!(o, Op::Place { .. } | Op::Cancel { .. } | Op::Advance { .. })), 1..150)) {
        let mut e = new_engine();
        let mut model = Model::default();
        for (i, op) in ops.iter().enumerate() {
            let op = match op {
                Op::Place { trader, buy, lot, grams, ticks, until, post_only, .. } => Op::Place {
                    trader: *trader, buy: *buy, lot: *lot, grams: (*grams).max(1_000), ticks: *ticks,
                    until: *until, post_only: *post_only, stale: false,
                },
                other => other.clone(),
            };
            let cmd = command(&e, &op, i);
            let got = e.apply(&cmd).ok().map(|a| fill_tuples(&a.events));
            let want = model.apply(&e, &cmd);
            prop_assert_eq!(got, want, "command {:?}", cmd);
        }
    }
}

type FillTuple = (B256, B256, U256, U256);

fn fill_tuples(events: &[Event]) -> Vec<FillTuple> {
    events
        .iter()
        .filter_map(|ev| match ev {
            Event::Filled {
                maker_hash,
                taker_hash,
                amount,
                price_per_gram,
                ..
            } => Some((*maker_hash, *taker_hash, *amount, *price_per_gram)),
            _ => None,
        })
        .collect()
}

#[derive(Clone)]
struct MOrder {
    hash: B256,
    trader: Address,
    lot: U256,
    buy: bool,
    price: U256,
    seq: u64,
    remaining: U256,
    until: u32,
}

/// The reference: a flat list scanned and sorted on every step.
#[derive(Default)]
struct Model {
    day: u32,
    seq: u64,
    resting: Vec<MOrder>,
    seen: Vec<B256>,
}

impl Model {
    fn lot_open(&self, lot: U256) -> bool {
        LOTS.iter()
            .any(|&(id, expiry)| U256::from(id) == lot && expiry >= self.day)
    }

    /// Fills of the command, or `None` if it would be rejected.
    fn apply(&mut self, e: &Engine, cmd: &Command) -> Option<Vec<FillTuple>> {
        match cmd {
            Command::AdvanceDay { day } => {
                self.day = *day;
                let day = self.day;
                let open: Vec<bool> = self.resting.iter().map(|o| self.lot_open(o.lot)).collect();
                let mut keep = open.into_iter();
                self.resting.retain(|o| keep.next().unwrap() && o.until >= day);
                Some(Vec::new())
            }
            Command::Cancel { order_hash } => {
                let before = self.resting.len();
                self.resting.retain(|o| o.hash != *order_hash);
                (self.resting.len() < before).then(Vec::new)
            }
            Command::PlaceOrder { order, .. } => {
                let hash = e.order_hash(order);
                if self.seen.contains(&hash)
                    || order.valid_until_day < self.day
                    || !self.lot_open(order.lot_id)
                {
                    return None;
                }
                let buy = order.side == BUY;
                let crossing = |o: &MOrder| {
                    o.lot == order.lot_id
                        && o.buy != buy
                        && if buy {
                            order.price_per_gram >= o.price
                        } else {
                            order.price_per_gram <= o.price
                        }
                };
                if order.post_only && self.resting.iter().any(crossing) {
                    return None;
                }
                self.seen.push(hash);
                let mut taker = MOrder {
                    hash,
                    trader: order.trader,
                    lot: order.lot_id,
                    buy,
                    price: order.price_per_gram,
                    seq: self.seq,
                    remaining: order.amount,
                    until: order.valid_until_day,
                };
                self.seq += 1;
                let mut out = Vec::new();
                loop {
                    let mut candidates: Vec<usize> = (0..self.resting.len())
                        .filter(|&i| crossing(&self.resting[i]))
                        .collect();
                    candidates.sort_by(|&x, &y| {
                        let (a, b) = (&self.resting[x], &self.resting[y]);
                        let by_price = if buy {
                            a.price.cmp(&b.price)
                        } else {
                            b.price.cmp(&a.price)
                        };
                        by_price.then(a.seq.cmp(&b.seq))
                    });
                    let Some(&best) = candidates.first() else { break };
                    if self.resting[best].trader == taker.trader {
                        taker.remaining = U256::ZERO; // self-trade: remainder cancelled
                        break;
                    }
                    let amount = taker.remaining.min(self.resting[best].remaining);
                    out.push((self.resting[best].hash, hash, amount, self.resting[best].price));
                    taker.remaining -= amount;
                    self.resting[best].remaining -= amount;
                    if self.resting[best].remaining.is_zero() {
                        self.resting.remove(best);
                    }
                    if taker.remaining.is_zero() {
                        break;
                    }
                }
                if !taker.remaining.is_zero() {
                    self.resting.push(taker);
                }
                Some(out)
            }
            _ => unreachable!("not a model op"),
        }
    }
}

#[test]
fn status_names_are_stable() {
    assert_eq!(serde_json::to_value(Status::Open).unwrap(), "open");
    assert_eq!(serde_json::to_value(Culprit::None).unwrap(), "none");
}
