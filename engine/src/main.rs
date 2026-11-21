//! `citrus-engine`: loads settings, rebuilds the books from `engine_log` and serves HTTP/WS on
//! loopback. Exits with code 1 if the log cannot be read, does not replay, or a write fails.

use std::process::ExitCode;
use std::sync::Arc;

use citrus_engine::config::Settings;
use citrus_engine::engine::Config;
use citrus_engine::log::PgLog;
use citrus_engine::service::Service;
use citrus_engine::{http, order};
use tracing_subscriber::EnvFilter;

#[tokio::main]
async fn main() -> ExitCode {
    tracing_subscriber::fmt()
        .with_env_filter(EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info")))
        .init();
    match run().await {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            tracing::error!("{message}");
            ExitCode::FAILURE
        }
    }
}

async fn run() -> Result<(), String> {
    let settings = Settings::from_env()?;
    let log = PgLog::connect(&settings.database_url)
        .await
        .map_err(|e| e.to_string())?;
    let config = Config {
        domain: order::domain(settings.chain_id, settings.contract),
        fee_bps: settings.fee_bps,
        verify_signatures: true,
    };
    let service = Arc::new(Service::start(config, log).await.map_err(|e| e.to_string())?);
    let listener = tokio::net::TcpListener::bind(settings.bind)
        .await
        .map_err(|e| format!("{}: {e}", settings.bind))?;
    tracing::info!(bind = %settings.bind, contract = %settings.contract, "engine listening");

    let failed = Arc::clone(&service);
    let server =
        axum::serve(listener, http::router(Arc::clone(&service))).with_graceful_shutdown(async move {
            tokio::select! {
                _ = tokio::signal::ctrl_c() => {}
                () = failed.wait_failed() => {}
            }
        });
    server.await.map_err(|e| e.to_string())?;
    match service.failure().await {
        Some(failure) => Err(format!("stopped: {failure}")),
        None => Ok(()),
    }
}
