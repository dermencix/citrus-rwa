//! The shared EIP-712 spot order vector (contracts/test/vectors/spot_order.json), also checked in
//! Solidity, Python and TypeScript.

use alloy_primitives::{Address, B256, U256, keccak256};
use alloy_signer::SignerSync;
use alloy_signer_local::{MnemonicBuilder, coins_bip39::English};
use alloy_sol_types::{Eip712Domain, SolStruct};
use citrus_engine::num::hex_bytes;
use citrus_engine::order::{self, Order, abi};
use serde_json::Value;

fn vector() -> Value {
    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../contracts/test/vectors/spot_order.json"
    );
    serde_json::from_str(&std::fs::read_to_string(path).expect("vector file")).expect("vector json")
}

fn text(v: &Value, key: &str) -> String {
    v.pointer(key)
        .and_then(Value::as_str)
        .unwrap_or_else(|| panic!("{key}"))
        .to_owned()
}

fn uint(v: &Value, key: &str) -> U256 {
    U256::from_str_radix(&text(v, key), 10).unwrap()
}

fn hash(v: &Value, key: &str) -> B256 {
    text(v, key).parse().unwrap()
}

fn vector_order(v: &Value) -> Order {
    Order {
        trader: text(v, "/order/trader").to_ascii_lowercase().parse().unwrap(),
        side: text(v, "/order/side").parse().unwrap(),
        lot_id: uint(v, "/order/lotId"),
        amount: uint(v, "/order/amount"),
        price_per_gram: uint(v, "/order/pricePerGram"),
        valid_until_day: text(v, "/order/validUntilDay").parse().unwrap(),
        epoch: text(v, "/order/epoch").parse().unwrap(),
        salt: uint(v, "/order/salt"),
        post_only: v.pointer("/order/postOnly").and_then(Value::as_bool).unwrap(),
    }
}

fn vector_domain(v: &Value) -> Eip712Domain {
    let contract: Address = text(v, "/domain/verifyingContract").parse().unwrap();
    order::domain(text(v, "/domain/chainId").parse().unwrap(), contract)
}

#[test]
fn type_hash_and_type_string() {
    let v = vector();
    let type_string = abi::Order::eip712_encode_type();
    assert_eq!(
        type_string,
        "Order(address trader,uint8 side,uint256 lotId,uint256 amount,uint256 pricePerGram,\
         uint32 validUntilDay,uint64 epoch,uint256 salt,bool postOnly)"
    );
    assert_eq!(keccak256(type_string.as_bytes()), hash(&v, "/typeHash"));
}

#[test]
fn domain_struct_and_digest() {
    let v = vector();
    let o = vector_order(&v);
    assert_eq!(vector_domain(&v).separator(), hash(&v, "/domainSeparator"));
    assert_eq!(o.to_abi().eip712_hash_struct(), hash(&v, "/structHash"));
    assert_eq!(o.hash(&vector_domain(&v)), hash(&v, "/digest"));
}

#[test]
fn signature_recovers_and_is_deterministic() {
    let v = vector();
    let o = vector_order(&v);
    let digest = o.hash(&vector_domain(&v));
    let raw = hex_bytes::decode(&text(&v, "/signature")).unwrap();
    assert_eq!(order::recover_signer(&digest, &raw), Some(o.trader));

    let index = u32::try_from(v.pointer("/traderIndex").and_then(Value::as_u64).unwrap()).unwrap();
    let signer = MnemonicBuilder::<English>::default()
        .phrase(text(&v, "/mnemonic"))
        .index(index)
        .unwrap()
        .build()
        .unwrap();
    assert_eq!(signer.address(), o.trader);
    let signature = signer.sign_hash_sync(&digest).unwrap();
    assert_eq!(signature.as_bytes().to_vec(), raw);
}

#[test]
fn order_json_round_trip() {
    let v = vector();
    let o = vector_order(&v);
    let json = serde_json::to_value(&o).unwrap();
    assert_eq!(json["trader"], "0x15d34aaf54267db7d7c367839aaf71a00a2c6a65");
    assert_eq!(json["salt"], text(&v, "/order/salt"));
    assert_eq!(json["lotId"], "1");
    let back: Order = serde_json::from_value(json).unwrap();
    assert_eq!(back, o);
}
