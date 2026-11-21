//! Settings from the environment (`CITRUS_` prefix, as in the backend).

use std::net::SocketAddr;

use alloy_primitives::Address;
use serde_json::Value;

#[derive(Clone, Debug)]
pub struct Settings {
    pub bind: SocketAddr,
    pub database_url: String,
    pub chain_id: u64,
    pub contract: Address,
    pub fee_bps: u16,
}

pub const DEFAULT_BIND: &str = "127.0.0.1:8100";
pub const DEFAULT_DATABASE_URL: &str = "postgresql://citrus:citrus@127.0.0.1:5432/citrus";
pub const DEFAULT_DEPLOYMENTS_FILE: &str = "../contracts/deployments/31337.json";

fn var(name: &str) -> Option<String> {
    std::env::var(name).ok().filter(|v| !v.is_empty())
}

impl Settings {
    /// `CITRUS_ENGINE_BIND` (loopback only), `CITRUS_ENGINE_DATABASE_URL` (else the backend's
    /// `CITRUS_DATABASE_URL` without its SQLAlchemy driver), `CITRUS_CHAIN_ID`,
    /// `CITRUS_DEPLOYMENTS_FILE` (the settlement contract's address) and `CITRUS_ENGINE_FEE_BPS`.
    pub fn from_env() -> Result<Self, String> {
        let bind: SocketAddr = var("CITRUS_ENGINE_BIND")
            .unwrap_or_else(|| DEFAULT_BIND.into())
            .parse()
            .map_err(|e| format!("CITRUS_ENGINE_BIND: {e}"))?;
        if !bind.ip().is_loopback() {
            return Err(format!(
                "CITRUS_ENGINE_BIND {bind}: the engine only listens on loopback"
            ));
        }
        let database_url = var("CITRUS_ENGINE_DATABASE_URL")
            .or_else(|| {
                var("CITRUS_DATABASE_URL").map(|u| u.replacen("postgresql+psycopg://", "postgresql://", 1))
            })
            .unwrap_or_else(|| DEFAULT_DATABASE_URL.into());
        let chain_id: u64 = var("CITRUS_CHAIN_ID")
            .unwrap_or_else(|| "31337".into())
            .parse()
            .map_err(|e| format!("CITRUS_CHAIN_ID: {e}"))?;
        let fee_bps: u16 = var("CITRUS_ENGINE_FEE_BPS")
            .unwrap_or_else(|| "100".into())
            .parse()
            .map_err(|e| format!("CITRUS_ENGINE_FEE_BPS: {e}"))?;
        let path = var("CITRUS_DEPLOYMENTS_FILE").unwrap_or_else(|| DEFAULT_DEPLOYMENTS_FILE.into());
        let (file_chain, contract) = read_deployment(&path)?;
        if file_chain != chain_id {
            return Err(format!("{path}: chain id {file_chain}, expected {chain_id}"));
        }
        Ok(Settings {
            bind,
            database_url,
            chain_id,
            contract,
            fee_bps,
        })
    }
}

/// `(chainId, CitrusSpotSettlement)` from a DeployLocal output file.
pub fn read_deployment(path: &str) -> Result<(u64, Address), String> {
    let text = std::fs::read_to_string(path).map_err(|e| format!("{path}: {e} (deploy first)"))?;
    let json: Value = serde_json::from_str(&text).map_err(|e| format!("{path}: {e}"))?;
    let chain = json
        .get("chainId")
        .and_then(Value::as_u64)
        .ok_or(format!("{path}: no chainId"))?;
    let contract = json
        .get("CitrusSpotSettlement")
        .and_then(Value::as_str)
        .ok_or(format!("{path}: no CitrusSpotSettlement (redeploy)"))?
        .to_ascii_lowercase()
        .parse()
        .map_err(|e| format!("{path}: CitrusSpotSettlement: {e}"))?;
    Ok((chain, contract))
}
