//! The service logs every applied command before answering, and a new service rebuilt from the log
//! has exactly the live state; a log that does not replay stops the start.

mod common;

use std::future::Future;

use alloy_primitives::U256;
use citrus_engine::engine::{Command, Event};
use citrus_engine::log::{EventLog, LogEntry, LogError, MemLog, ReplayError, replay};
use citrus_engine::service::{Service, StartError, SubmitError};
use common::*;

#[tokio::test]
async fn a_service_rebuilt_from_the_log_has_the_live_state() {
    let log = MemLog::default();
    let live = Service::start(config(true), log.clone()).await.unwrap();
    play(&live).await;
    let entries = log.entries();
    assert_eq!(
        entries.iter().map(|e| e.seq).collect::<Vec<_>>(),
        (1..=6).collect::<Vec<_>>()
    );

    let rebuilt = Service::start(config(true), log).await.unwrap();
    assert_eq!(
        rebuilt.read(|e| e.state().clone()).await,
        live.read(|e| e.state().clone()).await
    );
    rebuilt
        .read(citrus_engine::engine::Engine::check_invariants)
        .await
        .unwrap();

    // The log is plain JSON: it round-trips through serde as the Postgres log stores it.
    let json = serde_json::to_string(&entries).unwrap();
    let back: Vec<LogEntry> = serde_json::from_str(&json).unwrap();
    assert_eq!(back, entries);
}

#[test]
fn replay_rejects_gaps_changed_events_and_commands_that_no_longer_apply() {
    let register = LogEntry {
        seq: 1,
        command: Command::RegisterLot {
            lot_id: U256::from(LOT),
            expiry_day: EXPIRY,
        },
        events: vec![Event::LotRegistered {
            lot_id: U256::from(LOT),
            expiry_day: EXPIRY,
        }],
    };
    let day = LogEntry {
        seq: 2,
        command: Command::AdvanceDay { day: 3 },
        events: vec![Event::DayAdvanced { day: 3 }],
    };
    assert!(replay(config(true), &[register.clone(), day.clone()]).is_ok());

    let mut gap = day.clone();
    gap.seq = 3;
    assert_eq!(
        replay(config(true), &[register.clone(), gap]).unwrap_err(),
        ReplayError::Gap { last: 1, found: 3 }
    );

    let mut changed = day;
    changed.events = vec![Event::DayAdvanced { day: 4 }];
    assert_eq!(
        replay(config(true), &[register.clone(), changed]).unwrap_err(),
        ReplayError::Mismatch { seq: 2 }
    );

    let mut again = register.clone();
    again.seq = 2;
    assert!(matches!(
        replay(config(true), &[register, again]),
        Err(ReplayError::Rejected { seq: 2, .. })
    ));
}

/// A log whose writes fail.
struct BrokenLog;

impl EventLog for BrokenLog {
    fn append(&mut self, _: &LogEntry) -> impl Future<Output = Result<(), LogError>> + Send {
        std::future::ready(Err(LogError::Schema("disk full".into())))
    }

    fn load(&mut self) -> impl Future<Output = Result<Vec<LogEntry>, LogError>> + Send {
        std::future::ready(Ok(Vec::new()))
    }
}

#[tokio::test]
async fn a_failed_write_stops_the_service() {
    let service = Service::start(config(true), BrokenLog).await.unwrap();
    let register = Command::RegisterLot {
        lot_id: U256::from(LOT),
        expiry_day: EXPIRY,
    };
    assert!(matches!(
        service.submit(register).await,
        Err(SubmitError::Unavailable(_))
    ));
    assert!(service.failure().await.is_some());
    tokio::time::timeout(std::time::Duration::from_secs(1), service.wait_failed())
        .await
        .unwrap();
    // Nothing more is taken, even a command that would be valid.
    assert!(matches!(
        service.submit(Command::AdvanceDay { day: 1 }).await,
        Err(SubmitError::Unavailable(_))
    ));
}

#[tokio::test]
async fn a_log_that_does_not_replay_stops_the_start() {
    let log = MemLog::from_entries(vec![LogEntry {
        seq: 2,
        command: Command::AdvanceDay { day: 1 },
        events: vec![],
    }]);
    assert!(matches!(
        Service::start(config(true), log).await,
        Err(StartError::Replay(ReplayError::Gap { .. }))
    ));
}
