//! Throughput of the engine (M7.3 "kısa bir hız ölçümü"). Run in release:
//!
//!     cargo run --release --example bench
//!
//! 100,000 seeded commands (90% signed orders around one price, 10% cancels) on two lots, eight
//! traders. Measures the pure state machine with and without signature checks, and, when
//! `CITRUS_ENGINE_TEST_DATABASE_URL` is set, the service writing every command to Postgres and a
//! restart replaying that log. Signing happens before the clock starts. Clears `engine_log` there.

use std::time::Instant;

use alloy_primitives::{Address, U256, address};
use alloy_signer::SignerSync;
use alloy_signer_local::{MnemonicBuilder, PrivateKeySigner, coins_bip39::English};
use citrus_engine::engine::{Command, Config, Engine, Event};
use citrus_engine::log::PgLog;
use citrus_engine::order::{self, BUY, Order, SELL};
use citrus_engine::service::Service;

const COMMANDS: usize = 100_000;
const PG_COMMANDS: usize = 10_000;
const CONTRACT: Address = address!("000000000000000000000000000000000000c175");

/// Small deterministic generator (no extra crate): SplitMix64.
struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }

    fn below(&mut self, n: u64) -> u64 {
        self.next() % n
    }
}

fn config(verify: bool) -> Config {
    Config {
        domain: order::domain(31_337, CONTRACT),
        fee_bps: 100,
        verify_signatures: verify,
    }
}

fn commands() -> Vec<Command> {
    let keys: Vec<PrivateKeySigner> = (4..12)
        .map(|i| {
            MnemonicBuilder::<English>::default()
                .phrase("test test test test test test test test test test test junk")
                .index(i)
                .unwrap()
                .build()
                .unwrap()
        })
        .collect();
    let domain = config(true).domain;
    let mut rng = Rng(42);
    let mut placed = Vec::new();
    let mut out = vec![
        Command::RegisterLot {
            lot_id: U256::from(1),
            expiry_day: 1_000,
        },
        Command::RegisterLot {
            lot_id: U256::from(2),
            expiry_day: 1_000,
        },
    ];
    for i in 0..COMMANDS {
        if rng.below(10) == 0 && !placed.is_empty() {
            let pick = usize::try_from(rng.below(placed.len() as u64)).unwrap();
            out.push(Command::Cancel {
                order_hash: placed[pick],
            });
            continue;
        }
        let key = &keys[usize::try_from(rng.below(keys.len() as u64)).unwrap()];
        let o = Order {
            trader: key.address(),
            side: if rng.below(2) == 0 { BUY } else { SELL },
            lot_id: U256::from(1 + rng.below(2)),
            amount: U256::from(1_000 + rng.below(4_000)),
            price_per_gram: U256::from(2_490 + rng.below(21)) * U256::from(10_000_000_000_000u64),
            valid_until_day: u32::MAX,
            epoch: 0,
            salt: U256::from(i),
            post_only: rng.below(10) == 0,
        };
        let hash = o.hash(&domain);
        placed.push(hash);
        let signature = key.sign_hash_sync(&hash).unwrap().as_bytes().to_vec();
        out.push(Command::PlaceOrder { order: o, signature });
    }
    out
}

fn run_pure(commands: &[Command], verify: bool) -> (f64, usize, usize, Engine) {
    let mut engine = Engine::new(config(verify));
    let (mut applied, mut fills) = (0, 0);
    let start = Instant::now();
    for c in commands {
        if let Ok(a) = engine.apply(c) {
            applied += 1;
            fills += a
                .events
                .iter()
                .filter(|e| matches!(e, Event::Filled { .. }))
                .count();
        }
    }
    (start.elapsed().as_secs_f64(), applied, fills, engine)
}

fn rate(n: usize, secs: f64) -> String {
    #[allow(clippy::cast_precision_loss)]
    let per_sec = n as f64 / secs;
    format!("{per_sec:>10.0} commands/s ({secs:.2} s)")
}

#[tokio::main]
async fn main() {
    println!("signing {COMMANDS} orders...");
    let cmds = commands();
    let (secs, applied, fills, engine) = run_pure(&cmds, false);
    println!(
        "pure, no signature check: {}  applied {applied}, fills {fills}",
        rate(cmds.len(), secs)
    );
    let resting: usize = engine.state().lots.values().map(|l| l.book.len()).sum();
    println!("  resting orders at the end: {resting}");
    engine.check_invariants().expect("invariants hold");
    let (secs, _, _, _) = run_pure(&cmds, true);
    println!("pure, signatures checked: {}", rate(cmds.len(), secs));

    let Some(url) = std::env::var("CITRUS_ENGINE_TEST_DATABASE_URL")
        .ok()
        .filter(|u| !u.is_empty())
    else {
        println!("set CITRUS_ENGINE_TEST_DATABASE_URL to measure the Postgres log");
        return;
    };
    let log = PgLog::connect(&url)
        .await
        .expect("engine_log (run citrus db-upgrade on citrus_test)");
    log.client().execute("TRUNCATE engine_log", &[]).await.unwrap();
    let service = Service::start(config(true), log).await.unwrap();
    let start = Instant::now();
    let mut logged = 0;
    for c in cmds.iter().take(PG_COMMANDS) {
        if service.submit(c.clone()).await.is_ok() {
            logged += 1;
        }
    }
    println!(
        "service + Postgres log: {}  logged {logged}",
        rate(PG_COMMANDS, start.elapsed().as_secs_f64())
    );
    drop(service);
    let start = Instant::now();
    let rebuilt = Service::start(config(true), PgLog::connect(&url).await.unwrap())
        .await
        .unwrap();
    println!(
        "restart (load + replay {logged} commands): {:.2} s",
        start.elapsed().as_secs_f64()
    );
    drop(rebuilt);
    PgLog::connect(&url)
        .await
        .unwrap()
        .client()
        .execute("TRUNCATE engine_log", &[])
        .await
        .unwrap();
}
