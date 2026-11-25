/** Service fees of fixed-fee and hybrid seasons (M11, ADR-0013): the payment flow and the labels. */
import { useConnection, useReadContract } from "wagmi";

import { type FeeStatus, FEE_STATUS_TEXT, feeTotals } from "../lib/agreement";
import { useContracts } from "../lib/config";
import { allowanceAtLeast, feesPaid } from "../lib/txChecks";
import { formatKg, formatSim, shortAddress } from "../lib/units";
import { txStep } from "../lib/useTx";
import { TxButton } from "./TxButton";
import { Badge, type Tone } from "./ui";

const ZERO = "0x0000000000000000000000000000000000000000" as const;

/**
 * SIM approval (skipped when the allowance already covers it) + one `payServiceFees` per MAX_BATCH
 * trees, straight to the season's producer. Pass only trees whose fee is still due.
 */
export function PayServiceFees({
  seasonId,
  trees,
}: {
  seasonId: number;
  trees: readonly { tree_id: number; fee_wei: string; fee_due_wei: string; fee_paid: boolean }[];
}) {
  const { address } = useConnection();
  const contracts = useContracts();
  const { unpaid, due, batches } = feeTotals(trees);
  const { data: allowance } = useReadContract({
    ...contracts.sim,
    functionName: "allowance",
    args: [address ?? ZERO, contracts.seasons.address],
    query: { enabled: Boolean(address) },
  });

  return (
    <TxButton
      disabled={unpaid.length === 0}
      flowId={`fees:${seasonId}`}
      steps={() => [
        txStep(
          "SIM harcama onayı",
          { ...contracts.sim, functionName: "approve", args: [contracts.seasons.address, due] },
          {
            skip: (allowance ?? 0n) >= due,
            alreadyDone: allowanceAtLeast(contracts.sim, contracts.seasons.address, due),
          },
        ),
        ...batches.map((batch, i) => {
          const ids = batch.map(BigInt);
          return txStep(
            batches.length > 1 ? `Hizmet bedeli ${i + 1}/${batches.length}` : "Hizmet bedeli",
            { ...contracts.seasons, functionName: "payServiceFees", args: [BigInt(seasonId), ids] },
            { alreadyDone: feesPaid(contracts.seasons, BigInt(seasonId), ids) },
          );
        }),
      ]}
    >
      Hizmet bedelini öde · {unpaid.length} ağaç · {formatSim(due)}
    </TxButton>
  );
}

const TONE: Record<FeeStatus, Tone> = {
  none: "neutral",
  paid: "green",
  due: "blue",
  overdue: "amber",
  forfeited: "red",
};

/** "Ödendi", "Bekliyor", "Ödenmedi", "El kondu · 21 kg üreticiye", or a dash when there is no fee. */
export function FeeStatusLabel({
  status,
  payer,
  beneficiary,
  forfeitedGrams,
}: {
  status: FeeStatus;
  payer?: string | null;
  beneficiary?: string;
  forfeitedGrams?: number | null;
}) {
  if (status === "none") return <span className="text-stone-400">—</span>;
  let text = FEE_STATUS_TEXT[status];
  if (status === "paid" && payer && beneficiary && payer !== beneficiary) {
    text += ` · ${shortAddress(payer)} ödedi`;
  }
  if (status === "forfeited") text += ` · ${formatKg(forfeitedGrams ?? 0)} üreticiye`;
  return <Badge tone={TONE[status]}>{text}</Badge>;
}
