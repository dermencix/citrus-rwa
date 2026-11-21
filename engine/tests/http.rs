//! HTTP routes (through `tower::oneshot`) and the WebSocket stream (on a real loopback port).

mod common;

use std::sync::Arc;

use alloy_primitives::U256;
use axum::body::Body;
use axum::http::{Request, StatusCode};
use citrus_engine::engine::Command;
use citrus_engine::http::router;
use citrus_engine::log::MemLog;
use citrus_engine::service::Service;
use common::*;
use futures_util::StreamExt;
use http_body_util::BodyExt;
use serde_json::{Value, json};
use tower::ServiceExt;

async fn service() -> Arc<Service<MemLog>> {
    Arc::new(Service::start(config(true), MemLog::default()).await.unwrap())
}

async fn call(app: &axum::Router, method: &str, uri: &str, body: Option<Value>) -> (StatusCode, Value) {
    let request = Request::builder()
        .method(method)
        .uri(uri)
        .header("content-type", "application/json")
        .body(body.map_or_else(Body::empty, |b| Body::from(b.to_string())))
        .unwrap();
    let response = app.clone().oneshot(request).await.unwrap();
    let status = response.status();
    let bytes = response.into_body().collect().await.unwrap().to_bytes();
    (status, serde_json::from_slice(&bytes).unwrap_or(Value::Null))
}

fn place_json(
    service_engine: &citrus_engine::engine::Engine,
    o: &citrus_engine::order::Order,
    key: u32,
) -> Value {
    let signature = sign(service_engine, o, &signer(key));
    serde_json::to_value(Command::PlaceOrder {
        order: o.clone(),
        signature,
    })
    .unwrap()
}

#[tokio::test]
async fn commands_and_reads() {
    let svc = service().await;
    let app = router(Arc::clone(&svc));
    let (a, b) = (signer(4).address(), signer(5).address());

    let (status, body) = call(
        &app,
        "POST",
        "/commands",
        Some(json!({"type": "register_lot", "lot_id": "1", "expiry_day": 60})),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body["seq"], 1);
    assert_eq!(body["events"][0]["type"], "lot_registered");

    let e = svc.read(Clone::clone).await;
    let ask_order = ask(a, 3_000, P25, 1);
    let (status, _) = call(&app, "POST", "/commands", Some(place_json(&e, &ask_order, 4))).await;
    assert_eq!(status, StatusCode::OK);
    let (status, body) = call(
        &app,
        "POST",
        "/commands",
        Some(place_json(&e, &bid(b, 1_000, P25, 2), 5)),
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    let fill = body["events"]
        .as_array()
        .unwrap()
        .iter()
        .find(|ev| ev["type"] == "filled")
        .unwrap();
    assert_eq!(fill["amount"], "1000");
    assert_eq!(fill["price_per_gram"], P25.to_string());

    // Rejections: a duplicate (422 with a code), a malformed body (400).
    let (status, body) = call(&app, "POST", "/commands", Some(place_json(&e, &ask_order, 4))).await;
    assert_eq!(
        (status, body["code"].as_str()),
        (StatusCode::UNPROCESSABLE_ENTITY, Some("duplicate_order"))
    );
    let (status, body) = call(
        &app,
        "POST",
        "/commands",
        Some(json!({"type": "advance_day", "day": "x"})),
    )
    .await;
    assert_eq!(
        (status, body["code"].as_str()),
        (StatusCode::BAD_REQUEST, Some("bad_command"))
    );

    let (status, book) = call(&app, "GET", "/books/1?depth=5", None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(
        book["asks"][0],
        json!({"price_per_gram": P25.to_string(), "grams": "2000", "orders": 1})
    );
    assert_eq!(book["bids"], json!([]));
    assert_eq!(call(&app, "GET", "/books/7", None).await.0, StatusCode::NOT_FOUND);
    assert_eq!(
        call(&app, "GET", "/books/x", None).await.0,
        StatusCode::BAD_REQUEST
    );

    let hash = format!("{:#x}", e.order_hash(&ask_order));
    let (status, order) = call(&app, "GET", &format!("/orders/{hash}"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(
        (order["status"].as_str(), order["filled"].as_str()),
        (Some("partially_filled"), Some("1000"))
    );
    assert_eq!(
        call(&app, "GET", &format!("/orders/{:#x}", U256::ZERO), None)
            .await
            .0,
        StatusCode::BAD_REQUEST
    );

    let (_, fills) = call(&app, "GET", "/fills", None).await;
    assert_eq!(fills.as_array().unwrap().len(), 1);
    assert_eq!(fills[0]["maker_hash"], hash);
    let (_, none) = call(&app, "GET", "/fills?after=0", None).await;
    assert_eq!(none, json!([]));

    let (status, health) = call(&app, "GET", "/health", None).await;
    assert_eq!(
        (status, health["status"].as_str(), health["last_seq"].as_u64()),
        (StatusCode::OK, Some("ok"), Some(3))
    );
}

#[tokio::test]
async fn websocket_snapshot_then_lot_events_in_order() {
    let svc = service().await;
    svc.submit(Command::RegisterLot {
        lot_id: U256::from(LOT),
        expiry_day: EXPIRY,
    })
    .await
    .unwrap();
    svc.submit(Command::RegisterLot {
        lot_id: U256::from(2),
        expiry_day: EXPIRY,
    })
    .await
    .unwrap();
    let e = svc.read(Clone::clone).await;
    let a = signer(4);
    let resting = ask(a.address(), 1_000, P25, 1);
    svc.submit(Command::PlaceOrder {
        signature: sign(&e, &resting, &a),
        order: resting,
    })
    .await
    .unwrap();

    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(axum::serve(listener, router(Arc::clone(&svc))).into_future());
    let (mut socket, _) = tokio_tungstenite::connect_async(format!("ws://{addr}/ws?lot=1"))
        .await
        .unwrap();

    let next = |m: tokio_tungstenite::tungstenite::Message| -> Value {
        serde_json::from_str(m.to_text().unwrap()).unwrap()
    };
    let snapshot = next(socket.next().await.unwrap().unwrap());
    assert_eq!(snapshot["type"], "snapshot");
    assert_eq!(snapshot["book"]["last_seq"], 3);
    assert_eq!(snapshot["book"]["asks"][0]["grams"], "1000");

    // An order on lot 2 is not streamed; the day change (global) and lot 1's fill are.
    let mut other = ask(a.address(), 1_000, P25, 2);
    other.lot_id = U256::from(2);
    svc.submit(Command::PlaceOrder {
        signature: sign(&e, &other, &a),
        order: other,
    })
    .await
    .unwrap();
    svc.submit(Command::AdvanceDay { day: 1 }).await.unwrap();
    let b = signer(5);
    let taker = bid(b.address(), 1_000, P25, 3);
    svc.submit(Command::PlaceOrder {
        signature: sign(&e, &taker, &b),
        order: taker,
    })
    .await
    .unwrap();

    let mut seen = Vec::new();
    while seen.len() < 3 {
        let msg = next(socket.next().await.unwrap().unwrap());
        assert_eq!(msg["type"], "event");
        seen.push((
            msg["seq"].as_u64().unwrap(),
            msg["event"]["type"].as_str().unwrap().to_owned(),
        ));
    }
    assert_eq!(
        seen,
        [
            (5, "day_advanced".to_owned()),
            (6, "accepted".to_owned()),
            (6, "filled".to_owned())
        ]
    );

    let unknown = tokio_tungstenite::connect_async(format!("ws://{addr}/ws?lot=9")).await;
    assert!(unknown.is_err(), "an unknown lot is refused before the upgrade");
}

#[tokio::test]
async fn trader_orders_signatures_and_state() {
    let svc = service().await;
    let app = router(Arc::clone(&svc));
    svc.submit(Command::RegisterLot {
        lot_id: U256::from(LOT),
        expiry_day: EXPIRY,
    })
    .await
    .unwrap();
    svc.submit(Command::EpochChanged {
        trader: signer(5).address(),
        epoch: 2,
    })
    .await
    .unwrap();
    let e = svc.read(Clone::clone).await;
    let a = signer(4);
    let first = ask(a.address(), 1_000, P25, 1);
    let second = ask(a.address(), 2_000, P25 + TICK, 2);
    let sig = sign(&e, &first, &a);
    svc.submit(Command::PlaceOrder {
        order: first.clone(),
        signature: sig.clone(),
    })
    .await
    .unwrap();
    svc.submit(Command::PlaceOrder {
        signature: sign(&e, &second, &a),
        order: second,
    })
    .await
    .unwrap();
    svc.submit(Command::Cancel {
        order_hash: e.order_hash(&first),
    })
    .await
    .unwrap();

    let trader = format!("{:#x}", a.address());
    let (status, open) = call(&app, "GET", &format!("/orders?trader={trader}"), None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(open.as_array().unwrap().len(), 1);
    assert_eq!(open[0]["remaining"], "2000");
    let (_, all) = call(
        &app,
        "GET",
        &format!(
            "/orders?trader={}&status=all",
            trader.to_uppercase().replacen("0X", "0x", 1)
        ),
        None,
    )
    .await;
    assert_eq!(
        all.as_array()
            .unwrap()
            .iter()
            .map(|o| o["status"].as_str().unwrap())
            .collect::<Vec<_>>(),
        ["cancelled", "open"]
    );
    assert_eq!(all[0]["signature"], citrus_engine::num::hex_bytes::encode(&sig));
    assert_eq!(
        call(&app, "GET", "/orders?trader=nope", None).await.0,
        StatusCode::BAD_REQUEST
    );
    assert_eq!(
        call(&app, "GET", &format!("/orders?trader={trader}&status=x"), None)
            .await
            .0,
        StatusCode::BAD_REQUEST
    );

    let (status, state) = call(&app, "GET", "/state", None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(state["day"], 0);
    assert_eq!(state["lots"]["1"], json!({"expiry_day": EXPIRY, "open": true}));
    assert_eq!(state["epochs"][format!("{:#x}", signer(5).address())], "2");
}
