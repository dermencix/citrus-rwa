//! Citrus spot exchange matching engine (M7.3, ADR-0009).
//!
//! A per-lot, price-time priority limit order book for orders signed off-chain with EIP-712 and
//! settled by `CitrusSpotSettlement`. The state machine (`engine`) is pure and deterministic; every
//! command that changes it is written to an ordered event log before it is acknowledged, and the
//! state is rebuilt from that log on start.

pub mod book;
pub mod config;
pub mod engine;
pub mod http;
pub mod log;
pub mod num;
pub mod order;
pub mod service;
