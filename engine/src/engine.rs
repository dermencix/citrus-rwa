//! The matching engine as a pure state machine: `apply(command) -> events`.
//!
//! No I/O, no clock, no randomness, and only ordered collections: the same commands in the same
//! order always give the same events and the same state, which is what lets the service rebuild
//! the books from the event log (ADR-0009, "Determinizm"). Chain state reaches the engine only as
//! logged commands (`AdvanceDay`, `RegisterLot`, `EpochChanged`, `CancelOnChain`, `BustFill`,
//! `SetFee`).
//!
//! A rejected command changes nothing: every check runs before the first mutation.

use std::collections::{BTreeMap, BTreeSet};

use alloy_primitives::{Address, B256, U256};
use alloy_sol_types::Eip712Domain;
use serde::{Deserialize, Serialize};

use crate::book::{Book, Entry};
use crate::num;
use crate::order::{self, BUY, MIN_ORDER_GRAMS, Order, PRICE_TICK, SELL};

pub const BPS_DENOMINATOR: u64 = 10_000;
/// `CitrusSpotSettlement.MAX_FEE_BPS`.
pub const MAX_FEE_BPS: u16 = 1_000;

// ---------------------------------------------------------------------------------------------
// Commands, events, rejections
// ---------------------------------------------------------------------------------------------

/// Who is at fault for a fill that failed on chain (`FillFailed` reason, ADR-0009 M7.2 notes).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Culprit {
    Maker,
    Taker,
    /// Neither order (an operator or lot problem): both go back to the book.
    None,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum Command {
    /// A signed order, already checked by the API for balance and approval (M7.4).
    PlaceOrder {
        order: Order,
        #[serde(with = "num::hex_bytes")]
        signature: Vec<u8>,
    },
    /// The trader cancels in the engine (the API checks who asks, M7.4).
    Cancel {
        #[serde(with = "num::hash")]
        order_hash: B256,
    },
    /// `CitrusSpotSettlement.OrderCancelled` seen on chain.
    CancelOnChain {
        #[serde(with = "num::hash")]
        order_hash: B256,
    },
    /// `CitrusSpotSettlement.EpochIncremented` seen on chain.
    EpochChanged {
        #[serde(with = "num::addr")]
        trader: Address,
        #[serde(with = "num::dec_u64")]
        epoch: u64,
    },
    /// Opens the lot's book; `expiry_day` is the lot's last valid SimClock day (inclusive).
    RegisterLot {
        #[serde(with = "num::dec")]
        lot_id: U256,
        expiry_day: u32,
    },
    /// The SimClock moved to `day`.
    AdvanceDay { day: u32 },
    /// A fill did not settle on chain.
    BustFill {
        #[serde(with = "num::dec_u64")]
        fill_id: u64,
        culprit: Culprit,
    },
    /// `CitrusSpotSettlement.FeeSet` seen on chain: the taker fee of the fills that follow (their
    /// `fee_preview`; the chain charges its own rate at settlement). Logged like every chain fact,
    /// so a replay previews every fill at the rate it had (M7 review).
    SetFee { fee_bps: u16 },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CancelSource {
    User,
    Chain,
    /// The incoming order met the same trader's resting order (ADR-0009).
    SelfTrade,
    /// A post-only order would have been the taker when a busted fill put an older order back.
    PostOnly,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ExpiryReason {
    ValidUntil,
    LotExpired,
    Epoch,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Open,
    Filled,
    Cancelled,
    Expired,
    Stale,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum Event {
    Accepted {
        #[serde(with = "num::hash")]
        order_hash: B256,
        seq: u64,
        order: Order,
        #[serde(with = "num::hex_bytes")]
        signature: Vec<u8>,
    },
    Filled {
        #[serde(with = "num::dec_u64")]
        fill_id: u64,
        #[serde(with = "num::dec")]
        lot_id: U256,
        #[serde(with = "num::hash")]
        maker_hash: B256,
        #[serde(with = "num::hash")]
        taker_hash: B256,
        maker_side: u8,
        #[serde(with = "num::addr")]
        buyer: Address,
        #[serde(with = "num::addr")]
        seller: Address,
        #[serde(with = "num::dec")]
        amount: U256,
        #[serde(with = "num::dec")]
        price_per_gram: U256,
        /// What the contract will charge the taker (informative; the chain computes it).
        #[serde(with = "num::dec")]
        fee_preview: U256,
    },
    Rested {
        #[serde(with = "num::hash")]
        order_hash: B256,
        #[serde(with = "num::dec")]
        lot_id: U256,
        #[serde(with = "num::dec")]
        remaining: U256,
    },
    Cancelled {
        #[serde(with = "num::hash")]
        order_hash: B256,
        #[serde(with = "num::dec")]
        lot_id: U256,
        #[serde(with = "num::dec")]
        remaining: U256,
        source: CancelSource,
    },
    /// A chain cancellation of an order that is not open here (never seen, or already done):
    /// remembered so the order can never be accepted or put back.
    CancelNoted {
        #[serde(with = "num::hash")]
        order_hash: B256,
    },
    Expired {
        #[serde(with = "num::hash")]
        order_hash: B256,
        #[serde(with = "num::dec")]
        lot_id: U256,
        #[serde(with = "num::dec")]
        remaining: U256,
        reason: ExpiryReason,
    },
    FillBusted {
        #[serde(with = "num::dec_u64")]
        fill_id: u64,
        culprit: Culprit,
    },
    /// The order at fault in a busted fill; it leaves the book for good.
    Stale {
        #[serde(with = "num::hash")]
        order_hash: B256,
        #[serde(with = "num::dec")]
        lot_id: U256,
        #[serde(with = "num::dec_u64")]
        fill_id: u64,
    },
    /// The other order of a busted fill, back in the book at its original priority.
    Restored {
        #[serde(with = "num::hash")]
        order_hash: B256,
        #[serde(with = "num::dec")]
        lot_id: U256,
        #[serde(with = "num::dec")]
        remaining: U256,
    },
    LotRegistered {
        #[serde(with = "num::dec")]
        lot_id: U256,
        expiry_day: u32,
    },
    LotClosed {
        #[serde(with = "num::dec")]
        lot_id: U256,
    },
    DayAdvanced {
        day: u32,
    },
    EpochSet {
        #[serde(with = "num::addr")]
        trader: Address,
        #[serde(with = "num::dec_u64")]
        epoch: u64,
    },
    FeeSet {
        fee_bps: u16,
    },
}

impl Event {
    /// The lot an event concerns; `None` for global events (day, epoch, chain-cancel notes).
    pub fn lot_id(&self) -> Option<U256> {
        match self {
            Event::Accepted { order, .. } => Some(order.lot_id),
            Event::Filled { lot_id, .. }
            | Event::Rested { lot_id, .. }
            | Event::Cancelled { lot_id, .. }
            | Event::Expired { lot_id, .. }
            | Event::Stale { lot_id, .. }
            | Event::Restored { lot_id, .. }
            | Event::LotRegistered { lot_id, .. }
            | Event::LotClosed { lot_id } => Some(*lot_id),
            Event::CancelNoted { .. }
            | Event::FillBusted { .. }
            | Event::DayAdvanced { .. }
            | Event::EpochSet { .. }
            | Event::FeeSet { .. } => None,
        }
    }
}

/// Why a command was refused. A rejected command is not logged and changes nothing.
#[derive(Clone, Debug, PartialEq, Eq, thiserror::Error)]
pub enum Reject {
    #[error("side must be 0 (buy) or 1 (sell)")]
    InvalidSide,
    #[error("price must be a positive multiple of 0.01 SIM/kg (10^13 wei/g)")]
    InvalidPriceTick,
    #[error("an order is at least 1 kg (1000 g)")]
    OrderTooSmall,
    #[error("price x amount (with the fee) does not fit in 256 bits")]
    ValueOverflow,
    #[error("the signature does not recover to the trader")]
    InvalidSignature,
    #[error("this order was already received")]
    DuplicateOrder,
    #[error("this order was cancelled on chain")]
    CancelledOnChain,
    #[error("order epoch {order} is not the trader's current epoch {current}")]
    StaleEpoch { order: u64, current: u64 },
    #[error("the order's last day {valid_until} is before today {today}")]
    OrderExpired { valid_until: u32, today: u32 },
    #[error("unknown lot")]
    UnknownLot,
    #[error("the lot's book is closed")]
    LotClosed,
    #[error("a post-only order would trade at once")]
    PostOnlyWouldCross,
    #[error("unknown order")]
    UnknownOrder,
    #[error("the order is not open")]
    OrderNotOpen,
    #[error("already noted as cancelled on chain")]
    AlreadyCancelledOnChain,
    #[error("the lot is already registered")]
    LotExists,
    #[error("the lot expired before today")]
    LotAlreadyExpired,
    #[error("day {day} is not after today {today}")]
    DayNotInFuture { day: u32, today: u32 },
    #[error("epoch {epoch} is not above the trader's epoch {current}")]
    EpochNotIncreasing { epoch: u64, current: u64 },
    #[error("unknown fill")]
    UnknownFill,
    #[error("the fill was already busted")]
    FillAlreadyBusted,
    #[error("the fee is already {fee_bps} bps")]
    FeeUnchanged { fee_bps: u16 },
    #[error("fee {fee_bps} bps is over the contract's maximum")]
    InvalidFee { fee_bps: u16 },
}

impl Reject {
    /// Stable snake_case code for the HTTP API.
    pub fn code(&self) -> &'static str {
        match self {
            Reject::InvalidSide => "invalid_side",
            Reject::InvalidPriceTick => "invalid_price_tick",
            Reject::OrderTooSmall => "order_too_small",
            Reject::ValueOverflow => "value_overflow",
            Reject::InvalidSignature => "invalid_signature",
            Reject::DuplicateOrder => "duplicate_order",
            Reject::CancelledOnChain => "cancelled_on_chain",
            Reject::StaleEpoch { .. } => "stale_epoch",
            Reject::OrderExpired { .. } => "order_expired",
            Reject::UnknownLot => "unknown_lot",
            Reject::LotClosed => "lot_closed",
            Reject::PostOnlyWouldCross => "post_only_would_cross",
            Reject::UnknownOrder => "unknown_order",
            Reject::OrderNotOpen => "order_not_open",
            Reject::AlreadyCancelledOnChain => "already_cancelled_on_chain",
            Reject::LotExists => "lot_exists",
            Reject::LotAlreadyExpired => "lot_already_expired",
            Reject::DayNotInFuture { .. } => "day_not_in_future",
            Reject::EpochNotIncreasing { .. } => "epoch_not_increasing",
            Reject::UnknownFill => "unknown_fill",
            Reject::FillAlreadyBusted => "fill_already_busted",
            Reject::FeeUnchanged { .. } => "fee_unchanged",
            Reject::InvalidFee { .. } => "invalid_fee",
        }
    }
}

// ---------------------------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------------------------

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Config {
    pub domain: Eip712Domain,
    /// The taker fee a new log starts with (the contract's constructor value). Later changes come
    /// as logged `SetFee` commands; this must not change for an existing log, or its replay would
    /// preview the fills before the first `SetFee` at another rate (and stop on the mismatch).
    pub fee_bps: u16,
    /// Off only in tests that generate orders without keys; the service always verifies.
    pub verify_signatures: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct OrderState {
    pub order: Order,
    pub signature: Vec<u8>,
    pub hash: B256,
    /// Acceptance sequence number: the time in price-time priority.
    pub seq: u64,
    pub filled: U256,
    /// Not yet filled; `filled + remaining == amount` always. Live only while `Open`.
    pub remaining: U256,
    pub status: Status,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Fill {
    #[serde(with = "num::dec_u64")]
    pub fill_id: u64,
    /// Log sequence number of the command that made the fill.
    pub log_seq: u64,
    #[serde(with = "num::dec")]
    pub lot_id: U256,
    #[serde(with = "num::hash")]
    pub maker_hash: B256,
    #[serde(with = "num::hash")]
    pub taker_hash: B256,
    pub maker_side: u8,
    #[serde(with = "num::addr")]
    pub buyer: Address,
    #[serde(with = "num::addr")]
    pub seller: Address,
    #[serde(with = "num::dec")]
    pub amount: U256,
    #[serde(with = "num::dec")]
    pub price_per_gram: U256,
    #[serde(with = "num::dec")]
    pub fee_preview: U256,
    pub busted: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Lot {
    pub expiry_day: u32,
    pub open: bool,
    pub book: Book,
}

/// Everything replay must reproduce.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct State {
    /// Sequence number of the last applied (logged) command.
    pub last_seq: u64,
    pub day: u32,
    pub next_order_seq: u64,
    pub next_fill_id: u64,
    pub lots: BTreeMap<U256, Lot>,
    pub orders: BTreeMap<B256, OrderState>,
    pub chain_cancelled: BTreeSet<B256>,
    pub epochs: BTreeMap<Address, u64>,
    pub fills: BTreeMap<u64, Fill>,
    /// The taker fee new fills are previewed at: `Config::fee_bps`, then every `SetFee`.
    pub fee_bps: u16,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Applied {
    pub seq: u64,
    pub events: Vec<Event>,
}

#[derive(Clone, Debug)]
pub struct Engine {
    config: Config,
    state: State,
}

/// A price level as `GET /books` shows it.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Level {
    #[serde(with = "num::dec")]
    pub price_per_gram: U256,
    #[serde(with = "num::dec")]
    pub grams: U256,
    pub orders: usize,
}

impl Engine {
    pub fn new(config: Config) -> Self {
        let state = State {
            fee_bps: config.fee_bps,
            ..State::default()
        };
        Engine { config, state }
    }

    pub fn config(&self) -> &Config {
        &self.config
    }

    pub fn state(&self) -> &State {
        &self.state
    }

    pub fn order_hash(&self, order: &Order) -> B256 {
        order.hash(&self.config.domain)
    }

    /// Applies one command. On success the state moved to `seq = last_seq + 1`.
    pub fn apply(&mut self, command: &Command) -> Result<Applied, Reject> {
        let mut events = Vec::new();
        match command {
            Command::PlaceOrder { order, signature } => self.place(order, signature, &mut events)?,
            Command::Cancel { order_hash } => self.cancel(*order_hash, &mut events)?,
            Command::CancelOnChain { order_hash } => self.cancel_on_chain(*order_hash, &mut events)?,
            Command::EpochChanged { trader, epoch } => self.epoch_changed(*trader, *epoch, &mut events)?,
            Command::RegisterLot { lot_id, expiry_day } => {
                self.register_lot(*lot_id, *expiry_day, &mut events)?;
            }
            Command::AdvanceDay { day } => self.advance_day(*day, &mut events)?,
            Command::BustFill { fill_id, culprit } => self.bust_fill(*fill_id, *culprit, &mut events)?,
            Command::SetFee { fee_bps } => self.set_fee(*fee_bps, &mut events)?,
        }
        Ok(Applied {
            seq: self.state.last_seq,
            events,
        })
    }

    /// The log sequence number the next applied command gets. Every handler calls this before
    /// its first mutation, so fills created by the command know their log sequence.
    fn begin(&mut self) -> u64 {
        self.state.last_seq += 1;
        self.state.last_seq
    }

    // ----------------------------------------------------------------------------- commands

    fn place(&mut self, order: &Order, signature: &[u8], events: &mut Vec<Event>) -> Result<(), Reject> {
        // Checks, in the contract's order (CitrusSpotSettlement.settleOne).
        if order.side > SELL {
            return Err(Reject::InvalidSide);
        }
        if order.price_per_gram.is_zero() || !(order.price_per_gram % PRICE_TICK).is_zero() {
            return Err(Reject::InvalidPriceTick);
        }
        if order.amount < MIN_ORDER_GRAMS {
            return Err(Reject::OrderTooSmall);
        }
        let fee_scale = U256::from(BPS_DENOMINATOR);
        if order
            .price_per_gram
            .checked_mul(order.amount)
            .and_then(|t| t.checked_mul(fee_scale))
            .is_none()
        {
            return Err(Reject::ValueOverflow);
        }
        let hash = self.order_hash(order);
        if self.config.verify_signatures && order::recover_signer(&hash, signature) != Some(order.trader) {
            return Err(Reject::InvalidSignature);
        }
        if self.state.orders.contains_key(&hash) {
            return Err(Reject::DuplicateOrder);
        }
        if self.state.chain_cancelled.contains(&hash) {
            return Err(Reject::CancelledOnChain);
        }
        let current = self.epoch_of(order.trader);
        if order.epoch != current {
            return Err(Reject::StaleEpoch {
                order: order.epoch,
                current,
            });
        }
        if order.valid_until_day < self.state.day {
            return Err(Reject::OrderExpired {
                valid_until: order.valid_until_day,
                today: self.state.day,
            });
        }
        let lot = self.state.lots.get(&order.lot_id).ok_or(Reject::UnknownLot)?;
        if !lot.open {
            return Err(Reject::LotClosed);
        }
        if order.post_only
            && let Some(best) = lot.book.best(!order.is_buy())
            && crosses(order.is_buy(), order.price_per_gram, best.price)
        {
            return Err(Reject::PostOnlyWouldCross);
        }

        // Accept, match, rest.
        self.begin();
        let seq = self.state.next_order_seq;
        self.state.next_order_seq += 1;
        self.state.orders.insert(
            hash,
            OrderState {
                order: order.clone(),
                signature: signature.to_vec(),
                hash,
                seq,
                filled: U256::ZERO,
                remaining: order.amount,
                status: Status::Open,
            },
        );
        events.push(Event::Accepted {
            order_hash: hash,
            seq,
            order: order.clone(),
            signature: signature.to_vec(),
        });
        self.match_incoming(hash, events);
        let o = &self.state.orders[&hash];
        if o.status == Status::Open {
            let (buy, price, remaining, lot_id) = (
                o.order.is_buy(),
                o.order.price_per_gram,
                o.remaining,
                o.order.lot_id,
            );
            self.lot_mut(lot_id).book.insert(buy, price, seq, hash);
            events.push(Event::Rested {
                order_hash: hash,
                lot_id,
                remaining,
            });
        }
        Ok(())
    }

    fn cancel(&mut self, hash: B256, events: &mut Vec<Event>) -> Result<(), Reject> {
        let o = self.state.orders.get(&hash).ok_or(Reject::UnknownOrder)?;
        if o.status != Status::Open {
            return Err(Reject::OrderNotOpen);
        }
        self.begin();
        self.close(hash, Status::Cancelled, events, |o| Event::Cancelled {
            order_hash: o.hash,
            lot_id: o.order.lot_id,
            remaining: o.remaining,
            source: CancelSource::User,
        });
        Ok(())
    }

    fn cancel_on_chain(&mut self, hash: B256, events: &mut Vec<Event>) -> Result<(), Reject> {
        if self.state.chain_cancelled.contains(&hash) {
            return Err(Reject::AlreadyCancelledOnChain);
        }
        self.begin();
        self.state.chain_cancelled.insert(hash);
        let open = self
            .state
            .orders
            .get(&hash)
            .is_some_and(|o| o.status == Status::Open);
        if open {
            self.close(hash, Status::Cancelled, events, |o| Event::Cancelled {
                order_hash: o.hash,
                lot_id: o.order.lot_id,
                remaining: o.remaining,
                source: CancelSource::Chain,
            });
        } else {
            events.push(Event::CancelNoted { order_hash: hash });
        }
        Ok(())
    }

    fn epoch_changed(&mut self, trader: Address, epoch: u64, events: &mut Vec<Event>) -> Result<(), Reject> {
        let current = self.epoch_of(trader);
        if epoch <= current {
            return Err(Reject::EpochNotIncreasing { epoch, current });
        }
        self.begin();
        self.state.epochs.insert(trader, epoch);
        events.push(Event::EpochSet { trader, epoch });
        let stale: Vec<B256> = self
            .open_orders_by_seq()
            .into_iter()
            .filter(|h| {
                let o = &self.state.orders[h];
                o.order.trader == trader && o.order.epoch != epoch
            })
            .collect();
        for hash in stale {
            self.expire(hash, ExpiryReason::Epoch, events);
        }
        Ok(())
    }

    fn register_lot(&mut self, lot_id: U256, expiry_day: u32, events: &mut Vec<Event>) -> Result<(), Reject> {
        if self.state.lots.contains_key(&lot_id) {
            return Err(Reject::LotExists);
        }
        if expiry_day < self.state.day {
            return Err(Reject::LotAlreadyExpired);
        }
        self.begin();
        self.state.lots.insert(
            lot_id,
            Lot {
                expiry_day,
                open: true,
                book: Book::default(),
            },
        );
        events.push(Event::LotRegistered { lot_id, expiry_day });
        Ok(())
    }

    fn set_fee(&mut self, fee_bps: u16, events: &mut Vec<Event>) -> Result<(), Reject> {
        if fee_bps > MAX_FEE_BPS {
            return Err(Reject::InvalidFee { fee_bps });
        }
        if fee_bps == self.state.fee_bps {
            return Err(Reject::FeeUnchanged { fee_bps });
        }
        self.begin();
        self.state.fee_bps = fee_bps;
        events.push(Event::FeeSet { fee_bps });
        Ok(())
    }

    fn advance_day(&mut self, day: u32, events: &mut Vec<Event>) -> Result<(), Reject> {
        if day <= self.state.day {
            return Err(Reject::DayNotInFuture {
                day,
                today: self.state.day,
            });
        }
        self.begin();
        self.state.day = day;
        events.push(Event::DayAdvanced { day });
        let lot_ids: Vec<U256> = self
            .state
            .lots
            .iter()
            .filter(|(_, l)| l.open)
            .map(|(id, _)| *id)
            .collect();
        for lot_id in lot_ids {
            let lot = &self.state.lots[&lot_id];
            let closing = lot.expiry_day < day;
            let hashes: Vec<B256> = lot.book.by_seq().iter().map(|e| e.hash).collect();
            for hash in hashes {
                if closing {
                    self.expire(hash, ExpiryReason::LotExpired, events);
                } else if self.state.orders[&hash].order.valid_until_day < day {
                    self.expire(hash, ExpiryReason::ValidUntil, events);
                }
            }
            if closing {
                self.lot_mut(lot_id).open = false;
                events.push(Event::LotClosed { lot_id });
            }
        }
        Ok(())
    }

    fn bust_fill(&mut self, fill_id: u64, culprit: Culprit, events: &mut Vec<Event>) -> Result<(), Reject> {
        let fill = self.state.fills.get(&fill_id).ok_or(Reject::UnknownFill)?;
        if fill.busted {
            return Err(Reject::FillAlreadyBusted);
        }
        let (maker, taker, amount, lot_id) = (fill.maker_hash, fill.taker_hash, fill.amount, fill.lot_id);
        self.begin();
        self.state.fills.get_mut(&fill_id).expect("checked").busted = true;
        events.push(Event::FillBusted { fill_id, culprit });
        for hash in [maker, taker] {
            let o = self.state.orders.get_mut(&hash).expect("a fill's orders exist");
            o.filled -= amount;
            o.remaining += amount;
        }
        let (at_fault, back): (&[B256], &[B256]) = match culprit {
            Culprit::Maker => (&[maker], &[taker]),
            Culprit::Taker => (&[taker], &[maker]),
            Culprit::None => (&[], &[maker, taker]),
        };
        for &hash in at_fault {
            self.make_stale(hash, lot_id, fill_id, events);
        }
        // The maker is older, so it goes back first; the uncrossing then treats it as the maker.
        for &hash in back {
            self.restore(hash, events);
        }
        Ok(())
    }

    // ----------------------------------------------------------------------------- matching

    /// Matches an accepted order against the opposite side until it is filled, it no longer
    /// crosses, or it meets the same trader (then its remainder is cancelled, ADR-0009).
    fn match_incoming(&mut self, taker: B256, events: &mut Vec<Event>) {
        loop {
            let t = &self.state.orders[&taker];
            if t.status != Status::Open || t.remaining.is_zero() {
                return;
            }
            let (buy, price, trader, lot_id) = (
                t.order.is_buy(),
                t.order.price_per_gram,
                t.order.trader,
                t.order.lot_id,
            );
            let Some(best) = self.state.lots[&lot_id].book.best(!buy) else {
                return;
            };
            if !crosses(buy, price, best.price) {
                return;
            }
            if self.state.orders[&best.hash].order.trader == trader {
                self.close(taker, Status::Cancelled, events, |o| Event::Cancelled {
                    order_hash: o.hash,
                    lot_id: o.order.lot_id,
                    remaining: o.remaining,
                    source: CancelSource::SelfTrade,
                });
                return;
            }
            self.fill(best, taker, events);
        }
    }

    /// One fill between a resting maker and a taker, at the maker's price, for as much as both
    /// have left. The maker leaves the book when it is done; the taker is never in the book here.
    fn fill(&mut self, maker: Entry, taker: B256, events: &mut Vec<Event>) {
        let m = &self.state.orders[&maker.hash];
        let t = &self.state.orders[&taker];
        let amount = m.remaining.min(t.remaining);
        let price = m.order.price_per_gram;
        let maker_side = m.order.side;
        let (buyer, seller) = if maker_side == BUY {
            (m.order.trader, t.order.trader)
        } else {
            (t.order.trader, m.order.trader)
        };
        let lot_id = m.order.lot_id;
        // Checked at intake: price x amount x 10^4 fits, and amount <= the order's amount.
        let fee_preview = price * amount * U256::from(self.state.fee_bps) / U256::from(BPS_DENOMINATOR);
        let fill_id = self.state.next_fill_id;
        self.state.next_fill_id += 1;
        for hash in [maker.hash, taker] {
            let o = self.state.orders.get_mut(&hash).expect("exists");
            o.filled += amount;
            o.remaining -= amount;
            if o.remaining.is_zero() {
                o.status = Status::Filled;
            }
        }
        if self.state.orders[&maker.hash].status == Status::Filled {
            self.lot_mut(lot_id)
                .book
                .remove(maker_side == BUY, maker.price, maker.seq);
        }
        self.state.fills.insert(
            fill_id,
            Fill {
                fill_id,
                log_seq: self.state.last_seq,
                lot_id,
                maker_hash: maker.hash,
                taker_hash: taker,
                maker_side,
                buyer,
                seller,
                amount,
                price_per_gram: price,
                fee_preview,
                busted: false,
            },
        );
        events.push(Event::Filled {
            fill_id,
            lot_id,
            maker_hash: maker.hash,
            taker_hash: taker,
            maker_side,
            buyer,
            seller,
            amount,
            price_per_gram: price,
            fee_preview,
        });
    }

    /// Puts the other order of a busted fill back. An order that was open keeps its place; a
    /// filled one returns at its original sequence number, if it is still live. Then any order
    /// it now crosses is matched as it would have been: the older order is the maker.
    fn restore(&mut self, hash: B256, events: &mut Vec<Event>) {
        let o = &self.state.orders[&hash];
        let lot_id = o.order.lot_id;
        match o.status {
            Status::Open => {
                events.push(Event::Restored {
                    order_hash: hash,
                    lot_id,
                    remaining: o.remaining,
                });
            }
            Status::Filled => {
                if let Some(reason) = self.dead_reason(hash) {
                    match reason {
                        Dead::ChainCancelled => {
                            self.close_unbooked(hash, Status::Cancelled, events, |o| Event::Cancelled {
                                order_hash: o.hash,
                                lot_id: o.order.lot_id,
                                remaining: o.remaining,
                                source: CancelSource::Chain,
                            });
                        }
                        Dead::Expired(reason) => {
                            self.close_unbooked(hash, Status::Expired, events, |o| Event::Expired {
                                order_hash: o.hash,
                                lot_id: o.order.lot_id,
                                remaining: o.remaining,
                                reason,
                            });
                        }
                    }
                    return;
                }
                let o = self.state.orders.get_mut(&hash).expect("exists");
                o.status = Status::Open;
                let (buy, price, seq, remaining) =
                    (o.order.is_buy(), o.order.price_per_gram, o.seq, o.remaining);
                self.lot_mut(lot_id).book.insert(buy, price, seq, hash);
                events.push(Event::Restored {
                    order_hash: hash,
                    lot_id,
                    remaining,
                });
            }
            // Cancelled, expired or stale orders stay closed; their numbers were updated.
            Status::Cancelled | Status::Expired | Status::Stale => return,
        }
        self.uncross(lot_id, events);
    }

    /// After a restore the book may cross (only through the restored order). Matches the pair at
    /// the top until it does not: the older order is the maker, the younger the taker; a
    /// post-only or same-trader taker is cancelled instead.
    fn uncross(&mut self, lot_id: U256, events: &mut Vec<Event>) {
        loop {
            let book = &self.state.lots[&lot_id].book;
            let (Some(bid), Some(ask)) = (book.best(true), book.best(false)) else {
                return;
            };
            if bid.price < ask.price {
                return;
            }
            let (maker, taker, taker_buys) = if bid.seq < ask.seq {
                (bid, ask, false)
            } else {
                (ask, bid, true)
            };
            let (m, t) = (&self.state.orders[&maker.hash], &self.state.orders[&taker.hash]);
            let source = if m.order.trader == t.order.trader {
                Some(CancelSource::SelfTrade)
            } else if t.order.post_only {
                Some(CancelSource::PostOnly)
            } else {
                None
            };
            if let Some(source) = source {
                self.close(taker.hash, Status::Cancelled, events, |o| Event::Cancelled {
                    order_hash: o.hash,
                    lot_id: o.order.lot_id,
                    remaining: o.remaining,
                    source,
                });
                continue;
            }
            // The taker is in the book here: take it out while it trades, put it back if left.
            self.lot_mut(lot_id)
                .book
                .remove(taker_buys, taker.price, taker.seq);
            self.fill(maker, taker.hash, events);
            let t = &self.state.orders[&taker.hash];
            if t.status == Status::Open {
                self.lot_mut(lot_id)
                    .book
                    .insert(taker_buys, taker.price, taker.seq, taker.hash);
            }
        }
    }

    // ----------------------------------------------------------------------------- helpers

    fn epoch_of(&self, trader: Address) -> u64 {
        self.state.epochs.get(&trader).copied().unwrap_or(0)
    }

    fn lot_mut(&mut self, lot_id: U256) -> &mut Lot {
        self.state
            .lots
            .get_mut(&lot_id)
            .expect("orders only exist on registered lots")
    }

    /// Open orders of every lot, oldest first.
    fn open_orders_by_seq(&self) -> Vec<B256> {
        let mut all: Vec<Entry> = self.state.lots.values().flat_map(|l| l.book.by_seq()).collect();
        all.sort_by_key(|e| e.seq);
        all.into_iter().map(|e| e.hash).collect()
    }

    /// Takes an open order out of its book and gives it a final status.
    fn close(
        &mut self,
        hash: B256,
        status: Status,
        events: &mut Vec<Event>,
        event: impl Fn(&OrderState) -> Event,
    ) {
        let o = &self.state.orders[&hash];
        let (buy, price, seq, lot_id) = (o.order.is_buy(), o.order.price_per_gram, o.seq, o.order.lot_id);
        self.lot_mut(lot_id).book.remove(buy, price, seq);
        self.close_unbooked(hash, status, events, event);
    }

    fn close_unbooked(
        &mut self,
        hash: B256,
        status: Status,
        events: &mut Vec<Event>,
        event: impl Fn(&OrderState) -> Event,
    ) {
        let o = self.state.orders.get_mut(&hash).expect("exists");
        o.status = status;
        events.push(event(o));
    }

    fn expire(&mut self, hash: B256, reason: ExpiryReason, events: &mut Vec<Event>) {
        self.close(hash, Status::Expired, events, |o| Event::Expired {
            order_hash: o.hash,
            lot_id: o.order.lot_id,
            remaining: o.remaining,
            reason,
        });
    }

    fn make_stale(&mut self, hash: B256, lot_id: U256, fill_id: u64, events: &mut Vec<Event>) {
        if self.state.orders[&hash].status == Status::Open {
            let o = &self.state.orders[&hash];
            let (buy, price, seq) = (o.order.is_buy(), o.order.price_per_gram, o.seq);
            self.lot_mut(lot_id).book.remove(buy, price, seq);
        }
        self.state.orders.get_mut(&hash).expect("exists").status = Status::Stale;
        events.push(Event::Stale {
            order_hash: hash,
            lot_id,
            fill_id,
        });
    }

    /// Why a filled order could not go back to the book, if it could not.
    fn dead_reason(&self, hash: B256) -> Option<Dead> {
        let o = &self.state.orders[&hash];
        if self.state.chain_cancelled.contains(&hash) {
            return Some(Dead::ChainCancelled);
        }
        if !self.state.lots[&o.order.lot_id].open {
            return Some(Dead::Expired(ExpiryReason::LotExpired));
        }
        if o.order.valid_until_day < self.state.day {
            return Some(Dead::Expired(ExpiryReason::ValidUntil));
        }
        if o.order.epoch != self.epoch_of(o.order.trader) {
            return Some(Dead::Expired(ExpiryReason::Epoch));
        }
        None
    }

    // ----------------------------------------------------------------------------- reads

    /// A trader's orders, oldest first; only open ones if `open_only`.
    pub fn orders_of(&self, trader: Address, open_only: bool) -> Vec<&OrderState> {
        let mut found: Vec<&OrderState> = self
            .state
            .orders
            .values()
            .filter(|o| o.order.trader == trader && (!open_only || o.status == Status::Open))
            .collect();
        found.sort_by_key(|o| o.seq);
        found
    }

    pub fn order(&self, hash: &B256) -> Option<&OrderState> {
        self.state.orders.get(hash)
    }

    pub fn fills_after(&self, after: Option<u64>, limit: usize) -> Vec<&Fill> {
        let start = after.map_or(0, |a| a.saturating_add(1));
        self.state
            .fills
            .range(start..)
            .take(limit)
            .map(|(_, f)| f)
            .collect()
    }

    /// Aggregated price levels of one side, best first.
    pub fn levels(&self, lot_id: U256, buy: bool, depth: usize) -> Option<Vec<Level>> {
        let lot = self.state.lots.get(&lot_id)?;
        let mut levels: Vec<Level> = Vec::new();
        for entry in lot.book.side(buy) {
            let remaining = self.state.orders[&entry.hash].remaining;
            match levels.last_mut() {
                Some(level) if level.price_per_gram == entry.price => {
                    level.grams += remaining;
                    level.orders += 1;
                }
                _ => {
                    if levels.len() == depth {
                        break;
                    }
                    levels.push(Level {
                        price_per_gram: entry.price,
                        grams: remaining,
                        orders: 1,
                    });
                }
            }
        }
        Some(levels)
    }

    /// Checks the engine's invariants; `Err` names the first one broken. Used by the tests after
    /// every step and cheap enough to run on demand.
    pub fn check_invariants(&self) -> Result<(), String> {
        let state = &self.state;
        let mut filled_by_fills: BTreeMap<B256, U256> = BTreeMap::new();
        let mut bought: BTreeMap<U256, U256> = BTreeMap::new();
        let mut sold: BTreeMap<U256, U256> = BTreeMap::new();
        for f in state.fills.values().filter(|f| !f.busted) {
            let (m, t) = (&state.orders[&f.maker_hash], &state.orders[&f.taker_hash]);
            if m.order.side == t.order.side || m.order.lot_id != t.order.lot_id || f.lot_id != m.order.lot_id
            {
                return Err(format!("fill {}: sides or lots do not match", f.fill_id));
            }
            if m.order.trader == t.order.trader || f.buyer == f.seller {
                return Err(format!("fill {}: self-trade", f.fill_id));
            }
            if f.price_per_gram != m.order.price_per_gram {
                return Err(format!("fill {}: not at the maker's price", f.fill_id));
            }
            let (b, a) = if m.order.is_buy() { (m, t) } else { (t, m) };
            if b.order.price_per_gram < a.order.price_per_gram {
                return Err(format!("fill {}: limits do not cross", f.fill_id));
            }
            if t.order.post_only {
                return Err(format!("fill {}: post-only taker", f.fill_id));
            }
            if m.seq > t.seq {
                return Err(format!("fill {}: the maker is younger than the taker", f.fill_id));
            }
            *filled_by_fills.entry(f.maker_hash).or_default() += f.amount;
            *filled_by_fills.entry(f.taker_hash).or_default() += f.amount;
            *bought.entry(f.lot_id).or_default() += f.amount;
            *sold.entry(f.lot_id).or_default() += f.amount;
        }
        if bought != sold {
            return Err("grams bought and sold differ".into());
        }
        let mut booked: BTreeSet<B256> = BTreeSet::new();
        for (lot_id, lot) in &state.lots {
            for buy in [true, false] {
                for e in lot.book.side(buy) {
                    let o = state
                        .orders
                        .get(&e.hash)
                        .ok_or_else(|| format!("lot {lot_id}: unknown order in book"))?;
                    if o.status != Status::Open || o.remaining.is_zero() {
                        return Err(format!("order {}: in the book but not open", e.hash));
                    }
                    if o.order.is_buy() != buy || o.order.price_per_gram != e.price || o.seq != e.seq {
                        return Err(format!("order {}: book key does not match", e.hash));
                    }
                    if o.order.lot_id != *lot_id || !lot.open {
                        return Err(format!("order {}: in the wrong or a closed book", e.hash));
                    }
                    booked.insert(e.hash);
                }
            }
            if let (Some(bid), Some(ask)) = (lot.book.best(true), lot.book.best(false))
                && bid.price >= ask.price
            {
                return Err(format!("lot {lot_id}: the book is crossed"));
            }
        }
        for (hash, o) in &state.orders {
            if o.filled + o.remaining != o.order.amount {
                return Err(format!("order {hash}: filled + remaining != amount"));
            }
            if o.filled != filled_by_fills.get(hash).copied().unwrap_or_default() {
                return Err(format!("order {hash}: filled != sum of its fills"));
            }
            if (o.status == Status::Open) != booked.contains(hash) {
                return Err(format!("order {hash}: open status and book disagree"));
            }
            if o.status == Status::Filled && !o.remaining.is_zero() {
                return Err(format!("order {hash}: filled with grams left"));
            }
        }
        Ok(())
    }
}

enum Dead {
    ChainCancelled,
    Expired(ExpiryReason),
}

/// Whether an order on one side at `price` trades with the best opposite price.
fn crosses(buy: bool, price: U256, opposite: U256) -> bool {
    if buy { price >= opposite } else { price <= opposite }
}
