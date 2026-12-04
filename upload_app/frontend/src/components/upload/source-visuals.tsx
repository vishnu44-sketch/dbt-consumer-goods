import { Factory, FileSpreadsheet, Package, ShoppingCart, Truck, Warehouse } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { Source } from "@/lib/types";

/** Icon for a source id; unknown sources get a generic spreadsheet icon. */
export function SourceIcon({ sourceId, className }: { sourceId: string; className?: string }) {
  const props = { className, "aria-hidden": true } as const;
  switch (sourceId) {
    case "products":
      return <Package {...props} />;
    case "distributors":
      return <Truck {...props} />;
    case "production_batches":
      return <Factory {...props} />;
    case "inventory":
      return <Warehouse {...props} />;
    case "sales_orders":
      return <ShoppingCart {...props} />;
    default:
      return <FileSpreadsheet {...props} />;
  }
}

export function FormatBadge({ format, className }: { format: Source["format"]; className?: string }) {
  return (
    <Badge
      variant="outline"
      className={cn(
        "font-mono text-[11px] tracking-wide",
        format === "xlsx"
          ? "border-emerald-200 bg-emerald-50 text-emerald-700"
          : "border-sky-200 bg-sky-50 text-sky-700",
        className,
      )}
    >
      {format.toUpperCase()}
    </Badge>
  );
}
