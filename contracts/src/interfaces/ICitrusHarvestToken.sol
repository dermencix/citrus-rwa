// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @notice Standard lot definition. Identical specs map to the same lot id, so units are fungible.
struct LotSpec {
    uint16 cropId; // product + variety, e.g. Washington navel
    uint8 grade; // quality class, 1 = A
    uint32 locationId; // orchard / region
    uint32 harvestWeek; // harvest day / 7
    uint8 storageClass; // e.g. 1 = cold storage
    uint32 expiryDay; // last valid simulation day (inclusive)
}

enum LotStatus {
    None,
    Active,
    Expired,
    Closed
}

interface ICitrusHarvestToken {
    function getOrCreateLot(LotSpec calldata spec) external returns (uint256 lotId);
    function mint(address to, uint256 lotId, uint256 grams) external;
    function lotStatus(uint256 lotId) external view returns (LotStatus);
}
