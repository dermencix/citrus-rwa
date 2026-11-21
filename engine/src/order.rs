//! EIP-712 spot orders: the same struct, domain and hash as `CitrusSpotSettlement.hashOrder`
//! (ADR-0009), pinned by the shared vector `contracts/test/vectors/spot_order.json`.

use alloy_primitives::{Address, B256, Signature, U256};
use alloy_sol_types::{Eip712Domain, SolStruct};
use serde::{Deserialize, Serialize};

use crate::num;

pub const DOMAIN_NAME: &str = "CitrusSpotSettlement";
pub const DOMAIN_VERSION: &str = "1";
pub const BUY: u8 = 0;
pub const SELL: u8 = 1;
/// 0.01 SIM/kg in SIM-wei per gram.
pub const PRICE_TICK: U256 = U256::from_limbs([10_000_000_000_000, 0, 0, 0]);
pub const MIN_ORDER_GRAMS: U256 = U256::from_limbs([1_000, 0, 0, 0]);

pub mod abi {
    alloy_sol_types::sol! {
        /// `Order(address trader,uint8 side,uint256 lotId,uint256 amount,uint256 pricePerGram,
        /// uint32 validUntilDay,uint64 epoch,uint256 salt,bool postOnly)`
        #[derive(Debug, PartialEq, Eq)]
        struct Order {
            address trader;
            uint8 side;
            uint256 lotId;
            uint256 amount;
            uint256 pricePerGram;
            uint32 validUntilDay;
            uint64 epoch;
            uint256 salt;
            bool postOnly;
        }
    }
}

/// A signed limit order as the API sends it (camelCase keys, wide integers as decimal strings).
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Order {
    #[serde(with = "num::addr")]
    pub trader: Address,
    pub side: u8,
    #[serde(with = "num::dec")]
    pub lot_id: U256,
    #[serde(with = "num::dec")]
    pub amount: U256,
    #[serde(with = "num::dec")]
    pub price_per_gram: U256,
    pub valid_until_day: u32,
    #[serde(with = "num::dec_u64")]
    pub epoch: u64,
    #[serde(with = "num::dec")]
    pub salt: U256,
    pub post_only: bool,
}

impl Order {
    pub fn to_abi(&self) -> abi::Order {
        abi::Order {
            trader: self.trader,
            side: self.side,
            lotId: self.lot_id,
            amount: self.amount,
            pricePerGram: self.price_per_gram,
            validUntilDay: self.valid_until_day,
            epoch: self.epoch,
            salt: self.salt,
            postOnly: self.post_only,
        }
    }

    /// EIP-712 digest: what the trader signs and the order's id on chain.
    pub fn hash(&self, domain: &Eip712Domain) -> B256 {
        self.to_abi().eip712_signing_hash(domain)
    }

    pub fn is_buy(&self) -> bool {
        self.side == BUY
    }
}

pub fn domain(chain_id: u64, contract: Address) -> Eip712Domain {
    Eip712Domain::new(
        Some(DOMAIN_NAME.into()),
        Some(DOMAIN_VERSION.into()),
        Some(U256::from(chain_id)),
        Some(contract),
        None,
    )
}

/// The address that signed `digest`, if `signature` is a valid 65-byte ECDSA signature.
pub fn recover_signer(digest: &B256, signature: &[u8]) -> Option<Address> {
    let signature = Signature::from_raw(signature).ok()?;
    signature.recover_address_from_prehash(digest).ok()
}
