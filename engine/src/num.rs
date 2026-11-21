//! JSON encodings shared with the Python API: wide integers as decimal strings, addresses and
//! hashes as lowercase 0x-hex.

use alloy_primitives::{Address, B256, U256};
use serde::{Deserialize, Deserializer, Serializer};

fn decimal<'de, D: Deserializer<'de>>(d: D) -> Result<String, D::Error> {
    let text = String::deserialize(d)?;
    if text.is_empty() || !text.bytes().all(|b| b.is_ascii_digit()) {
        return Err(serde::de::Error::custom(format!(
            "not a decimal integer: {text:?}"
        )));
    }
    Ok(text)
}

pub mod dec {
    use super::{Deserializer, Serializer, U256, decimal};

    pub fn serialize<S: Serializer>(value: &U256, s: S) -> Result<S::Ok, S::Error> {
        s.serialize_str(&value.to_string())
    }

    pub fn deserialize<'de, D: Deserializer<'de>>(d: D) -> Result<U256, D::Error> {
        U256::from_str_radix(&decimal(d)?, 10).map_err(serde::de::Error::custom)
    }
}

pub mod dec_u64 {
    use super::{Deserializer, Serializer, decimal};

    pub fn serialize<S: Serializer>(value: &u64, s: S) -> Result<S::Ok, S::Error> {
        s.serialize_str(&value.to_string())
    }

    pub fn deserialize<'de, D: Deserializer<'de>>(d: D) -> Result<u64, D::Error> {
        decimal(d)?.parse().map_err(serde::de::Error::custom)
    }
}

pub mod addr {
    use super::{Address, Deserialize, Deserializer, Serializer};

    pub fn serialize<S: Serializer>(value: &Address, s: S) -> Result<S::Ok, S::Error> {
        s.serialize_str(&format!("{value:#x}"))
    }

    pub fn deserialize<'de, D: Deserializer<'de>>(d: D) -> Result<Address, D::Error> {
        // Lowercased first: checksum casing is not required (the API sends lowercase).
        String::deserialize(d)?
            .to_ascii_lowercase()
            .parse()
            .map_err(serde::de::Error::custom)
    }
}

pub mod hash {
    use super::{B256, Deserialize, Deserializer, Serializer};

    pub fn serialize<S: Serializer>(value: &B256, s: S) -> Result<S::Ok, S::Error> {
        s.serialize_str(&format!("{value:#x}"))
    }

    pub fn deserialize<'de, D: Deserializer<'de>>(d: D) -> Result<B256, D::Error> {
        String::deserialize(d)?.parse().map_err(serde::de::Error::custom)
    }
}

pub mod hex_bytes {
    use std::fmt::Write;

    use super::{Deserialize, Deserializer, Serializer};

    pub fn encode(value: &[u8]) -> String {
        let mut out = String::with_capacity(2 + value.len() * 2);
        out.push_str("0x");
        for b in value {
            let _ = write!(out, "{b:02x}");
        }
        out
    }

    pub fn decode(text: &str) -> Option<Vec<u8>> {
        let digits = text.strip_prefix("0x").unwrap_or(text);
        if !digits.len().is_multiple_of(2) {
            return None;
        }
        (0..digits.len())
            .step_by(2)
            .map(|i| u8::from_str_radix(digits.get(i..i + 2)?, 16).ok())
            .collect()
    }

    pub fn serialize<S: Serializer>(value: &[u8], s: S) -> Result<S::Ok, S::Error> {
        s.serialize_str(&encode(value))
    }

    pub fn deserialize<'de, D: Deserializer<'de>>(d: D) -> Result<Vec<u8>, D::Error> {
        decode(&String::deserialize(d)?).ok_or_else(|| serde::de::Error::custom("not 0x-hex bytes"))
    }
}
