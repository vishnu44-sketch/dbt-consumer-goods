"use client";

import { roleDotClass } from "@/components/role-badge";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ROLE_INFO, ROLES } from "@/lib/roles";
import { cn } from "@/lib/utils";
import type { Role } from "@/lib/types";

interface RoleSelectProps {
  id: string;
  value: Role;
  onChange: (role: Role) => void;
  disabled?: boolean;
  "aria-describedby"?: string;
}

/** Role picker: each option shows what the role can do. */
export function RoleSelect({ id, value, onChange, disabled, ...rest }: RoleSelectProps) {
  return (
    <Select value={value} onValueChange={(v) => onChange(v as Role)} disabled={disabled}>
      <SelectTrigger id={id} className="w-full bg-white" aria-describedby={rest["aria-describedby"]}>
        {/* show only the label in the closed box, not the description */}
        <SelectValue>
          <span className="flex items-center gap-2">
            <span className={cn("size-2 rounded-full", roleDotClass(value))} aria-hidden />
            {ROLE_INFO[value].label}
          </span>
        </SelectValue>
      </SelectTrigger>
      <SelectContent position="popper" className="w-(--radix-select-trigger-width)">
        {ROLES.map((role) => (
          <SelectItem key={role} value={role} className="items-start py-2">
            <span className="flex flex-col items-start gap-0.5">
              <span className="flex items-center gap-2 font-medium">
                <span className={cn("size-2 rounded-full", roleDotClass(role))} aria-hidden />
                {ROLE_INFO[role].label}
              </span>
              <span className="pl-4 text-xs text-muted-foreground">
                {ROLE_INFO[role].description}
              </span>
            </span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
