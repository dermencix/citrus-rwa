//! `engine_log` in Postgres: written by the service, read back on start into the same state; a
//! changed row stops the start. Needs `CITRUS_ENGINE_TEST_DATABASE_URL` (the `citrus_test`
//! database after `uv run citrus db-upgrade`); skipped without it, like the Python integration
//! tests without Foundry. Clears `engine_log` in that database.

mod common;

use citrus_engine::log::{PgLog, ReplayError};
use citrus_engine::service::{Service, StartError};
use common::*;

fn database_url() -> Option<String> {
    std::env::var("CITRUS_ENGINE_TEST_DATABASE_URL")
        .ok()
        .filter(|u| !u.is_empty())
}

#[tokio::test]
async fn the_postgres_log_rebuilds_the_engine_and_detects_tampering() {
    let Some(url) = database_url() else {
        eprintln!("skipped: CITRUS_ENGINE_TEST_DATABASE_URL is not set");
        return;
    };
    let log = PgLog::connect(&url)
        .await
        .expect("engine_log exists (run citrus db-upgrade on citrus_test)");
    log.client().execute("TRUNCATE engine_log", &[]).await.unwrap();

    let live = Service::start(config(true), log).await.unwrap();
    play(&live).await;
    let live_state = live.read(|e| e.state().clone()).await;
    drop(live);

    let rebuilt = Service::start(config(true), PgLog::connect(&url).await.unwrap())
        .await
        .unwrap();
    assert_eq!(rebuilt.read(|e| e.state().clone()).await, live_state);
    drop(rebuilt);

    let log = PgLog::connect(&url).await.unwrap();
    let rows = log
        .client()
        .query("SELECT engine_version FROM engine_log ORDER BY seq", &[])
        .await
        .unwrap();
    assert_eq!(rows.len(), 6);
    assert_eq!(rows[0].get::<_, String>(0), env!("CARGO_PKG_VERSION"));
    log.client()
        .execute("UPDATE engine_log SET events = '[]'::jsonb WHERE seq = 3", &[])
        .await
        .unwrap();
    let tampered = Service::start(config(true), log).await;
    assert!(matches!(
        tampered,
        Err(StartError::Replay(ReplayError::Mismatch { seq: 3 }))
    ));

    PgLog::connect(&url)
        .await
        .unwrap()
        .client()
        .execute("TRUNCATE engine_log", &[])
        .await
        .unwrap();
}

#[tokio::test]
async fn a_missing_table_is_reported() {
    let Some(url) = database_url() else { return };
    // `postgres` is a database Alembic never migrates.
    let other = url
        .rsplit_once('/')
        .map(|(base, _)| format!("{base}/postgres"))
        .unwrap();
    let error = PgLog::connect(&other).await.err().expect("no engine_log there");
    assert!(error.to_string().contains("citrus db-upgrade"), "{error}");
}
