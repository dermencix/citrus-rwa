/** Turns wallet/contract errors into short Turkish messages. */
import {
  BaseError,
  ChainMismatchError,
  ContractFunctionRevertedError,
  HttpRequestError,
  UserRejectedRequestError,
  WaitForTransactionReceiptTimeoutError,
} from "viem";

import { ApiError } from "./api";
import type { ApiSessionStatus } from "./apiSession";

/** The wallet is on another chain than the app's (GET /config). Raised before any signature. */
export class WrongNetworkError extends Error {
  override name = "WrongNetworkError";
  constructor(
    readonly walletChainId: number | undefined,
    readonly expectedChainId: number,
  ) {
    super(wrongNetworkMessage(walletChainId, expectedChainId));
  }
}

/** The wallet mined another transaction with this one's nonce ("cancel" or "replace"). */
export class TxReplacedError extends Error {
  override name = "TxReplacedError";
  constructor(readonly reason: "cancelled" | "replaced") {
    super(
      reason === "cancelled"
        ? "İşlem cüzdanda iptal edildi: aynı sıra numarasıyla bir iptal işlemi onaylandı, asıl çağrı çalışmadı"
        : "İşlem cüzdanda başka bir işlemle değiştirildi: onaylanan işlem asıl çağrı değil, başarılı sayılmadı",
    );
  }
}

/** An API write whose SIWE session does not belong to the selected wallet. Raised before sending. */
export class ApiSessionError extends Error {
  override name = "ApiSessionError";
  constructor(readonly status: Exclude<ApiSessionStatus, { kind: "ok" }>) {
    super(apiSessionMessage(status));
  }
}

const short = (address: string) => `${address.slice(0, 6)}…${address.slice(-4)}`;

export function apiSessionMessage(status: Exclude<ApiSessionStatus, { kind: "ok" }>): string {
  switch (status.kind) {
    case "no-wallet":
      return "Önce bir hesap bağlayın";
    case "none":
      return "Bu kayıt API'ye yazılır: önce seçili hesapla giriş yapın (SIWE). İstek gönderilmedi";
    case "stale":
      return `Açık oturum başka bir hesaba ait (${short(status.session)}), seçili hesap ${short(status.wallet)}. İstek gönderilmedi: bu hesapla yeniden giriş yapın`;
  }
}

/** Part of a multi-step flow is done; the rest must be built again by the flow's page. */
export function txStepsRemainingMessage(done: number, remaining: number): string {
  return `${done} adım tamamlandı; kalan ${remaining} adım gönderilmedi. İşlemin sayfasında "Kalan ${remaining} adımı tamamla" ile bitirin (yeni imza yalnızca kalan adımlar için)`;
}

/** A step needs an earlier step's result (e.g. an id from its receipt) that cannot be found. */
export class StepDependencyError extends Error {
  override name = "StepDependencyError";
  constructor(readonly what: string) {
    super(`Önceki adımın sonucu (${what}) okunamadı; işlem tahminle sürdürülmedi. İşlemi baştan başlatın`);
  }
}

/** The mined transaction is this call and it reverted. */
export const TX_REVERTED_MESSAGE = "İşlem zincirde geri alındı (revert)";

/** Sent, but the receipt could not be read: the transaction may well have gone through. */
export function txUnconfirmedMessage(cause: string): string {
  return `İşlem gönderildi ama sonucu öğrenilemedi (${cause}). Başarısız sayılmadı: "Yeniden dene" aynı işlemi zincirde sorgular, yeniden imza istemez`;
}

/** Mined, but the API/indexer could not be reached to refresh what the page shows. */
export function txUnindexedMessage(cause: string): string {
  return `İşlem zincirde gerçekleşti ama API'ye ulaşılamadı (${cause}); ekrandaki veri henüz güncel değil. "Yeniden dene" ile tekrar bakın`;
}

export function wrongNetworkMessage(
  walletChainId: number | undefined,
  expectedChainId: number | undefined,
): string {
  const wallet = walletChainId !== undefined ? `zincir ${walletChainId}` : "başka bir zincir";
  const expected = expectedChainId !== undefined ? `zincir ${expectedChainId}` : "uygulamanın zinciri";
  return `Cüzdan yanlış ağda (${wallet}); bu işlem ${expected} üzerinde yapılmalı. İşlem imzalanmadı: önce ağı değiştirin`;
}

const MESSAGES: Record<string, string> = {
  // CitrusSeasonManager
  SeasonRightsChanged:
    "Siz bakarken bu ürünün sezon snapshot'ı başladı: o sezonun hakkı artık satıcıda kalıyor. Sayfayı yenileyip yeniden karar verin",
  ListingExpired: "İlanın son günü geçti",
  ListingInvalidated: "İlan artık geçersiz: satıcı bütün ilanlarını iptal etti ya da ağaç el değiştirdi",
  InvalidValidUntil: "İlanın son günü bugünden önce olamaz",
  InvalidSeasonConfig: "Sezon ayarları geçersiz",
  InsufficientCapacity:
    "Hasat penceresi bütün ağaçlara yetmiyor: pencere gün sayısı × günlük kapasite, ağaç sayısından az",
  SeasonKeyChanged: "Sezonun ürünü ve pazarlama yılı değiştirilemez",
  AgreementNotSupported: "Bu üretici sözleşmesi türü desteklenmiyor",
  FeeNotDue: "Bu ağaç için hizmet bedeli yok: hasat paylaşımı sezonu ya da üreticinin kendi ağacı",
  FeeAlreadyPaid: "Bu ağacın hizmet bedeli zaten ödendi",
  FeeDeadlinePassed: "Hizmet bedelinin son ödeme günü geçti",
  SeasonAlreadyExists: "Bu ürün ve yıl için sezon zaten açık",
  UnknownSeason: "Sezon bulunamadı",
  WrongSeasonState: "Sezon bu işlem için uygun durumda değil",
  SnapshotInProgress: "Bu ürün için başka bir snapshot sürüyor",
  NoTreesForCrop: "Bu ürüne ait ağaç yok",
  TreeNotInCrop: "Ağaç bu sezonun ürününe ait değil",
  AlreadySnapshotted: "Ağaç zaten kaydedildi",
  SnapshotIncomplete: "Bütün ağaçlar kaydedilmeden snapshot tamamlanamaz",
  NotBeneficiary: "Bu ağacın sezon hak sahibi değilsiniz",
  TreeNotInSeason: "Ağaç bu sezonda değil",
  PlanDeadlinePassed: "Hasat günü seçim süresi doldu",
  PlanDeadlineNotPassed: "Plan son tarihi henüz geçmedi",
  DayOutsideWindow: "Seçilen gün hasat penceresinin dışında",
  NotSeasonProducer:
    "Bu sezonun üreticisi değilsiniz: üretici işlemleri yalnızca sezonun kendi üreticisine açık",
  EmptyBatch: "Toplu işlemde en az bir öğe olmalı",
  BatchTooLarge: "Toplu işlem en fazla 50 öğe alabilir",
  LengthMismatch: "Toplu işlemde ağaç ve gün sayıları eşit olmalı",
  IdsNotAscending: "Toplu işlemde kimlikler artan sırada ve tekrarsız olmalı",
  DayInPast: "Hasat günü bugünden önceki bir güne taşınamaz",
  DayAtCapacity: "Bu günün kapasitesi dolu",
  HarvestNotPlanned: "Ağacın hasat günü belli değil",
  UnplannedTrees: "Hasat günü seçilmemiş ağaçlar var",
  HarvestDayNotReached: "Hasat günü henüz gelmedi",
  ReportAlreadyOpen: "Bu ağaç için açık veya onaylı bir rapor var",
  InvalidGrade: "Geçersiz kalite sınıfı",
  UnknownReport: "Rapor bulunamadı",
  ReportNotPending: "Rapor onay beklemiyor",
  SelfApproval: "Kendi gönderdiğiniz raporu onaylayamazsınız",
  ReportsOutstanding: "Onaylanmamış raporlar var",
  NothingToClaim: "Talep edilecek ürün yok",
  ZeroRecipient: "Alıcı adresi boş olamaz",
  // CitrusHarvestToken
  UnknownLot: "Parti bulunamadı",
  InvalidLotSpec: "Parti tanımı geçersiz",
  LotExpired: "Partinin süresi dolmuş",
  // CitrusTreeNFT
  InvalidCrop: "Geçersiz ürün",
  CropTransfersFrozen: "Snapshot sürerken bu ürünün ağaçları transfer edilemez",
  // CitrusMarketplace
  InvalidAmount: "Geçersiz miktar",
  InvalidPrice: "Geçersiz fiyat",
  InvalidFee: "Geçersiz komisyon",
  ZeroAddress: "Adres boş olamaz",
  NotAssetOwner: "Bu varlığa sahip değilsiniz",
  MarketplaceNotApproved: "Pazaryerine onay verilmemiş",
  UnknownListing: "İlan bulunamadı",
  ListingInactive: "İlan aktif değil",
  NotSeller: "Bu ilanın satıcısı değilsiniz",
  SelfPurchase: "Kendi ilanınızı satın alamazsınız",
  PriceAboveMax: "Fiyat siz bakarken değişti",
  ListingStale: "Satıcının elinde artık yeterli varlık veya onay yok",
  // SimClock
  DayNotInFuture: "Gün yalnızca ileri alınabilir",
  // HalBuyer
  InvalidProduct: "Hal ürün ayarı geçersiz",
  ProductNotConfigured: "Hal bu ürün ve kaliteyi almıyor",
  ZeroAmount: "Miktar sıfır olamaz",
  LotNotActive: "Parti aktif değil (süresi dolmuş)",
  DailyLimitExceeded: "Hal'in bugünkü alım kotası yetmiyor",
  LimitBelowBoughtToday: "Kota, Hal'in bugün zaten aldığı miktarın altına indirilemez",
  PriceBelowMin: "Hal fiyatı siz bakarken düştü",
  BudgetExceeded: "Hal'in bütçesi yetmiyor",
  PriceFeedNotSet: "Hal'e bağlı bir fiyat feed'i yok",
  FeedNotFresh: "Feed'de bu ürün için güncel (bayat olmayan) fiyat yok",
  // CitrusPriceFeed
  InvalidReport: "Fiyat raporu geçersiz",
  InvalidConfig: "Feed ayarı geçersiz",
  SignerNotFeeder: "Raporu imzalayan adres feeder değil",
  StaleReport: "Bu ürün için aynı veya daha yeni bir gün zaten raporlandı",
  FutureReport: "Rapor günü simülasyon gününden ileride",
  DeviationTooLarge: "Fiyat önceki rapora göre izin verilenden fazla değişiyor",
  ECDSAInvalidSignature: "İmza geçersiz",
  ECDSAInvalidSignatureLength: "İmza uzunluğu geçersiz",
  ECDSAInvalidSignatureS: "İmza geçersiz",
  // EIP712 domain strings (only at deploy time)
  InvalidShortString: "Geçersiz kısa metin",
  StringTooLong: "Metin çok uzun",
  // OpenZeppelin
  AccessControlUnauthorizedAccount: "Bu işlem için yetkiniz yok",
  AccessControlBadConfirmation: "Rol bırakma onayı geçersiz",
  ERC20InsufficientBalance: "SIM bakiyesi yetersiz",
  ERC20InsufficientAllowance: "SIM harcama onayı yetersiz",
  ERC721InsufficientApproval: "Ağaç için onay yok",
  ERC1155MissingApprovalForAll: "Ürün tokenları için onay yok",
  ERC1155InsufficientBalance: "Ürün bakiyesi yetersiz",
  ERC1155InvalidReceiver: "Alıcı adres ürün tokenı kabul etmiyor",
  ERC721InvalidReceiver: "Alıcı adres NFT kabul etmiyor",
  ERC721NonexistentToken: "Böyle bir ağaç yok",
  ERC721IncorrectOwner: "Ağacın sahibi bu adres değil",
  ERC721InvalidSender: "Bu ağaç zaten mint edilmiş",
  ERC721InvalidOwner: "Geçersiz ağaç sahibi",
  ERC721InvalidApprover: "Geçersiz onaylayan adres",
  ERC721InvalidOperator: "Geçersiz operatör adresi",
  ERC1155InvalidSender: "Geçersiz gönderen adres",
  ERC1155InvalidApprover: "Geçersiz onaylayan adres",
  ERC1155InvalidOperator: "Geçersiz operatör adresi",
  ERC1155InvalidArrayLength: "Parti ve miktar listeleri uyuşmuyor",
  ERC20InvalidSender: "Geçersiz gönderen adres",
  ERC20InvalidReceiver: "Geçersiz alıcı adres",
  ERC20InvalidApprover: "Geçersiz onaylayan adres",
  ERC20InvalidSpender: "Geçersiz harcayıcı adres",
  SafeERC20FailedOperation: "SIM transferi başarısız",
  ReentrancyGuardReentrantCall: "Yeniden giriş (reentrancy) engellendi",
  // CitrusSpotSettlement (M7.2): a fill that failed on chain shows these as its reason
  InvalidSide: "Emir yönü geçersiz",
  InvalidPriceTick: "Fiyat 0,01 SIM/kg adımının katı olmalı",
  OrderTooSmall: "Bir emir en az 1 kg olmalı",
  InvalidSignature: "Emrin imzası trader'a ait değil",
  OrderWasCancelled: "Emir zincirde iptal edilmiş",
  StaleEpoch: "Emir, trader'ın toplu iptalinden önce imzalanmış",
  OrderExpired: "Emrin son günü geçti",
  Overfill: "Emrin kalan miktarı yetmiyor",
  PostOnlyTaker: "Yalnızca maker emri karşı taraf olamaz",
  InsufficientLotBalance: "Satıcının parti bakiyesi yetmiyor",
  LotNotApproved: "Satıcı borsaya ürün onayı vermemiş",
  InsufficientSim: "Alıcının SIM bakiyesi yetmiyor",
  SimNotApproved: "Alıcının borsaya SIM onayı yetmiyor",
  SameSide: "İki emir aynı yönde",
  LotMismatch: "İki emir farklı partilerde",
  SelfTrade: "Aynı trader'ın emirleri eşleşemez",
  PriceNotCrossed: "Alış ve satış fiyatları kesişmiyor",
  InvalidFillAmount: "Dolum miktarı sıfır olamaz",
  OnlySelf: "Bu fonksiyonu yalnızca kontrat çağırabilir",
  NotTrader: "Bu emri yalnızca sahibi iptal edebilir",
};

/** Reasons the exchange API gives (`{detail: {code}}`), in Turkish. */
export const EXCHANGE_MESSAGES: Record<string, string> = {
  invalid_side: "Emir yönü geçersiz",
  invalid_price_tick: "Fiyat 0,01 SIM/kg adımının katı olmalı",
  order_too_small: "Bir emir en az 1 kg olmalı",
  value_overflow: "Fiyat × miktar çok büyük",
  invalid_signature: "İmza emrin sahibine ait değil",
  duplicate_order: "Bu emir zaten gönderildi",
  cancelled_on_chain: "Bu emir zincirde iptal edilmiş",
  stale_epoch: "Emir eski bir epoch'la imzalanmış (toplu iptalden sonra yeni emir verin)",
  order_expired: "Emrin son günü geçmiş",
  unknown_lot: "Bu parti borsada yok",
  lot_closed: "Partinin defteri kapalı (süresi doldu)",
  lot_not_active: "Parti aktif değil ya da arzı kalmadı",
  post_only_would_cross: "Yalnızca maker emri hemen eşleşirdi; fiyatı değiştirin",
  insufficient_lot_balance: "Parti bakiyeniz açık satışlarınızı ve bu emri karşılamıyor",
  lot_not_approved: "Önce borsaya ürün onayı verin",
  insufficient_sim: "SIM bakiyeniz açık alışlarınızı, komisyonu ve bu emri karşılamıyor",
  sim_not_approved: "Borsaya verdiğiniz SIM onayı yetmiyor",
  unknown_order: "Emir bulunamadı",
  order_not_open: "Emir açık değil",
  engine_unavailable: "Borsa motoruna ulaşılamıyor (motor ve `citrus settle` çalışıyor mu?)",
  out_of_range: "Değer izin verilen aralığın dışında",
};

export type DecodedError = { message: string; errorName?: string };

export function explainError(error: unknown): DecodedError {
  if (
    error instanceof WrongNetworkError ||
    error instanceof StepDependencyError ||
    error instanceof TxReplacedError ||
    error instanceof ApiSessionError
  )
    return { message: error.message };
  if (error instanceof ApiError && error.code)
    return { errorName: error.code, message: EXCHANGE_MESSAGES[error.code] ?? error.message };
  if (error instanceof BaseError) {
    // viem's last-moment check inside writeContract (chainId given, wallet elsewhere).
    const mismatch = error.walk((e) => e instanceof ChainMismatchError);
    if (mismatch instanceof ChainMismatchError) {
      const ids = /wallet \(id: (\d+)\).*target chain for the transaction \(id: (\d+)/.exec(
        mismatch.shortMessage,
      );
      return {
        message: wrongNetworkMessage(ids ? Number(ids[1]) : undefined, ids ? Number(ids[2]) : undefined),
      };
    }
    if (error.walk((e) => e instanceof UserRejectedRequestError)) {
      return { message: "İmza reddedildi" };
    }
    const reverted = error.walk((e) => e instanceof ContractFunctionRevertedError);
    if (reverted instanceof ContractFunctionRevertedError) {
      const errorName = reverted.data?.errorName ?? reverted.reason;
      if (errorName) return { errorName, message: MESSAGES[errorName] ?? errorName };
    }
    if (error.walk((e) => e instanceof WaitForTransactionReceiptTimeoutError)) {
      return { message: "zincirden zamanında yanıt alınamadı" };
    }
    if (error.walk((e) => e instanceof HttpRequestError)) {
      return { message: "zincir düğümüne (RPC) ulaşılamadı" };
    }
    return { message: error.shortMessage };
  }
  return { message: error instanceof Error ? error.message : String(error) };
}

export function errorMessage(name: string): string | undefined {
  return MESSAGES[name];
}
