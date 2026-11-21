//! The single writer around the engine: a command is applied, logged, and only then answered and
//! broadcast. A log write that fails leaves memory ahead of the log, so the service stops taking
//! commands and signals `failed`; the binary then exits and the next start replays the log.

use serde::Serialize;
use tokio::sync::{Mutex, Notify, broadcast};

use crate::engine::{Applied, Command, Config, Engine, Event, Reject};
use crate::log::{EventLog, LogEntry, LogError, ReplayError, replay};

/// One event as it goes out on the WebSocket, with the log seq of its command.
#[derive(Clone, Debug, Serialize)]
pub struct Published {
    pub seq: u64,
    pub event: Event,
}

#[derive(Debug, thiserror::Error)]
pub enum StartError {
    #[error(transparent)]
    Log(#[from] LogError),
    #[error(transparent)]
    Replay(#[from] ReplayError),
}

#[derive(Debug, thiserror::Error)]
pub enum SubmitError {
    #[error(transparent)]
    Rejected(#[from] Reject),
    #[error("the engine stopped after a log write failed: {0}")]
    Unavailable(String),
}

struct Inner<L> {
    engine: Engine,
    log: L,
    failure: Option<String>,
}

pub struct Service<L> {
    inner: Mutex<Inner<L>>,
    events: broadcast::Sender<Published>,
    failed: Notify,
}

pub const BROADCAST_CAPACITY: usize = 4_096;

impl<L: EventLog> Service<L> {
    /// Loads the log and rebuilds the engine from it.
    pub async fn start(config: Config, mut log: L) -> Result<Self, StartError> {
        let entries = log.load().await?;
        let engine = replay(config, &entries)?;
        tracing::info!(
            commands = entries.len(),
            last_seq = engine.state().last_seq,
            "engine rebuilt from the log"
        );
        let (events, _) = broadcast::channel(BROADCAST_CAPACITY);
        Ok(Service {
            inner: Mutex::new(Inner {
                engine,
                log,
                failure: None,
            }),
            events,
            failed: Notify::new(),
        })
    }

    pub async fn submit(&self, command: Command) -> Result<Applied, SubmitError> {
        let mut inner = self.inner.lock().await;
        if let Some(failure) = &inner.failure {
            return Err(SubmitError::Unavailable(failure.clone()));
        }
        let applied = inner.engine.apply(&command)?;
        let entry = LogEntry {
            seq: applied.seq,
            command,
            events: applied.events.clone(),
        };
        if let Err(error) = inner.log.append(&entry).await {
            let failure = error.to_string();
            tracing::error!(%failure, seq = applied.seq, "log write failed; the engine stops");
            inner.failure = Some(failure.clone());
            self.failed.notify_waiters();
            self.failed.notify_one();
            return Err(SubmitError::Unavailable(failure));
        }
        for event in &applied.events {
            // No subscriber is fine.
            let _ = self.events.send(Published {
                seq: applied.seq,
                event: event.clone(),
            });
        }
        Ok(applied)
    }

    /// Reads the engine under the writer lock (a consistent view between commands).
    pub async fn read<R>(&self, f: impl FnOnce(&Engine) -> R) -> R {
        f(&self.inner.lock().await.engine)
    }

    /// A view and a subscription taken together: every event after the view's `last_seq` arrives.
    pub async fn subscribe<R>(&self, f: impl FnOnce(&Engine) -> R) -> (R, broadcast::Receiver<Published>) {
        let inner = self.inner.lock().await;
        (f(&inner.engine), self.events.subscribe())
    }

    pub async fn failure(&self) -> Option<String> {
        self.inner.lock().await.failure.clone()
    }

    /// Resolves when a log write has failed.
    pub async fn wait_failed(&self) {
        if self.failure().await.is_some() {
            return;
        }
        self.failed.notified().await;
    }
}
