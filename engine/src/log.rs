//! The ordered event log and the replay that rebuilds the engine from it.
//!
//! One row per applied command: `(seq, command, events, engine_version)` in `engine_log`, whose
//! schema Alembic owns (backend migration `m7_3_engine_log`). A row is written before the command
//! is acknowledged. Replay applies the logged commands again and requires the very same events:
//! any difference is a determinism bug and stops the engine.

use std::future::Future;
use std::sync::{Arc, Mutex};

use serde::{Deserialize, Serialize};
use tokio_postgres::types::Json;
use tokio_postgres::{Client, NoTls};

use crate::engine::{Command, Config, Engine, Event, Reject};

pub const ENGINE_VERSION: &str = env!("CARGO_PKG_VERSION");

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct LogEntry {
    pub seq: u64,
    pub command: Command,
    pub events: Vec<Event>,
}

#[derive(Debug, thiserror::Error)]
pub enum LogError {
    #[error("database: {0}")]
    Db(#[from] tokio_postgres::Error),
    #[error("engine_log table: {0} (run `uv run citrus db-upgrade` in backend/)")]
    Schema(String),
    #[error("engine_log row {seq}: {source}")]
    Decode { seq: i64, source: serde_json::Error },
    #[error("seq {0} does not fit in BIGINT")]
    SeqRange(u64),
}

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
pub enum ReplayError {
    #[error("log seq {found} follows {last}: the log has a gap")]
    Gap { last: u64, found: u64 },
    #[error("log seq {seq}: the command is rejected now ({reason})")]
    Rejected { seq: u64, reason: Reject },
    #[error("log seq {seq}: the command gives other events than logged (determinism)")]
    Mismatch { seq: u64 },
}

/// Where applied commands are kept. Not object-safe on purpose (async fns); the service is generic.
pub trait EventLog: Send + 'static {
    fn append(&mut self, entry: &LogEntry) -> impl Future<Output = Result<(), LogError>> + Send;
    fn load(&mut self) -> impl Future<Output = Result<Vec<LogEntry>, LogError>> + Send;
}

/// Rebuilds an engine by applying every logged command in order.
pub fn replay(config: Config, entries: &[LogEntry]) -> Result<Engine, ReplayError> {
    let mut engine = Engine::new(config);
    for entry in entries {
        let last = engine.state().last_seq;
        if entry.seq != last + 1 {
            return Err(ReplayError::Gap {
                last,
                found: entry.seq,
            });
        }
        let applied = engine
            .apply(&entry.command)
            .map_err(|reason| ReplayError::Rejected {
                seq: entry.seq,
                reason,
            })?;
        if applied.events != entry.events {
            return Err(ReplayError::Mismatch { seq: entry.seq });
        }
    }
    Ok(engine)
}

/// In-memory log for tests and the benchmark. Clones share the same entries, so a test can keep
/// one handle while the service owns another.
#[derive(Clone, Debug, Default)]
pub struct MemLog {
    entries: Arc<Mutex<Vec<LogEntry>>>,
}

impl MemLog {
    pub fn from_entries(entries: Vec<LogEntry>) -> Self {
        MemLog {
            entries: Arc::new(Mutex::new(entries)),
        }
    }

    pub fn entries(&self) -> Vec<LogEntry> {
        self.entries.lock().expect("not poisoned").clone()
    }
}

impl EventLog for MemLog {
    fn append(&mut self, entry: &LogEntry) -> impl Future<Output = Result<(), LogError>> + Send {
        self.entries.lock().expect("not poisoned").push(entry.clone());
        std::future::ready(Ok(()))
    }

    fn load(&mut self) -> impl Future<Output = Result<Vec<LogEntry>, LogError>> + Send {
        std::future::ready(Ok(self.entries()))
    }
}

/// `engine_log` in Postgres (local, no TLS).
pub struct PgLog {
    client: Client,
}

const COLUMNS: [(&str, &str); 4] = [
    ("seq", "bigint"),
    ("command", "jsonb"),
    ("events", "jsonb"),
    ("engine_version", "text"),
];

impl PgLog {
    /// Connects and checks that Alembic created `engine_log` with the expected columns.
    pub async fn connect(url: &str) -> Result<Self, LogError> {
        let (client, connection) = tokio_postgres::connect(url, NoTls).await?;
        tokio::spawn(async move {
            if let Err(error) = connection.await {
                tracing::error!(%error, "postgres connection closed");
            }
        });
        let rows = client
            .query(
                "SELECT column_name, data_type FROM information_schema.columns \
                 WHERE table_schema = current_schema() AND table_name = 'engine_log'",
                &[],
            )
            .await?;
        let found: Vec<(String, String)> = rows.iter().map(|r| (r.get(0), r.get(1))).collect();
        if found.is_empty() {
            return Err(LogError::Schema("missing".into()));
        }
        for (name, kind) in COLUMNS {
            if !found.iter().any(|(n, k)| n == name && k == kind) {
                return Err(LogError::Schema(format!("no {kind} column {name}")));
            }
        }
        Ok(PgLog { client })
    }

    pub fn client(&self) -> &Client {
        &self.client
    }
}

impl EventLog for PgLog {
    async fn append(&mut self, entry: &LogEntry) -> Result<(), LogError> {
        let seq = i64::try_from(entry.seq).map_err(|_| LogError::SeqRange(entry.seq))?;
        self.client
            .execute(
                "INSERT INTO engine_log (seq, command, events, engine_version) VALUES ($1, $2, $3, $4)",
                &[&seq, &Json(&entry.command), &Json(&entry.events), &ENGINE_VERSION],
            )
            .await?;
        Ok(())
    }

    async fn load(&mut self) -> Result<Vec<LogEntry>, LogError> {
        let rows = self
            .client
            .query("SELECT seq, command, events FROM engine_log ORDER BY seq", &[])
            .await?;
        rows.iter()
            .map(|row| {
                let seq: i64 = row.get(0);
                let command: serde_json::Value = row.get(1);
                let events: serde_json::Value = row.get(2);
                let decode = |source| LogError::Decode { seq, source };
                Ok(LogEntry {
                    seq: u64::try_from(seq).map_err(|_| LogError::Schema(format!("negative seq {seq}")))?,
                    command: serde_json::from_value(command).map_err(decode)?,
                    events: serde_json::from_value(events).map_err(decode)?,
                })
            })
            .collect()
    }
}
