//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
// CitrusHarvestToken
//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

export const citrusHarvestTokenAbi = [
  {
    type: "constructor",
    inputs: [
      { name: "admin", internalType: "address", type: "address" },
      { name: "clock_", internalType: "contract ISimClock", type: "address" },
      { name: "uri_", internalType: "string", type: "string" },
    ],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "DEFAULT_ADMIN_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "LOT_MANAGER_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "MINTER_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "id", internalType: "uint256", type: "uint256" },
    ],
    name: "balanceOf",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "accounts", internalType: "address[]", type: "address[]" },
      { name: "ids", internalType: "uint256[]", type: "uint256[]" },
    ],
    name: "balanceOfBatch",
    outputs: [{ name: "", internalType: "uint256[]", type: "uint256[]" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "id", internalType: "uint256", type: "uint256" },
      { name: "value", internalType: "uint256", type: "uint256" },
    ],
    name: "burn",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "ids", internalType: "uint256[]", type: "uint256[]" },
      { name: "values", internalType: "uint256[]", type: "uint256[]" },
    ],
    name: "burnBatch",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "clock",
    outputs: [{ name: "", internalType: "contract ISimClock", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "id", internalType: "uint256", type: "uint256" }],
    name: "exists",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      {
        name: "spec",
        internalType: "struct LotSpec",
        type: "tuple",
        components: [
          { name: "cropId", internalType: "uint16", type: "uint16" },
          { name: "grade", internalType: "uint8", type: "uint8" },
          { name: "locationId", internalType: "uint32", type: "uint32" },
          { name: "harvestWeek", internalType: "uint32", type: "uint32" },
          { name: "storageClass", internalType: "uint8", type: "uint8" },
          { name: "expiryDay", internalType: "uint32", type: "uint32" },
        ],
      },
    ],
    name: "getOrCreateLot",
    outputs: [{ name: "lotId", internalType: "uint256", type: "uint256" }],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "role", internalType: "bytes32", type: "bytes32" }],
    name: "getRoleAdmin",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "grantRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "hasRole",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "operator", internalType: "address", type: "address" },
    ],
    name: "isApprovedForAll",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "lotId", internalType: "uint256", type: "uint256" }],
    name: "isExpired",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "lotCount",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "lotKey", internalType: "bytes32", type: "bytes32" }],
    name: "lotIdByKey",
    outputs: [{ name: "lotId", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      {
        name: "spec",
        internalType: "struct LotSpec",
        type: "tuple",
        components: [
          { name: "cropId", internalType: "uint16", type: "uint16" },
          { name: "grade", internalType: "uint8", type: "uint8" },
          { name: "locationId", internalType: "uint32", type: "uint32" },
          { name: "harvestWeek", internalType: "uint32", type: "uint32" },
          { name: "storageClass", internalType: "uint8", type: "uint8" },
          { name: "expiryDay", internalType: "uint32", type: "uint32" },
        ],
      },
    ],
    name: "lotKey",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "pure",
  },
  {
    type: "function",
    inputs: [{ name: "lotId", internalType: "uint256", type: "uint256" }],
    name: "lotSpec",
    outputs: [
      {
        name: "",
        internalType: "struct LotSpec",
        type: "tuple",
        components: [
          { name: "cropId", internalType: "uint16", type: "uint16" },
          { name: "grade", internalType: "uint8", type: "uint8" },
          { name: "locationId", internalType: "uint32", type: "uint32" },
          { name: "harvestWeek", internalType: "uint32", type: "uint32" },
          { name: "storageClass", internalType: "uint8", type: "uint8" },
          { name: "expiryDay", internalType: "uint32", type: "uint32" },
        ],
      },
    ],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "lotId", internalType: "uint256", type: "uint256" }],
    name: "lotStatus",
    outputs: [{ name: "", internalType: "enum LotStatus", type: "uint8" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "to", internalType: "address", type: "address" },
      { name: "lotId", internalType: "uint256", type: "uint256" },
      { name: "grams", internalType: "uint256", type: "uint256" },
    ],
    name: "mint",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "callerConfirmation", internalType: "address", type: "address" },
    ],
    name: "renounceRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "revokeRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "from", internalType: "address", type: "address" },
      { name: "to", internalType: "address", type: "address" },
      { name: "ids", internalType: "uint256[]", type: "uint256[]" },
      { name: "values", internalType: "uint256[]", type: "uint256[]" },
      { name: "data", internalType: "bytes", type: "bytes" },
    ],
    name: "safeBatchTransferFrom",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "from", internalType: "address", type: "address" },
      { name: "to", internalType: "address", type: "address" },
      { name: "id", internalType: "uint256", type: "uint256" },
      { name: "value", internalType: "uint256", type: "uint256" },
      { name: "data", internalType: "bytes", type: "bytes" },
    ],
    name: "safeTransferFrom",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "operator", internalType: "address", type: "address" },
      { name: "approved", internalType: "bool", type: "bool" },
    ],
    name: "setApprovalForAll",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "interfaceId", internalType: "bytes4", type: "bytes4" }],
    name: "supportsInterface",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "totalSupply",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "id", internalType: "uint256", type: "uint256" }],
    name: "totalSupply",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    name: "uri",
    outputs: [{ name: "", internalType: "string", type: "string" }],
    stateMutability: "view",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "operator",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      { name: "approved", internalType: "bool", type: "bool", indexed: false },
    ],
    name: "ApprovalForAll",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "lotId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "lotKey",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
      {
        name: "spec",
        internalType: "struct LotSpec",
        type: "tuple",
        components: [
          { name: "cropId", internalType: "uint16", type: "uint16" },
          { name: "grade", internalType: "uint8", type: "uint8" },
          { name: "locationId", internalType: "uint32", type: "uint32" },
          { name: "harvestWeek", internalType: "uint32", type: "uint32" },
          { name: "storageClass", internalType: "uint8", type: "uint8" },
          { name: "expiryDay", internalType: "uint32", type: "uint32" },
        ],
        indexed: false,
      },
    ],
    name: "LotCreated",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "previousAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
      {
        name: "newAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
    ],
    name: "RoleAdminChanged",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleGranted",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleRevoked",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "operator",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      { name: "from", internalType: "address", type: "address", indexed: true },
      { name: "to", internalType: "address", type: "address", indexed: true },
      {
        name: "ids",
        internalType: "uint256[]",
        type: "uint256[]",
        indexed: false,
      },
      {
        name: "values",
        internalType: "uint256[]",
        type: "uint256[]",
        indexed: false,
      },
    ],
    name: "TransferBatch",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "operator",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      { name: "from", internalType: "address", type: "address", indexed: true },
      { name: "to", internalType: "address", type: "address", indexed: true },
      { name: "id", internalType: "uint256", type: "uint256", indexed: false },
      {
        name: "value",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
    ],
    name: "TransferSingle",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "value", internalType: "string", type: "string", indexed: false },
      { name: "id", internalType: "uint256", type: "uint256", indexed: true },
    ],
    name: "URI",
  },
  { type: "error", inputs: [], name: "AccessControlBadConfirmation" },
  {
    type: "error",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "neededRole", internalType: "bytes32", type: "bytes32" },
    ],
    name: "AccessControlUnauthorizedAccount",
  },
  {
    type: "error",
    inputs: [
      { name: "sender", internalType: "address", type: "address" },
      { name: "balance", internalType: "uint256", type: "uint256" },
      { name: "needed", internalType: "uint256", type: "uint256" },
      { name: "tokenId", internalType: "uint256", type: "uint256" },
    ],
    name: "ERC1155InsufficientBalance",
  },
  {
    type: "error",
    inputs: [{ name: "approver", internalType: "address", type: "address" }],
    name: "ERC1155InvalidApprover",
  },
  {
    type: "error",
    inputs: [
      { name: "idsLength", internalType: "uint256", type: "uint256" },
      { name: "valuesLength", internalType: "uint256", type: "uint256" },
    ],
    name: "ERC1155InvalidArrayLength",
  },
  {
    type: "error",
    inputs: [{ name: "operator", internalType: "address", type: "address" }],
    name: "ERC1155InvalidOperator",
  },
  {
    type: "error",
    inputs: [{ name: "receiver", internalType: "address", type: "address" }],
    name: "ERC1155InvalidReceiver",
  },
  {
    type: "error",
    inputs: [{ name: "sender", internalType: "address", type: "address" }],
    name: "ERC1155InvalidSender",
  },
  {
    type: "error",
    inputs: [
      { name: "operator", internalType: "address", type: "address" },
      { name: "owner", internalType: "address", type: "address" },
    ],
    name: "ERC1155MissingApprovalForAll",
  },
  { type: "error", inputs: [], name: "InvalidLotSpec" },
  {
    type: "error",
    inputs: [
      { name: "lotId", internalType: "uint256", type: "uint256" },
      { name: "expiryDay", internalType: "uint32", type: "uint32" },
      { name: "today", internalType: "uint32", type: "uint32" },
    ],
    name: "LotExpired",
  },
  {
    type: "error",
    inputs: [{ name: "lotId", internalType: "uint256", type: "uint256" }],
    name: "UnknownLot",
  },
  { type: "error", inputs: [], name: "ZeroAddress" },
] as const;

//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
// CitrusMarketplace
//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

export const citrusMarketplaceAbi = [
  {
    type: "constructor",
    inputs: [
      { name: "admin", internalType: "address", type: "address" },
      { name: "clock_", internalType: "contract ISimClock", type: "address" },
      { name: "sim_", internalType: "contract IERC20", type: "address" },
      { name: "trees_", internalType: "contract IERC721", type: "address" },
      {
        name: "harvestToken_",
        internalType: "contract IERC1155",
        type: "address",
      },
      { name: "treasury_", internalType: "address", type: "address" },
      { name: "feeBps_", internalType: "uint16", type: "uint16" },
    ],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "BPS_DENOMINATOR",
    outputs: [{ name: "", internalType: "uint16", type: "uint16" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "DEFAULT_ADMIN_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "MAX_FEE_BPS",
    outputs: [{ name: "", internalType: "uint16", type: "uint16" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "NO_EXPIRY",
    outputs: [{ name: "", internalType: "uint32", type: "uint32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "listingId", internalType: "uint256", type: "uint256" },
      { name: "amount", internalType: "uint256", type: "uint256" },
      { name: "maxPricePerUnit", internalType: "uint256", type: "uint256" },
      { name: "expectedSnapshots", internalType: "uint32", type: "uint32" },
    ],
    name: "buy",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "listingId", internalType: "uint256", type: "uint256" }],
    name: "cancel",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "clock",
    outputs: [{ name: "", internalType: "contract ISimClock", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "feeBps",
    outputs: [{ name: "", internalType: "uint16", type: "uint16" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "listingId", internalType: "uint256", type: "uint256" }],
    name: "getListing",
    outputs: [
      {
        name: "",
        internalType: "struct CitrusMarketplace.Listing",
        type: "tuple",
        components: [
          { name: "seller", internalType: "address", type: "address" },
          {
            name: "assetType",
            internalType: "enum CitrusMarketplace.AssetType",
            type: "uint8",
          },
          { name: "tokenId", internalType: "uint256", type: "uint256" },
          { name: "remaining", internalType: "uint256", type: "uint256" },
          { name: "pricePerUnit", internalType: "uint256", type: "uint256" },
          { name: "active", internalType: "bool", type: "bool" },
          { name: "validUntilDay", internalType: "uint32", type: "uint32" },
          { name: "epoch", internalType: "uint64", type: "uint64" },
          { name: "treeTransfers", internalType: "uint64", type: "uint64" },
        ],
      },
    ],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "role", internalType: "bytes32", type: "bytes32" }],
    name: "getRoleAdmin",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "grantRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "harvestToken",
    outputs: [{ name: "", internalType: "contract IERC1155", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "hasRole",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "incrementEpoch",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      {
        name: "assetType",
        internalType: "enum CitrusMarketplace.AssetType",
        type: "uint8",
      },
      { name: "tokenId", internalType: "uint256", type: "uint256" },
      { name: "amount", internalType: "uint256", type: "uint256" },
      { name: "pricePerUnit", internalType: "uint256", type: "uint256" },
      { name: "validUntilDay", internalType: "uint32", type: "uint32" },
    ],
    name: "list",
    outputs: [{ name: "listingId", internalType: "uint256", type: "uint256" }],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "listingCount",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "pricePerUnit", internalType: "uint256", type: "uint256" },
      { name: "amount", internalType: "uint256", type: "uint256" },
    ],
    name: "quote",
    outputs: [
      { name: "total", internalType: "uint256", type: "uint256" },
      { name: "fee", internalType: "uint256", type: "uint256" },
    ],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "callerConfirmation", internalType: "address", type: "address" },
    ],
    name: "renounceRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "revokeRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "seller", internalType: "address", type: "address" }],
    name: "sellerEpoch",
    outputs: [{ name: "epoch", internalType: "uint64", type: "uint64" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "feeBps_", internalType: "uint16", type: "uint16" }],
    name: "setFeeBps",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "treasury_", internalType: "address", type: "address" }],
    name: "setTreasury",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "sim",
    outputs: [{ name: "", internalType: "contract IERC20", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "interfaceId", internalType: "bytes4", type: "bytes4" }],
    name: "supportsInterface",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "treasury",
    outputs: [{ name: "", internalType: "address", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "trees",
    outputs: [{ name: "", internalType: "contract IERC721", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "listingId", internalType: "uint256", type: "uint256" },
      { name: "pricePerUnit", internalType: "uint256", type: "uint256" },
    ],
    name: "updatePrice",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "listingId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
    ],
    name: "Cancelled",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "feeBps",
        internalType: "uint16",
        type: "uint16",
        indexed: false,
      },
    ],
    name: "FeeSet",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "listingId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "seller",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "assetType",
        internalType: "enum CitrusMarketplace.AssetType",
        type: "uint8",
        indexed: false,
      },
      {
        name: "tokenId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "amount",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
      {
        name: "pricePerUnit",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
      {
        name: "validUntilDay",
        internalType: "uint32",
        type: "uint32",
        indexed: false,
      },
      { name: "epoch", internalType: "uint64", type: "uint64", indexed: false },
      {
        name: "treeTransfers",
        internalType: "uint64",
        type: "uint64",
        indexed: false,
      },
    ],
    name: "Listed",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "listingId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "pricePerUnit",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
    ],
    name: "PriceUpdated",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "listingId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "buyer",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "seller",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "amount",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
      {
        name: "totalPrice",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
      { name: "fee", internalType: "uint256", type: "uint256", indexed: false },
    ],
    name: "Purchased",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "previousAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
      {
        name: "newAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
    ],
    name: "RoleAdminChanged",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleGranted",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleRevoked",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "seller",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      { name: "epoch", internalType: "uint64", type: "uint64", indexed: false },
    ],
    name: "SellerEpochIncremented",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "treasury",
        internalType: "address",
        type: "address",
        indexed: false,
      },
    ],
    name: "TreasurySet",
  },
  { type: "error", inputs: [], name: "AccessControlBadConfirmation" },
  {
    type: "error",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "neededRole", internalType: "bytes32", type: "bytes32" },
    ],
    name: "AccessControlUnauthorizedAccount",
  },
  { type: "error", inputs: [], name: "InvalidAmount" },
  {
    type: "error",
    inputs: [{ name: "feeBps", internalType: "uint16", type: "uint16" }],
    name: "InvalidFee",
  },
  { type: "error", inputs: [], name: "InvalidPrice" },
  {
    type: "error",
    inputs: [
      { name: "validUntilDay", internalType: "uint32", type: "uint32" },
      { name: "today", internalType: "uint32", type: "uint32" },
    ],
    name: "InvalidValidUntil",
  },
  {
    type: "error",
    inputs: [
      { name: "listingId", internalType: "uint256", type: "uint256" },
      { name: "validUntilDay", internalType: "uint32", type: "uint32" },
      { name: "today", internalType: "uint32", type: "uint32" },
    ],
    name: "ListingExpired",
  },
  {
    type: "error",
    inputs: [{ name: "listingId", internalType: "uint256", type: "uint256" }],
    name: "ListingInactive",
  },
  {
    type: "error",
    inputs: [{ name: "listingId", internalType: "uint256", type: "uint256" }],
    name: "ListingInvalidated",
  },
  {
    type: "error",
    inputs: [{ name: "listingId", internalType: "uint256", type: "uint256" }],
    name: "ListingStale",
  },
  { type: "error", inputs: [], name: "MarketplaceNotApproved" },
  { type: "error", inputs: [], name: "NotAssetOwner" },
  {
    type: "error",
    inputs: [{ name: "listingId", internalType: "uint256", type: "uint256" }],
    name: "NotSeller",
  },
  {
    type: "error",
    inputs: [
      { name: "pricePerUnit", internalType: "uint256", type: "uint256" },
      { name: "maxPricePerUnit", internalType: "uint256", type: "uint256" },
    ],
    name: "PriceAboveMax",
  },
  { type: "error", inputs: [], name: "ReentrancyGuardReentrantCall" },
  {
    type: "error",
    inputs: [{ name: "token", internalType: "address", type: "address" }],
    name: "SafeERC20FailedOperation",
  },
  {
    type: "error",
    inputs: [
      { name: "listingId", internalType: "uint256", type: "uint256" },
      { name: "expectedSnapshots", internalType: "uint32", type: "uint32" },
      { name: "snapshots", internalType: "uint32", type: "uint32" },
    ],
    name: "SeasonRightsChanged",
  },
  { type: "error", inputs: [], name: "SelfPurchase" },
  {
    type: "error",
    inputs: [{ name: "listingId", internalType: "uint256", type: "uint256" }],
    name: "UnknownListing",
  },
  { type: "error", inputs: [], name: "ZeroAddress" },
] as const;

//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
// CitrusPriceFeed
//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

export const citrusPriceFeedAbi = [
  {
    type: "constructor",
    inputs: [
      { name: "admin", internalType: "address", type: "address" },
      { name: "clock_", internalType: "contract ISimClock", type: "address" },
      { name: "heartbeatDays_", internalType: "uint32", type: "uint32" },
      { name: "maxDeviationBps_", internalType: "uint16", type: "uint16" },
    ],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "BPS_DENOMINATOR",
    outputs: [{ name: "", internalType: "uint16", type: "uint16" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "DEFAULT_ADMIN_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "FEEDER_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "ORACLE_ADMIN_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "REPORT_TYPEHASH",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      {
        name: "r",
        internalType: "struct CitrusPriceFeed.Report",
        type: "tuple",
        components: [
          { name: "cropId", internalType: "uint16", type: "uint16" },
          { name: "grade", internalType: "uint8", type: "uint8" },
          { name: "day", internalType: "uint32", type: "uint32" },
          { name: "pricePerGram", internalType: "uint256", type: "uint256" },
          { name: "sourceHash", internalType: "bytes32", type: "bytes32" },
        ],
      },
    ],
    name: "adminSubmit",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "clock",
    outputs: [{ name: "", internalType: "contract ISimClock", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      {
        name: "r",
        internalType: "struct CitrusPriceFeed.Report",
        type: "tuple",
        components: [
          { name: "cropId", internalType: "uint16", type: "uint16" },
          { name: "grade", internalType: "uint8", type: "uint8" },
          { name: "day", internalType: "uint32", type: "uint32" },
          { name: "pricePerGram", internalType: "uint256", type: "uint256" },
          { name: "sourceHash", internalType: "bytes32", type: "bytes32" },
        ],
      },
    ],
    name: "digest",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "eip712Domain",
    outputs: [
      { name: "fields", internalType: "bytes1", type: "bytes1" },
      { name: "name", internalType: "string", type: "string" },
      { name: "version", internalType: "string", type: "string" },
      { name: "chainId", internalType: "uint256", type: "uint256" },
      { name: "verifyingContract", internalType: "address", type: "address" },
      { name: "salt", internalType: "bytes32", type: "bytes32" },
      { name: "extensions", internalType: "uint256[]", type: "uint256[]" },
    ],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "role", internalType: "bytes32", type: "bytes32" }],
    name: "getRoleAdmin",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "grantRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "hasRole",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "heartbeatDays",
    outputs: [{ name: "", internalType: "uint32", type: "uint32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "grade", internalType: "uint8", type: "uint8" },
    ],
    name: "isFresh",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "grade", internalType: "uint8", type: "uint8" },
    ],
    name: "latest",
    outputs: [
      { name: "pricePerGram", internalType: "uint256", type: "uint256" },
      { name: "day", internalType: "uint32", type: "uint32" },
      { name: "sourceHash", internalType: "bytes32", type: "bytes32" },
    ],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "maxDeviationBps",
    outputs: [{ name: "", internalType: "uint16", type: "uint16" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "callerConfirmation", internalType: "address", type: "address" },
    ],
    name: "renounceRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "revokeRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "heartbeatDays_", internalType: "uint32", type: "uint32" },
      { name: "maxDeviationBps_", internalType: "uint16", type: "uint16" },
    ],
    name: "setConfig",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      {
        name: "r",
        internalType: "struct CitrusPriceFeed.Report",
        type: "tuple",
        components: [
          { name: "cropId", internalType: "uint16", type: "uint16" },
          { name: "grade", internalType: "uint8", type: "uint8" },
          { name: "day", internalType: "uint32", type: "uint32" },
          { name: "pricePerGram", internalType: "uint256", type: "uint256" },
          { name: "sourceHash", internalType: "bytes32", type: "bytes32" },
        ],
      },
      { name: "signature", internalType: "bytes", type: "bytes" },
    ],
    name: "submit",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "interfaceId", internalType: "bytes4", type: "bytes4" }],
    name: "supportsInterface",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  { type: "event", anonymous: false, inputs: [], name: "EIP712DomainChanged" },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "heartbeatDays",
        internalType: "uint32",
        type: "uint32",
        indexed: false,
      },
      {
        name: "maxDeviationBps",
        internalType: "uint16",
        type: "uint16",
        indexed: false,
      },
    ],
    name: "FeedConfigUpdated",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16", indexed: true },
      { name: "grade", internalType: "uint8", type: "uint8", indexed: true },
      { name: "day", internalType: "uint32", type: "uint32", indexed: false },
      {
        name: "pricePerGram",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
      {
        name: "sourceHash",
        internalType: "bytes32",
        type: "bytes32",
        indexed: false,
      },
      {
        name: "signer",
        internalType: "address",
        type: "address",
        indexed: false,
      },
      {
        name: "adminOverride",
        internalType: "bool",
        type: "bool",
        indexed: false,
      },
    ],
    name: "PriceReported",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "previousAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
      {
        name: "newAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
    ],
    name: "RoleAdminChanged",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleGranted",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleRevoked",
  },
  { type: "error", inputs: [], name: "AccessControlBadConfirmation" },
  {
    type: "error",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "neededRole", internalType: "bytes32", type: "bytes32" },
    ],
    name: "AccessControlUnauthorizedAccount",
  },
  {
    type: "error",
    inputs: [
      { name: "previous", internalType: "uint256", type: "uint256" },
      { name: "price", internalType: "uint256", type: "uint256" },
      { name: "maxDeviationBps", internalType: "uint16", type: "uint16" },
    ],
    name: "DeviationTooLarge",
  },
  { type: "error", inputs: [], name: "ECDSAInvalidSignature" },
  {
    type: "error",
    inputs: [{ name: "length", internalType: "uint256", type: "uint256" }],
    name: "ECDSAInvalidSignatureLength",
  },
  {
    type: "error",
    inputs: [{ name: "s", internalType: "bytes32", type: "bytes32" }],
    name: "ECDSAInvalidSignatureS",
  },
  {
    type: "error",
    inputs: [
      { name: "day", internalType: "uint32", type: "uint32" },
      { name: "today", internalType: "uint32", type: "uint32" },
    ],
    name: "FutureReport",
  },
  { type: "error", inputs: [], name: "InvalidConfig" },
  { type: "error", inputs: [], name: "InvalidReport" },
  { type: "error", inputs: [], name: "InvalidShortString" },
  {
    type: "error",
    inputs: [{ name: "signer", internalType: "address", type: "address" }],
    name: "SignerNotFeeder",
  },
  {
    type: "error",
    inputs: [
      { name: "day", internalType: "uint32", type: "uint32" },
      { name: "lastDay", internalType: "uint32", type: "uint32" },
    ],
    name: "StaleReport",
  },
  {
    type: "error",
    inputs: [{ name: "str", internalType: "string", type: "string" }],
    name: "StringTooLong",
  },
  { type: "error", inputs: [], name: "ZeroAddress" },
] as const;

//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
// CitrusSeasonManager
//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

export const citrusSeasonManagerAbi = [
  {
    type: "constructor",
    inputs: [
      { name: "admin", internalType: "address", type: "address" },
      { name: "clock_", internalType: "contract ISimClock", type: "address" },
      {
        name: "trees_",
        internalType: "contract ICitrusTreeNFT",
        type: "address",
      },
      {
        name: "harvestToken_",
        internalType: "contract ICitrusHarvestToken",
        type: "address",
      },
    ],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "AUDITOR_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "BPS_DENOMINATOR",
    outputs: [{ name: "", internalType: "uint16", type: "uint16" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "DEFAULT_ADMIN_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "MAX_BATCH",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "PRODUCER_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "reportId", internalType: "uint256", type: "uint256" }],
    name: "approveReport",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "seasonId", internalType: "uint256", type: "uint256" }],
    name: "beginSnapshot",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "seasonId", internalType: "uint256", type: "uint256" },
      { name: "treeId", internalType: "uint256", type: "uint256" },
      { name: "day", internalType: "uint32", type: "uint32" },
    ],
    name: "chooseHarvestDay",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "seasonId", internalType: "uint256", type: "uint256" },
      { name: "treeIds", internalType: "uint256[]", type: "uint256[]" },
      { name: "harvestDays", internalType: "uint32[]", type: "uint32[]" },
    ],
    name: "chooseHarvestDays",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "lotId", internalType: "uint256", type: "uint256" },
      { name: "recipient", internalType: "address", type: "address" },
    ],
    name: "claim",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "lotIds", internalType: "uint256[]", type: "uint256[]" },
      { name: "recipient", internalType: "address", type: "address" },
    ],
    name: "claimBatch",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "lotId", internalType: "uint256", type: "uint256" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "claimable",
    outputs: [{ name: "grams", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "clock",
    outputs: [{ name: "", internalType: "contract ISimClock", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "seasonId", internalType: "uint256", type: "uint256" }],
    name: "finalizeSeason",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "seasonId", internalType: "uint256", type: "uint256" }],
    name: "finalizeSnapshot",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "reportId", internalType: "uint256", type: "uint256" }],
    name: "getReport",
    outputs: [
      {
        name: "",
        internalType: "struct CitrusSeasonManager.HarvestReport",
        type: "tuple",
        components: [
          { name: "seasonId", internalType: "uint256", type: "uint256" },
          { name: "treeId", internalType: "uint256", type: "uint256" },
          { name: "grams", internalType: "uint64", type: "uint64" },
          { name: "grade", internalType: "uint8", type: "uint8" },
          { name: "reportHash", internalType: "bytes32", type: "bytes32" },
          { name: "submitter", internalType: "address", type: "address" },
          { name: "auditor", internalType: "address", type: "address" },
          {
            name: "status",
            internalType: "enum CitrusSeasonManager.ReportStatus",
            type: "uint8",
          },
          { name: "lotId", internalType: "uint256", type: "uint256" },
        ],
      },
    ],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "role", internalType: "bytes32", type: "bytes32" }],
    name: "getRoleAdmin",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "seasonId", internalType: "uint256", type: "uint256" }],
    name: "getSeason",
    outputs: [
      {
        name: "",
        internalType: "struct CitrusSeasonManager.Season",
        type: "tuple",
        components: [
          {
            name: "config",
            internalType: "struct CitrusSeasonManager.SeasonConfig",
            type: "tuple",
            components: [
              { name: "cropId", internalType: "uint16", type: "uint16" },
              { name: "marketingYear", internalType: "uint16", type: "uint16" },
              { name: "locationId", internalType: "uint32", type: "uint32" },
              { name: "producer", internalType: "address", type: "address" },
              {
                name: "windowStartDay",
                internalType: "uint32",
                type: "uint32",
              },
              { name: "windowEndDay", internalType: "uint32", type: "uint32" },
              {
                name: "planDeadlineDay",
                internalType: "uint32",
                type: "uint32",
              },
              { name: "dailyCapacity", internalType: "uint16", type: "uint16" },
              { name: "shelfLifeDays", internalType: "uint32", type: "uint32" },
              { name: "storageClass", internalType: "uint8", type: "uint8" },
              {
                name: "agreement",
                internalType: "struct CitrusSeasonManager.ProducerAgreement",
                type: "tuple",
                components: [
                  {
                    name: "kind",
                    internalType: "enum CitrusSeasonManager.AgreementKind",
                    type: "uint8",
                  },
                  {
                    name: "beneficiaryShareBps",
                    internalType: "uint16",
                    type: "uint16",
                  },
                  {
                    name: "fixedFeeWei",
                    internalType: "uint256",
                    type: "uint256",
                  },
                ],
              },
            ],
          },
          {
            name: "state",
            internalType: "enum CitrusSeasonManager.SeasonState",
            type: "uint8",
          },
          { name: "treeCount", internalType: "uint32", type: "uint32" },
          { name: "snapshotted", internalType: "uint32", type: "uint32" },
          { name: "planned", internalType: "uint32", type: "uint32" },
          { name: "approved", internalType: "uint32", type: "uint32" },
        ],
      },
    ],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "seasonId", internalType: "uint256", type: "uint256" },
      { name: "treeId", internalType: "uint256", type: "uint256" },
    ],
    name: "getTreeSeason",
    outputs: [
      {
        name: "",
        internalType: "struct CitrusSeasonManager.TreeSeason",
        type: "tuple",
        components: [
          { name: "beneficiary", internalType: "address", type: "address" },
          { name: "harvestDay", internalType: "uint32", type: "uint32" },
          { name: "planned", internalType: "bool", type: "bool" },
          { name: "latestReportId", internalType: "uint256", type: "uint256" },
        ],
      },
    ],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "grantRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "harvestToken",
    outputs: [
      {
        name: "",
        internalType: "contract ICitrusHarvestToken",
        type: "address",
      },
    ],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "hasRole",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "lotId", internalType: "uint256", type: "uint256" }],
    name: "lotApprovedGrams",
    outputs: [{ name: "grams", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "lotId", internalType: "uint256", type: "uint256" }],
    name: "lotClaimedGrams",
    outputs: [{ name: "grams", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      {
        name: "cfg",
        internalType: "struct CitrusSeasonManager.SeasonConfig",
        type: "tuple",
        components: [
          { name: "cropId", internalType: "uint16", type: "uint16" },
          { name: "marketingYear", internalType: "uint16", type: "uint16" },
          { name: "locationId", internalType: "uint32", type: "uint32" },
          { name: "producer", internalType: "address", type: "address" },
          { name: "windowStartDay", internalType: "uint32", type: "uint32" },
          { name: "windowEndDay", internalType: "uint32", type: "uint32" },
          { name: "planDeadlineDay", internalType: "uint32", type: "uint32" },
          { name: "dailyCapacity", internalType: "uint16", type: "uint16" },
          { name: "shelfLifeDays", internalType: "uint32", type: "uint32" },
          { name: "storageClass", internalType: "uint8", type: "uint8" },
          {
            name: "agreement",
            internalType: "struct CitrusSeasonManager.ProducerAgreement",
            type: "tuple",
            components: [
              {
                name: "kind",
                internalType: "enum CitrusSeasonManager.AgreementKind",
                type: "uint8",
              },
              {
                name: "beneficiaryShareBps",
                internalType: "uint16",
                type: "uint16",
              },
              { name: "fixedFeeWei", internalType: "uint256", type: "uint256" },
            ],
          },
        ],
      },
    ],
    name: "openSeason",
    outputs: [{ name: "seasonId", internalType: "uint256", type: "uint256" }],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "seasonId", internalType: "uint256", type: "uint256" },
      { name: "day", internalType: "uint32", type: "uint32" },
    ],
    name: "plannedOnDay",
    outputs: [{ name: "trees", internalType: "uint16", type: "uint16" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "seasonId", internalType: "uint256", type: "uint256" },
      { name: "treeId", internalType: "uint256", type: "uint256" },
      { name: "day", internalType: "uint32", type: "uint32" },
    ],
    name: "producerSetHarvestDay",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "seasonId", internalType: "uint256", type: "uint256" },
      { name: "treeIds", internalType: "uint256[]", type: "uint256[]" },
      { name: "harvestDays", internalType: "uint32[]", type: "uint32[]" },
    ],
    name: "producerSetHarvestDays",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "reportId", internalType: "uint256", type: "uint256" },
      { name: "reasonHash", internalType: "bytes32", type: "bytes32" },
    ],
    name: "rejectReport",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "callerConfirmation", internalType: "address", type: "address" },
    ],
    name: "renounceRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "reportCount",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "revokeRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "seasonCount",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "marketingYear", internalType: "uint16", type: "uint16" },
    ],
    name: "seasonIdOf",
    outputs: [{ name: "seasonId", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "seasonId", internalType: "uint256", type: "uint256" },
      { name: "treeIds", internalType: "uint256[]", type: "uint256[]" },
    ],
    name: "snapshotBatch",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "cropId", internalType: "uint16", type: "uint16" }],
    name: "snapshottingSeasonOf",
    outputs: [{ name: "seasonId", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "grams", internalType: "uint256", type: "uint256" },
      { name: "beneficiaryShareBps", internalType: "uint16", type: "uint16" },
    ],
    name: "splitHarvest",
    outputs: [
      { name: "beneficiaryGrams", internalType: "uint256", type: "uint256" },
      { name: "producerGrams", internalType: "uint256", type: "uint256" },
    ],
    stateMutability: "pure",
  },
  {
    type: "function",
    inputs: [{ name: "seasonId", internalType: "uint256", type: "uint256" }],
    name: "startHarvest",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "seasonId", internalType: "uint256", type: "uint256" },
      { name: "treeId", internalType: "uint256", type: "uint256" },
      { name: "grams", internalType: "uint64", type: "uint64" },
      { name: "grade", internalType: "uint8", type: "uint8" },
      { name: "reportHash", internalType: "bytes32", type: "bytes32" },
    ],
    name: "submitReport",
    outputs: [{ name: "reportId", internalType: "uint256", type: "uint256" }],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "interfaceId", internalType: "bytes4", type: "bytes4" }],
    name: "supportsInterface",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "trees",
    outputs: [{ name: "", internalType: "contract ICitrusTreeNFT", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "seasonId", internalType: "uint256", type: "uint256" },
      {
        name: "cfg",
        internalType: "struct CitrusSeasonManager.SeasonConfig",
        type: "tuple",
        components: [
          { name: "cropId", internalType: "uint16", type: "uint16" },
          { name: "marketingYear", internalType: "uint16", type: "uint16" },
          { name: "locationId", internalType: "uint32", type: "uint32" },
          { name: "producer", internalType: "address", type: "address" },
          { name: "windowStartDay", internalType: "uint32", type: "uint32" },
          { name: "windowEndDay", internalType: "uint32", type: "uint32" },
          { name: "planDeadlineDay", internalType: "uint32", type: "uint32" },
          { name: "dailyCapacity", internalType: "uint16", type: "uint16" },
          { name: "shelfLifeDays", internalType: "uint32", type: "uint32" },
          { name: "storageClass", internalType: "uint8", type: "uint8" },
          {
            name: "agreement",
            internalType: "struct CitrusSeasonManager.ProducerAgreement",
            type: "tuple",
            components: [
              {
                name: "kind",
                internalType: "enum CitrusSeasonManager.AgreementKind",
                type: "uint8",
              },
              {
                name: "beneficiaryShareBps",
                internalType: "uint16",
                type: "uint16",
              },
              { name: "fixedFeeWei", internalType: "uint256", type: "uint256" },
            ],
          },
        ],
      },
    ],
    name: "updateSeasonConfig",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "seasonId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "treeId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "beneficiary",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "BeneficiaryRecorded",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "lotId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "recipient",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "grams",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
    ],
    name: "Claimed",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "seasonId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "treeId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      { name: "day", internalType: "uint32", type: "uint32", indexed: false },
    ],
    name: "HarvestDayChosen",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "seasonId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "treeId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "previousDay",
        internalType: "uint32",
        type: "uint32",
        indexed: false,
      },
      { name: "day", internalType: "uint32", type: "uint32", indexed: false },
    ],
    name: "HarvestDaySetByProducer",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "reportId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "auditor",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "lotId",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
      {
        name: "beneficiaryGrams",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
      {
        name: "producerGrams",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
    ],
    name: "ReportApproved",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "reportId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "auditor",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "reasonHash",
        internalType: "bytes32",
        type: "bytes32",
        indexed: false,
      },
    ],
    name: "ReportRejected",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "reportId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "seasonId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "treeId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      { name: "grams", internalType: "uint64", type: "uint64", indexed: false },
      { name: "grade", internalType: "uint8", type: "uint8", indexed: false },
      {
        name: "reportHash",
        internalType: "bytes32",
        type: "bytes32",
        indexed: false,
      },
      {
        name: "submitter",
        internalType: "address",
        type: "address",
        indexed: false,
      },
    ],
    name: "ReportSubmitted",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "previousAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
      {
        name: "newAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
    ],
    name: "RoleAdminChanged",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleGranted",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleRevoked",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "seasonId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "config",
        internalType: "struct CitrusSeasonManager.SeasonConfig",
        type: "tuple",
        components: [
          { name: "cropId", internalType: "uint16", type: "uint16" },
          { name: "marketingYear", internalType: "uint16", type: "uint16" },
          { name: "locationId", internalType: "uint32", type: "uint32" },
          { name: "producer", internalType: "address", type: "address" },
          { name: "windowStartDay", internalType: "uint32", type: "uint32" },
          { name: "windowEndDay", internalType: "uint32", type: "uint32" },
          { name: "planDeadlineDay", internalType: "uint32", type: "uint32" },
          { name: "dailyCapacity", internalType: "uint16", type: "uint16" },
          { name: "shelfLifeDays", internalType: "uint32", type: "uint32" },
          { name: "storageClass", internalType: "uint8", type: "uint8" },
          {
            name: "agreement",
            internalType: "struct CitrusSeasonManager.ProducerAgreement",
            type: "tuple",
            components: [
              {
                name: "kind",
                internalType: "enum CitrusSeasonManager.AgreementKind",
                type: "uint8",
              },
              {
                name: "beneficiaryShareBps",
                internalType: "uint16",
                type: "uint16",
              },
              { name: "fixedFeeWei", internalType: "uint256", type: "uint256" },
            ],
          },
        ],
        indexed: false,
      },
    ],
    name: "SeasonConfigUpdated",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "seasonId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      { name: "cropId", internalType: "uint16", type: "uint16", indexed: true },
      {
        name: "marketingYear",
        internalType: "uint16",
        type: "uint16",
        indexed: false,
      },
      {
        name: "config",
        internalType: "struct CitrusSeasonManager.SeasonConfig",
        type: "tuple",
        components: [
          { name: "cropId", internalType: "uint16", type: "uint16" },
          { name: "marketingYear", internalType: "uint16", type: "uint16" },
          { name: "locationId", internalType: "uint32", type: "uint32" },
          { name: "producer", internalType: "address", type: "address" },
          { name: "windowStartDay", internalType: "uint32", type: "uint32" },
          { name: "windowEndDay", internalType: "uint32", type: "uint32" },
          { name: "planDeadlineDay", internalType: "uint32", type: "uint32" },
          { name: "dailyCapacity", internalType: "uint16", type: "uint16" },
          { name: "shelfLifeDays", internalType: "uint32", type: "uint32" },
          { name: "storageClass", internalType: "uint8", type: "uint8" },
          {
            name: "agreement",
            internalType: "struct CitrusSeasonManager.ProducerAgreement",
            type: "tuple",
            components: [
              {
                name: "kind",
                internalType: "enum CitrusSeasonManager.AgreementKind",
                type: "uint8",
              },
              {
                name: "beneficiaryShareBps",
                internalType: "uint16",
                type: "uint16",
              },
              { name: "fixedFeeWei", internalType: "uint256", type: "uint256" },
            ],
          },
        ],
        indexed: false,
      },
    ],
    name: "SeasonOpened",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "seasonId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "state",
        internalType: "enum CitrusSeasonManager.SeasonState",
        type: "uint8",
        indexed: false,
      },
    ],
    name: "SeasonStateChanged",
  },
  { type: "error", inputs: [], name: "AccessControlBadConfirmation" },
  {
    type: "error",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "neededRole", internalType: "bytes32", type: "bytes32" },
    ],
    name: "AccessControlUnauthorizedAccount",
  },
  {
    type: "error",
    inputs: [
      {
        name: "kind",
        internalType: "enum CitrusSeasonManager.AgreementKind",
        type: "uint8",
      },
    ],
    name: "AgreementNotSupported",
  },
  {
    type: "error",
    inputs: [{ name: "treeId", internalType: "uint256", type: "uint256" }],
    name: "AlreadySnapshotted",
  },
  {
    type: "error",
    inputs: [
      { name: "length", internalType: "uint256", type: "uint256" },
      { name: "max", internalType: "uint256", type: "uint256" },
    ],
    name: "BatchTooLarge",
  },
  {
    type: "error",
    inputs: [
      { name: "day", internalType: "uint32", type: "uint32" },
      { name: "capacity", internalType: "uint16", type: "uint16" },
    ],
    name: "DayAtCapacity",
  },
  {
    type: "error",
    inputs: [
      { name: "day", internalType: "uint32", type: "uint32" },
      { name: "today", internalType: "uint32", type: "uint32" },
    ],
    name: "DayInPast",
  },
  {
    type: "error",
    inputs: [
      { name: "day", internalType: "uint32", type: "uint32" },
      { name: "windowStart", internalType: "uint32", type: "uint32" },
      { name: "windowEnd", internalType: "uint32", type: "uint32" },
    ],
    name: "DayOutsideWindow",
  },
  { type: "error", inputs: [], name: "EmptyBatch" },
  {
    type: "error",
    inputs: [
      { name: "harvestDay", internalType: "uint32", type: "uint32" },
      { name: "today", internalType: "uint32", type: "uint32" },
    ],
    name: "HarvestDayNotReached",
  },
  {
    type: "error",
    inputs: [{ name: "treeId", internalType: "uint256", type: "uint256" }],
    name: "HarvestNotPlanned",
  },
  {
    type: "error",
    inputs: [{ name: "index", internalType: "uint256", type: "uint256" }],
    name: "IdsNotAscending",
  },
  {
    type: "error",
    inputs: [
      { name: "capacity", internalType: "uint256", type: "uint256" },
      { name: "treeCount", internalType: "uint32", type: "uint32" },
    ],
    name: "InsufficientCapacity",
  },
  { type: "error", inputs: [], name: "InvalidGrade" },
  { type: "error", inputs: [], name: "InvalidSeasonConfig" },
  {
    type: "error",
    inputs: [
      { name: "ids", internalType: "uint256", type: "uint256" },
      { name: "values", internalType: "uint256", type: "uint256" },
    ],
    name: "LengthMismatch",
  },
  {
    type: "error",
    inputs: [{ name: "cropId", internalType: "uint16", type: "uint16" }],
    name: "NoTreesForCrop",
  },
  {
    type: "error",
    inputs: [
      { name: "caller", internalType: "address", type: "address" },
      { name: "beneficiary", internalType: "address", type: "address" },
    ],
    name: "NotBeneficiary",
  },
  {
    type: "error",
    inputs: [
      { name: "caller", internalType: "address", type: "address" },
      { name: "producer", internalType: "address", type: "address" },
    ],
    name: "NotSeasonProducer",
  },
  {
    type: "error",
    inputs: [
      { name: "lotId", internalType: "uint256", type: "uint256" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "NothingToClaim",
  },
  {
    type: "error",
    inputs: [
      { name: "deadline", internalType: "uint32", type: "uint32" },
      { name: "today", internalType: "uint32", type: "uint32" },
    ],
    name: "PlanDeadlineNotPassed",
  },
  {
    type: "error",
    inputs: [
      { name: "deadline", internalType: "uint32", type: "uint32" },
      { name: "today", internalType: "uint32", type: "uint32" },
    ],
    name: "PlanDeadlinePassed",
  },
  { type: "error", inputs: [], name: "ReentrancyGuardReentrantCall" },
  {
    type: "error",
    inputs: [
      { name: "reportId", internalType: "uint256", type: "uint256" },
      {
        name: "status",
        internalType: "enum CitrusSeasonManager.ReportStatus",
        type: "uint8",
      },
    ],
    name: "ReportAlreadyOpen",
  },
  {
    type: "error",
    inputs: [
      { name: "reportId", internalType: "uint256", type: "uint256" },
      {
        name: "status",
        internalType: "enum CitrusSeasonManager.ReportStatus",
        type: "uint8",
      },
    ],
    name: "ReportNotPending",
  },
  {
    type: "error",
    inputs: [
      { name: "approved", internalType: "uint32", type: "uint32" },
      { name: "treeCount", internalType: "uint32", type: "uint32" },
    ],
    name: "ReportsOutstanding",
  },
  {
    type: "error",
    inputs: [
      { name: "bits", internalType: "uint8", type: "uint8" },
      { name: "value", internalType: "uint256", type: "uint256" },
    ],
    name: "SafeCastOverflowedUintDowncast",
  },
  {
    type: "error",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "marketingYear", internalType: "uint16", type: "uint16" },
    ],
    name: "SeasonAlreadyExists",
  },
  { type: "error", inputs: [], name: "SeasonKeyChanged" },
  {
    type: "error",
    inputs: [{ name: "account", internalType: "address", type: "address" }],
    name: "SelfApproval",
  },
  {
    type: "error",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "seasonId", internalType: "uint256", type: "uint256" },
    ],
    name: "SnapshotInProgress",
  },
  {
    type: "error",
    inputs: [
      { name: "snapshotted", internalType: "uint32", type: "uint32" },
      { name: "treeCount", internalType: "uint32", type: "uint32" },
    ],
    name: "SnapshotIncomplete",
  },
  {
    type: "error",
    inputs: [
      { name: "treeId", internalType: "uint256", type: "uint256" },
      { name: "cropId", internalType: "uint16", type: "uint16" },
    ],
    name: "TreeNotInCrop",
  },
  {
    type: "error",
    inputs: [{ name: "treeId", internalType: "uint256", type: "uint256" }],
    name: "TreeNotInSeason",
  },
  {
    type: "error",
    inputs: [{ name: "reportId", internalType: "uint256", type: "uint256" }],
    name: "UnknownReport",
  },
  {
    type: "error",
    inputs: [{ name: "seasonId", internalType: "uint256", type: "uint256" }],
    name: "UnknownSeason",
  },
  {
    type: "error",
    inputs: [
      { name: "planned", internalType: "uint32", type: "uint32" },
      { name: "treeCount", internalType: "uint32", type: "uint32" },
    ],
    name: "UnplannedTrees",
  },
  {
    type: "error",
    inputs: [
      {
        name: "expected",
        internalType: "enum CitrusSeasonManager.SeasonState",
        type: "uint8",
      },
      {
        name: "actual",
        internalType: "enum CitrusSeasonManager.SeasonState",
        type: "uint8",
      },
    ],
    name: "WrongSeasonState",
  },
  { type: "error", inputs: [], name: "ZeroAddress" },
  { type: "error", inputs: [], name: "ZeroRecipient" },
] as const;

//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
// CitrusTreeNFT
//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

export const citrusTreeNftAbi = [
  {
    type: "constructor",
    inputs: [
      { name: "admin", internalType: "address", type: "address" },
      { name: "baseURI_", internalType: "string", type: "string" },
    ],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "DEFAULT_ADMIN_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "MINTER_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "SEASON_MANAGER_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "to", internalType: "address", type: "address" },
      { name: "tokenId", internalType: "uint256", type: "uint256" },
    ],
    name: "approve",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "owner", internalType: "address", type: "address" }],
    name: "balanceOf",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "cropId", internalType: "uint16", type: "uint16" }],
    name: "cropFrozen",
    outputs: [{ name: "frozen", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "treeId", internalType: "uint256", type: "uint256" }],
    name: "cropOf",
    outputs: [{ name: "cropId", internalType: "uint16", type: "uint16" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "tokenId", internalType: "uint256", type: "uint256" }],
    name: "getApproved",
    outputs: [{ name: "", internalType: "address", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "role", internalType: "bytes32", type: "bytes32" }],
    name: "getRoleAdmin",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "grantRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "hasRole",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "owner", internalType: "address", type: "address" },
      { name: "operator", internalType: "address", type: "address" },
    ],
    name: "isApprovedForAll",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "to", internalType: "address", type: "address" },
      { name: "treeId", internalType: "uint256", type: "uint256" },
      { name: "cropId", internalType: "uint16", type: "uint16" },
    ],
    name: "mint",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "name",
    outputs: [{ name: "", internalType: "string", type: "string" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "treeId", internalType: "uint256", type: "uint256" }],
    name: "ownerOf",
    outputs: [{ name: "", internalType: "address", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "callerConfirmation", internalType: "address", type: "address" },
    ],
    name: "renounceRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "revokeRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "from", internalType: "address", type: "address" },
      { name: "to", internalType: "address", type: "address" },
      { name: "tokenId", internalType: "uint256", type: "uint256" },
    ],
    name: "safeTransferFrom",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "from", internalType: "address", type: "address" },
      { name: "to", internalType: "address", type: "address" },
      { name: "tokenId", internalType: "uint256", type: "uint256" },
      { name: "data", internalType: "bytes", type: "bytes" },
    ],
    name: "safeTransferFrom",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "operator", internalType: "address", type: "address" },
      { name: "approved", internalType: "bool", type: "bool" },
    ],
    name: "setApprovalForAll",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "baseURI_", internalType: "string", type: "string" }],
    name: "setBaseURI",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "frozen", internalType: "bool", type: "bool" },
    ],
    name: "setCropFrozen",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "cropId", internalType: "uint16", type: "uint16" }],
    name: "snapshotCount",
    outputs: [{ name: "count", internalType: "uint32", type: "uint32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "interfaceId", internalType: "bytes4", type: "bytes4" }],
    name: "supportsInterface",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "symbol",
    outputs: [{ name: "", internalType: "string", type: "string" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "treeId", internalType: "uint256", type: "uint256" }],
    name: "tokenURI",
    outputs: [{ name: "", internalType: "string", type: "string" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "treeId", internalType: "uint256", type: "uint256" }],
    name: "transferCount",
    outputs: [{ name: "count", internalType: "uint64", type: "uint64" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "from", internalType: "address", type: "address" },
      { name: "to", internalType: "address", type: "address" },
      { name: "tokenId", internalType: "uint256", type: "uint256" },
    ],
    name: "transferFrom",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "cropId", internalType: "uint16", type: "uint16" }],
    name: "treeCountByCrop",
    outputs: [{ name: "count", internalType: "uint32", type: "uint32" }],
    stateMutability: "view",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "owner",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "approved",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "tokenId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
    ],
    name: "Approval",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "owner",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "operator",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      { name: "approved", internalType: "bool", type: "bool", indexed: false },
    ],
    name: "ApprovalForAll",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "baseURI",
        internalType: "string",
        type: "string",
        indexed: false,
      },
    ],
    name: "BaseURISet",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16", indexed: true },
      { name: "frozen", internalType: "bool", type: "bool", indexed: false },
    ],
    name: "CropFrozenSet",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "previousAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
      {
        name: "newAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
    ],
    name: "RoleAdminChanged",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleGranted",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleRevoked",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "from", internalType: "address", type: "address", indexed: true },
      { name: "to", internalType: "address", type: "address", indexed: true },
      {
        name: "tokenId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
    ],
    name: "Transfer",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "to", internalType: "address", type: "address", indexed: true },
      {
        name: "treeId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      { name: "cropId", internalType: "uint16", type: "uint16", indexed: true },
    ],
    name: "TreeMinted",
  },
  { type: "error", inputs: [], name: "AccessControlBadConfirmation" },
  {
    type: "error",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "neededRole", internalType: "bytes32", type: "bytes32" },
    ],
    name: "AccessControlUnauthorizedAccount",
  },
  {
    type: "error",
    inputs: [
      { name: "treeId", internalType: "uint256", type: "uint256" },
      { name: "cropId", internalType: "uint16", type: "uint16" },
    ],
    name: "CropTransfersFrozen",
  },
  {
    type: "error",
    inputs: [
      { name: "sender", internalType: "address", type: "address" },
      { name: "tokenId", internalType: "uint256", type: "uint256" },
      { name: "owner", internalType: "address", type: "address" },
    ],
    name: "ERC721IncorrectOwner",
  },
  {
    type: "error",
    inputs: [
      { name: "operator", internalType: "address", type: "address" },
      { name: "tokenId", internalType: "uint256", type: "uint256" },
    ],
    name: "ERC721InsufficientApproval",
  },
  {
    type: "error",
    inputs: [{ name: "approver", internalType: "address", type: "address" }],
    name: "ERC721InvalidApprover",
  },
  {
    type: "error",
    inputs: [{ name: "operator", internalType: "address", type: "address" }],
    name: "ERC721InvalidOperator",
  },
  {
    type: "error",
    inputs: [{ name: "owner", internalType: "address", type: "address" }],
    name: "ERC721InvalidOwner",
  },
  {
    type: "error",
    inputs: [{ name: "receiver", internalType: "address", type: "address" }],
    name: "ERC721InvalidReceiver",
  },
  {
    type: "error",
    inputs: [{ name: "sender", internalType: "address", type: "address" }],
    name: "ERC721InvalidSender",
  },
  {
    type: "error",
    inputs: [{ name: "tokenId", internalType: "uint256", type: "uint256" }],
    name: "ERC721NonexistentToken",
  },
  { type: "error", inputs: [], name: "InvalidCrop" },
  { type: "error", inputs: [], name: "ZeroAddress" },
] as const;

//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
// HalBuyer
//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

export const halBuyerAbi = [
  {
    type: "constructor",
    inputs: [
      { name: "admin", internalType: "address", type: "address" },
      { name: "sim_", internalType: "contract IERC20", type: "address" },
      {
        name: "harvest_",
        internalType: "contract CitrusHarvestToken",
        type: "address",
      },
      { name: "clock_", internalType: "contract ISimClock", type: "address" },
    ],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "BPS_DENOMINATOR",
    outputs: [{ name: "", internalType: "uint16", type: "uint16" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "DEFAULT_ADMIN_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "PRICE_SETTER_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "day", internalType: "uint32", type: "uint32" },
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "grade", internalType: "uint8", type: "uint8" },
    ],
    name: "boughtOn",
    outputs: [{ name: "grams", internalType: "uint64", type: "uint64" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "budget",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "clock",
    outputs: [{ name: "", internalType: "contract ISimClock", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "grade", internalType: "uint8", type: "uint8" },
      { name: "refPricePerGram", internalType: "uint256", type: "uint256" },
      { name: "dailyLimitGrams", internalType: "uint64", type: "uint64" },
      { name: "slopeBps", internalType: "uint16", type: "uint16" },
    ],
    name: "configureProduct",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "role", internalType: "bytes32", type: "bytes32" }],
    name: "getRoleAdmin",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "grantRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "harvest",
    outputs: [
      {
        name: "",
        internalType: "contract CitrusHarvestToken",
        type: "address",
      },
    ],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "hasRole",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "priceFeed",
    outputs: [{ name: "", internalType: "contract CitrusPriceFeed", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "grade", internalType: "uint8", type: "uint8" },
    ],
    name: "product",
    outputs: [
      {
        name: "",
        internalType: "struct HalBuyer.Product",
        type: "tuple",
        components: [
          { name: "refPricePerGram", internalType: "uint256", type: "uint256" },
          { name: "dailyLimitGrams", internalType: "uint64", type: "uint64" },
          { name: "slopeBps", internalType: "uint16", type: "uint16" },
        ],
      },
    ],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "lotId", internalType: "uint256", type: "uint256" },
      { name: "grams", internalType: "uint256", type: "uint256" },
    ],
    name: "quote",
    outputs: [{ name: "totalPrice", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "grade", internalType: "uint8", type: "uint8" },
    ],
    name: "remainingToday",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "callerConfirmation", internalType: "address", type: "address" },
    ],
    name: "renounceRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "revokeRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "lotId", internalType: "uint256", type: "uint256" },
      { name: "grams", internalType: "uint256", type: "uint256" },
      { name: "minPricePerGram", internalType: "uint256", type: "uint256" },
    ],
    name: "sellToHal",
    outputs: [{ name: "totalPrice", internalType: "uint256", type: "uint256" }],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      {
        name: "feed",
        internalType: "contract CitrusPriceFeed",
        type: "address",
      },
    ],
    name: "setPriceFeed",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "sim",
    outputs: [{ name: "", internalType: "contract IERC20", type: "address" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "interfaceId", internalType: "bytes4", type: "bytes4" }],
    name: "supportsInterface",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "grade", internalType: "uint8", type: "uint8" },
    ],
    name: "syncFromFeed",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "seller",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "lotId",
        internalType: "uint256",
        type: "uint256",
        indexed: true,
      },
      {
        name: "cropId",
        internalType: "uint16",
        type: "uint16",
        indexed: false,
      },
      { name: "grade", internalType: "uint8", type: "uint8", indexed: false },
      { name: "day", internalType: "uint32", type: "uint32", indexed: false },
      {
        name: "grams",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
      {
        name: "totalPrice",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
    ],
    name: "HalPurchase",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "feed",
        internalType: "address",
        type: "address",
        indexed: false,
      },
    ],
    name: "PriceFeedSet",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16", indexed: true },
      { name: "grade", internalType: "uint8", type: "uint8", indexed: true },
      {
        name: "refPricePerGram",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
      {
        name: "dailyLimitGrams",
        internalType: "uint64",
        type: "uint64",
        indexed: false,
      },
      {
        name: "slopeBps",
        internalType: "uint16",
        type: "uint16",
        indexed: false,
      },
    ],
    name: "ProductConfigured",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16", indexed: true },
      { name: "grade", internalType: "uint8", type: "uint8", indexed: true },
      { name: "day", internalType: "uint32", type: "uint32", indexed: false },
      {
        name: "refPricePerGram",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
      {
        name: "sourceHash",
        internalType: "bytes32",
        type: "bytes32",
        indexed: false,
      },
    ],
    name: "ReferenceSynced",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "previousAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
      {
        name: "newAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
    ],
    name: "RoleAdminChanged",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleGranted",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleRevoked",
  },
  { type: "error", inputs: [], name: "AccessControlBadConfirmation" },
  {
    type: "error",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "neededRole", internalType: "bytes32", type: "bytes32" },
    ],
    name: "AccessControlUnauthorizedAccount",
  },
  {
    type: "error",
    inputs: [
      { name: "totalPrice", internalType: "uint256", type: "uint256" },
      { name: "budget", internalType: "uint256", type: "uint256" },
    ],
    name: "BudgetExceeded",
  },
  {
    type: "error",
    inputs: [
      { name: "requested", internalType: "uint256", type: "uint256" },
      { name: "remaining", internalType: "uint256", type: "uint256" },
    ],
    name: "DailyLimitExceeded",
  },
  {
    type: "error",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "grade", internalType: "uint8", type: "uint8" },
    ],
    name: "FeedNotFresh",
  },
  { type: "error", inputs: [], name: "InvalidProduct" },
  {
    type: "error",
    inputs: [
      { name: "dailyLimitGrams", internalType: "uint256", type: "uint256" },
      { name: "boughtToday", internalType: "uint256", type: "uint256" },
    ],
    name: "LimitBelowBoughtToday",
  },
  {
    type: "error",
    inputs: [{ name: "lotId", internalType: "uint256", type: "uint256" }],
    name: "LotNotActive",
  },
  {
    type: "error",
    inputs: [
      { name: "totalPrice", internalType: "uint256", type: "uint256" },
      { name: "minTotal", internalType: "uint256", type: "uint256" },
    ],
    name: "PriceBelowMin",
  },
  { type: "error", inputs: [], name: "PriceFeedNotSet" },
  {
    type: "error",
    inputs: [
      { name: "cropId", internalType: "uint16", type: "uint16" },
      { name: "grade", internalType: "uint8", type: "uint8" },
    ],
    name: "ProductNotConfigured",
  },
  { type: "error", inputs: [], name: "ReentrancyGuardReentrantCall" },
  {
    type: "error",
    inputs: [
      { name: "bits", internalType: "uint8", type: "uint8" },
      { name: "value", internalType: "uint256", type: "uint256" },
    ],
    name: "SafeCastOverflowedUintDowncast",
  },
  {
    type: "error",
    inputs: [{ name: "token", internalType: "address", type: "address" }],
    name: "SafeERC20FailedOperation",
  },
  { type: "error", inputs: [], name: "ZeroAddress" },
  { type: "error", inputs: [], name: "ZeroAmount" },
] as const;

//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
// MockSIM
//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

export const mockSimAbi = [
  {
    type: "constructor",
    inputs: [{ name: "admin", internalType: "address", type: "address" }],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "DEFAULT_ADMIN_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "MINTER_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "owner", internalType: "address", type: "address" },
      { name: "spender", internalType: "address", type: "address" },
    ],
    name: "allowance",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "spender", internalType: "address", type: "address" },
      { name: "value", internalType: "uint256", type: "uint256" },
    ],
    name: "approve",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "account", internalType: "address", type: "address" }],
    name: "balanceOf",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "decimals",
    outputs: [{ name: "", internalType: "uint8", type: "uint8" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "role", internalType: "bytes32", type: "bytes32" }],
    name: "getRoleAdmin",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "grantRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "hasRole",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "to", internalType: "address", type: "address" },
      { name: "amount", internalType: "uint256", type: "uint256" },
      { name: "reason", internalType: "string", type: "string" },
    ],
    name: "mint",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "name",
    outputs: [{ name: "", internalType: "string", type: "string" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "callerConfirmation", internalType: "address", type: "address" },
    ],
    name: "renounceRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "revokeRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "interfaceId", internalType: "bytes4", type: "bytes4" }],
    name: "supportsInterface",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "symbol",
    outputs: [{ name: "", internalType: "string", type: "string" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "totalSupply",
    outputs: [{ name: "", internalType: "uint256", type: "uint256" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "to", internalType: "address", type: "address" },
      { name: "value", internalType: "uint256", type: "uint256" },
    ],
    name: "transfer",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "from", internalType: "address", type: "address" },
      { name: "to", internalType: "address", type: "address" },
      { name: "value", internalType: "uint256", type: "uint256" },
    ],
    name: "transferFrom",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "nonpayable",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "owner",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "spender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "value",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
    ],
    name: "Approval",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "previousAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
      {
        name: "newAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
    ],
    name: "RoleAdminChanged",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleGranted",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleRevoked",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "to", internalType: "address", type: "address", indexed: true },
      {
        name: "amount",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
      {
        name: "reason",
        internalType: "string",
        type: "string",
        indexed: false,
      },
    ],
    name: "SimMinted",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "from", internalType: "address", type: "address", indexed: true },
      { name: "to", internalType: "address", type: "address", indexed: true },
      {
        name: "value",
        internalType: "uint256",
        type: "uint256",
        indexed: false,
      },
    ],
    name: "Transfer",
  },
  { type: "error", inputs: [], name: "AccessControlBadConfirmation" },
  {
    type: "error",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "neededRole", internalType: "bytes32", type: "bytes32" },
    ],
    name: "AccessControlUnauthorizedAccount",
  },
  {
    type: "error",
    inputs: [
      { name: "spender", internalType: "address", type: "address" },
      { name: "allowance", internalType: "uint256", type: "uint256" },
      { name: "needed", internalType: "uint256", type: "uint256" },
    ],
    name: "ERC20InsufficientAllowance",
  },
  {
    type: "error",
    inputs: [
      { name: "sender", internalType: "address", type: "address" },
      { name: "balance", internalType: "uint256", type: "uint256" },
      { name: "needed", internalType: "uint256", type: "uint256" },
    ],
    name: "ERC20InsufficientBalance",
  },
  {
    type: "error",
    inputs: [{ name: "approver", internalType: "address", type: "address" }],
    name: "ERC20InvalidApprover",
  },
  {
    type: "error",
    inputs: [{ name: "receiver", internalType: "address", type: "address" }],
    name: "ERC20InvalidReceiver",
  },
  {
    type: "error",
    inputs: [{ name: "sender", internalType: "address", type: "address" }],
    name: "ERC20InvalidSender",
  },
  {
    type: "error",
    inputs: [{ name: "spender", internalType: "address", type: "address" }],
    name: "ERC20InvalidSpender",
  },
  { type: "error", inputs: [], name: "ZeroAddress" },
] as const;

//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
// SimClock
//////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

export const simClockAbi = [
  {
    type: "constructor",
    inputs: [{ name: "admin", internalType: "address", type: "address" }],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [],
    name: "CLOCK_KEEPER_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "DEFAULT_ADMIN_ROLE",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [{ name: "day", internalType: "uint32", type: "uint32" }],
    name: "advanceTo",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "role", internalType: "bytes32", type: "bytes32" }],
    name: "getRoleAdmin",
    outputs: [{ name: "", internalType: "bytes32", type: "bytes32" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "grantRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "hasRole",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "callerConfirmation", internalType: "address", type: "address" },
    ],
    name: "renounceRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32" },
      { name: "account", internalType: "address", type: "address" },
    ],
    name: "revokeRole",
    outputs: [],
    stateMutability: "nonpayable",
  },
  {
    type: "function",
    inputs: [{ name: "interfaceId", internalType: "bytes4", type: "bytes4" }],
    name: "supportsInterface",
    outputs: [{ name: "", internalType: "bool", type: "bool" }],
    stateMutability: "view",
  },
  {
    type: "function",
    inputs: [],
    name: "today",
    outputs: [{ name: "", internalType: "uint32", type: "uint32" }],
    stateMutability: "view",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      {
        name: "previousDay",
        internalType: "uint32",
        type: "uint32",
        indexed: false,
      },
      {
        name: "newDay",
        internalType: "uint32",
        type: "uint32",
        indexed: false,
      },
    ],
    name: "DayAdvanced",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "previousAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
      {
        name: "newAdminRole",
        internalType: "bytes32",
        type: "bytes32",
        indexed: true,
      },
    ],
    name: "RoleAdminChanged",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleGranted",
  },
  {
    type: "event",
    anonymous: false,
    inputs: [
      { name: "role", internalType: "bytes32", type: "bytes32", indexed: true },
      {
        name: "account",
        internalType: "address",
        type: "address",
        indexed: true,
      },
      {
        name: "sender",
        internalType: "address",
        type: "address",
        indexed: true,
      },
    ],
    name: "RoleRevoked",
  },
  { type: "error", inputs: [], name: "AccessControlBadConfirmation" },
  {
    type: "error",
    inputs: [
      { name: "account", internalType: "address", type: "address" },
      { name: "neededRole", internalType: "bytes32", type: "bytes32" },
    ],
    name: "AccessControlUnauthorizedAccount",
  },
  {
    type: "error",
    inputs: [
      { name: "today", internalType: "uint32", type: "uint32" },
      { name: "requested", internalType: "uint32", type: "uint32" },
    ],
    name: "DayNotInFuture",
  },
  { type: "error", inputs: [], name: "ZeroAddress" },
] as const;
