import type { ReactNode } from "react";
import { useConnection } from "wagmi";

import { type RoleName, useRoles } from "../lib/roles";
import { Card } from "./ui";

const ROLE_TEXT: Record<RoleName, string> = {
  DEFAULT_ADMIN_ROLE: "yönetici",
  PRODUCER_ROLE: "üretici",
  AUDITOR_ROLE: "denetçi",
};

/** Menu-level gate only: contracts and the API enforce the real permission. */
export function RoleGate({ role, children }: { role: RoleName; children: ReactNode }) {
  const { address } = useConnection();
  const roles = useRoles();
  if (!address || !roles.has(role)) {
    return (
      <Card title="Yetki gerekiyor">
        <p className="text-sm text-stone-600">
          Bu sayfa zincirde <b>{ROLE_TEXT[role]}</b> rolü olan bir hesap gerektirir. Sağ üstteki hesap
          seçiciden uygun hesabı seçin.
        </p>
      </Card>
    );
  }
  return <>{children}</>;
}
