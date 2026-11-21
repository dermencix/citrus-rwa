//! HTTP and WebSocket interface. The engine listens on loopback only; its one client is the API
//! (M7.4), which checks who may send what. Numbers are decimal strings, hex is lowercase.

use std::sync::Arc;

use alloy_primitives::{B256, U256};
use axum::extract::rejection::JsonRejection;
use axum::extract::ws::{Message, WebSocket, WebSocketUpgrade};
use axum::extract::{Path, Query, State};
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tokio::sync::broadcast::error::RecvError;

use crate::engine::{Command, Engine, Fill, Level, Status};
use crate::log::EventLog;
use crate::num;
use crate::order::Order;
use crate::service::{Service, SubmitError};

const DEFAULT_DEPTH: usize = 20;
const MAX_DEPTH: usize = 200;
const DEFAULT_FILLS: usize = 200;
const MAX_FILLS: usize = 1_000;

pub fn router<L: EventLog>(service: Arc<Service<L>>) -> Router {
    Router::new()
        .route("/commands", post(command::<L>))
        .route("/books/{lot_id}", get(book::<L>))
        .route("/orders/{order_hash}", get(order::<L>))
        .route("/fills", get(fills::<L>))
        .route("/health", get(health::<L>))
        .route("/ws", get(ws::<L>))
        .with_state(service)
}

fn error(status: StatusCode, code: &str, message: impl Into<String>) -> Response {
    (status, Json(json!({ "code": code, "message": message.into() }))).into_response()
}

async fn command<L: EventLog>(
    State(service): State<Arc<Service<L>>>,
    body: Result<Json<Command>, JsonRejection>,
) -> Response {
    let Json(command) = match body {
        Ok(body) => body,
        Err(rejection) => return error(StatusCode::BAD_REQUEST, "bad_command", rejection.body_text()),
    };
    match service.submit(command).await {
        Ok(applied) => Json(json!({ "seq": applied.seq, "events": applied.events })).into_response(),
        Err(SubmitError::Rejected(reason)) => error(
            StatusCode::UNPROCESSABLE_ENTITY,
            reason.code(),
            reason.to_string(),
        ),
        Err(SubmitError::Unavailable(why)) => error(StatusCode::SERVICE_UNAVAILABLE, "engine_failed", why),
    }
}

fn parse_lot(text: &str) -> Option<U256> {
    (!text.is_empty() && text.bytes().all(|b| b.is_ascii_digit()))
        .then(|| U256::from_str_radix(text, 10).ok())
        .flatten()
}

#[derive(Serialize)]
struct BookOut {
    #[serde(with = "num::dec")]
    lot_id: U256,
    open: bool,
    expiry_day: u32,
    day: u32,
    last_seq: u64,
    bids: Vec<Level>,
    asks: Vec<Level>,
}

fn book_view(engine: &Engine, lot_id: U256, depth: usize) -> Option<BookOut> {
    let lot = engine.state().lots.get(&lot_id)?;
    Some(BookOut {
        lot_id,
        open: lot.open,
        expiry_day: lot.expiry_day,
        day: engine.state().day,
        last_seq: engine.state().last_seq,
        bids: engine.levels(lot_id, true, depth)?,
        asks: engine.levels(lot_id, false, depth)?,
    })
}

#[derive(Deserialize)]
struct DepthQuery {
    depth: Option<usize>,
}

async fn book<L: EventLog>(
    State(service): State<Arc<Service<L>>>,
    Path(lot_id): Path<String>,
    Query(q): Query<DepthQuery>,
) -> Response {
    let Some(lot_id) = parse_lot(&lot_id) else {
        return error(StatusCode::BAD_REQUEST, "bad_lot_id", "a decimal lot id");
    };
    let depth = q.depth.unwrap_or(DEFAULT_DEPTH).clamp(1, MAX_DEPTH);
    match service.read(|e| book_view(e, lot_id, depth)).await {
        Some(view) => Json(view).into_response(),
        None => error(StatusCode::NOT_FOUND, "unknown_lot", "lot not registered"),
    }
}

#[derive(Serialize)]
struct OrderOut {
    #[serde(with = "num::hash")]
    order_hash: B256,
    status: &'static str,
    seq: u64,
    #[serde(with = "num::dec")]
    filled: U256,
    #[serde(with = "num::dec")]
    remaining: U256,
    order: Order,
}

async fn order<L: EventLog>(State(service): State<Arc<Service<L>>>, Path(hash): Path<String>) -> Response {
    let Ok(hash) = hash.parse::<B256>() else {
        return error(StatusCode::BAD_REQUEST, "bad_order_hash", "a 32-byte 0x-hex hash");
    };
    let view = service
        .read(|e| {
            e.order(&hash).map(|o| OrderOut {
                order_hash: o.hash,
                status: match o.status {
                    Status::Open if o.filled.is_zero() => "open",
                    Status::Open => "partially_filled",
                    Status::Filled => "filled",
                    Status::Cancelled => "cancelled",
                    Status::Expired => "expired",
                    Status::Stale => "stale",
                },
                seq: o.seq,
                filled: o.filled,
                remaining: o.remaining,
                order: o.order.clone(),
            })
        })
        .await;
    match view {
        Some(view) => Json(view).into_response(),
        None => error(StatusCode::NOT_FOUND, "unknown_order", "order not received"),
    }
}

#[derive(Deserialize)]
struct FillsQuery {
    after: Option<u64>,
    limit: Option<usize>,
}

async fn fills<L: EventLog>(State(service): State<Arc<Service<L>>>, Query(q): Query<FillsQuery>) -> Response {
    let limit = q.limit.unwrap_or(DEFAULT_FILLS).clamp(1, MAX_FILLS);
    let page: Vec<Fill> = service
        .read(|e| e.fills_after(q.after, limit).into_iter().cloned().collect())
        .await;
    Json(page).into_response()
}

async fn health<L: EventLog>(State(service): State<Arc<Service<L>>>) -> Response {
    let failure = service.failure().await;
    let (last_seq, day) = service.read(|e| (e.state().last_seq, e.state().day)).await;
    let status = if failure.is_some() { "failed" } else { "ok" };
    let code = if failure.is_some() {
        StatusCode::SERVICE_UNAVAILABLE
    } else {
        StatusCode::OK
    };
    (
        code,
        Json(json!({ "status": status, "last_seq": last_seq, "day": day, "failure": failure })),
    )
        .into_response()
}

#[derive(Deserialize)]
struct WsQuery {
    lot: String,
    depth: Option<usize>,
}

/// `GET /ws?lot=ID`: a snapshot of the lot's book, then every event of that lot (and the global
/// ones: day, epochs, chain-cancel notes, busted fills) with its log seq. A client that falls
/// behind is disconnected; it reconnects and starts from a new snapshot.
async fn ws<L: EventLog>(
    State(service): State<Arc<Service<L>>>,
    Query(q): Query<WsQuery>,
    upgrade: WebSocketUpgrade,
) -> Response {
    let Some(lot_id) = parse_lot(&q.lot) else {
        return error(StatusCode::BAD_REQUEST, "bad_lot_id", "a decimal lot id");
    };
    let depth = q.depth.unwrap_or(DEFAULT_DEPTH).clamp(1, MAX_DEPTH);
    if service.read(|e| !e.state().lots.contains_key(&lot_id)).await {
        return error(StatusCode::NOT_FOUND, "unknown_lot", "lot not registered");
    }
    upgrade.on_upgrade(move |socket| stream(socket, service, lot_id, depth))
}

async fn stream<L: EventLog>(mut socket: WebSocket, service: Arc<Service<L>>, lot_id: U256, depth: usize) {
    let (view, mut rx) = service.subscribe(|e| book_view(e, lot_id, depth)).await;
    let Some(view) = view else { return };
    let since = view.last_seq;
    let snapshot = json!({ "type": "snapshot", "book": view });
    if socket
        .send(Message::Text(snapshot.to_string().into()))
        .await
        .is_err()
    {
        return;
    }
    loop {
        tokio::select! {
            published = rx.recv() => match published {
                Ok(p) => {
                    if p.seq <= since || p.event.lot_id().is_some_and(|l| l != lot_id) {
                        continue;
                    }
                    let message: Value = json!({ "type": "event", "seq": p.seq, "event": p.event });
                    if socket.send(Message::Text(message.to_string().into())).await.is_err() {
                        return;
                    }
                }
                Err(RecvError::Lagged(_)) => {
                    let _ = socket.send(Message::Close(None)).await;
                    return;
                }
                Err(RecvError::Closed) => return,
            },
            incoming = socket.recv() => match incoming {
                Some(Ok(Message::Close(_)) | Err(_)) | None => return,
                Some(Ok(_)) => {}
            },
        }
    }
}
