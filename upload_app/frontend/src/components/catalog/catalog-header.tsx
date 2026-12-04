"use client";

import { Fragment } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, ChevronRight, Search } from "lucide-react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export interface Crumb {
  label: string;
  href?: string; // no href = current page
  mono?: boolean;
}

/** Back button (one level up) + clickable breadcrumb "Data catalog > Gold > FCT_SALES". */
export function CatalogNav({ crumbs, backHref }: { crumbs: Crumb[]; backHref?: string }) {
  const router = useRouter();

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
      {backHref && (
        <Button
          variant="outline"
          size="sm"
          className="bg-white"
          onClick={() => router.push(backHref)}
        >
          <ArrowLeft />
          Back
        </Button>
      )}
      <nav aria-label="Breadcrumb" className="min-w-0">
        <ol className="flex flex-wrap items-center gap-1 text-sm text-slate-500">
          {crumbs.map((crumb, i) => (
            <Fragment key={`${crumb.label}-${i}`}>
              {i > 0 && (
                <li aria-hidden className="text-slate-300">
                  <ChevronRight className="size-3.5" />
                </li>
              )}
              <li className="min-w-0">
                {crumb.href ? (
                  <Link
                    href={crumb.href}
                    className={cn(
                      "rounded px-1 py-0.5 outline-none transition-colors hover:text-slate-900 hover:underline focus-visible:ring-3 focus-visible:ring-slate-900/15",
                      crumb.mono && "font-mono text-xs",
                    )}
                  >
                    {crumb.label}
                  </Link>
                ) : (
                  <span
                    aria-current="page"
                    className={cn("px-1 font-medium text-slate-900", crumb.mono && "font-mono text-xs")}
                  >
                    {crumb.label}
                  </span>
                )}
              </li>
            </Fragment>
          ))}
        </ol>
      </nav>
    </div>
  );
}

/** Search box used on the table list and the column list. */
export function CatalogSearch({
  value,
  onChange,
  placeholder,
  label,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  label: string;
}) {
  return (
    <div className="relative w-full sm:max-w-xs">
      <Search
        aria-hidden
        className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate-400"
      />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={label}
        className="h-9 w-full rounded-lg border border-slate-200 bg-white pr-3 pl-9 text-sm text-slate-900 shadow-xs outline-none placeholder:text-slate-400 focus-visible:border-slate-400 focus-visible:ring-3 focus-visible:ring-slate-900/10"
      />
    </div>
  );
}

