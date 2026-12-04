import { CircleCheck, CircleX, TriangleAlert } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { CheckStatus } from "@/lib/types";

const STYLES: Record<CheckStatus, { label: string; className: string; Icon: typeof CircleCheck }> = {
  OK: {
    label: "OK",
    className: "border-emerald-200 bg-emerald-50 text-emerald-700",
    Icon: CircleCheck,
  },
  WARNING: {
    label: "Warning",
    className: "border-amber-200 bg-amber-50 text-amber-700",
    Icon: TriangleAlert,
  },
  REFUSED: {
    label: "Refused",
    className: "border-red-200 bg-red-50 text-red-700",
    Icon: CircleX,
  },
};

export function StatusBadge({ status, className }: { status: CheckStatus; className?: string }) {
  const { label, className: tone, Icon } = STYLES[status];
  return (
    <Badge variant="outline" className={cn("gap-1 font-medium", tone, className)}>
      <Icon className="size-3.5" aria-hidden />
      {label}
    </Badge>
  );
}
