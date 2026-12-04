import { ArrowRight, CircleCheck, CircleX, Paperclip } from "lucide-react";

import { cn } from "@/lib/utils";

const EVENTS = [
  {
    Icon: CircleCheck,
    tone: "bg-emerald-50 text-emerald-700 ring-emerald-200",
    when: "Files OK",
    then: "pipeline continues",
    report: "Report attached, all green",
    who: "Sent to recipients with “On success” switched on.",
  },
  {
    Icon: CircleX,
    tone: "bg-red-50 text-red-700 ring-red-200",
    when: "Column missing",
    then: "pipeline stops",
    report: "Report attached, missing columns in red",
    who: "Sent to recipients with “On failure” switched on.",
  },
];

/** The two moments the pipeline sends a mail. */
export function MailEventsCard() {
  return (
    <section
      aria-labelledby="mail-events-title"
      className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs sm:p-5"
    >
      <h2 id="mail-events-title" className="text-base font-semibold text-slate-900">
        When are mails sent?
      </h2>
      <p className="mt-0.5 text-sm text-slate-500">
        Before loading, the pipeline checks the files in the input folder and mails the result.
      </p>
      <ul className="mt-4 grid gap-3 md:grid-cols-2">
        {EVENTS.map(({ Icon, tone, when, then, report, who }) => (
          <li
            key={when}
            className="flex items-start gap-3 rounded-lg border border-slate-100 bg-slate-50/60 p-3"
          >
            <span
              className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg ring-1", tone)}
            >
              <Icon className="size-4" aria-hidden />
            </span>
            <div className="min-w-0 text-sm">
              <p className="flex flex-wrap items-center gap-x-1.5 font-medium text-slate-900">
                {when}
                <ArrowRight className="size-3.5 text-slate-400" aria-label="then" />
                {then}
              </p>
              <p className="mt-1 flex items-center gap-1.5 text-slate-600">
                <Paperclip className="size-3.5 shrink-0 text-slate-400" aria-hidden />
                {report}
              </p>
              <p className="mt-0.5 text-xs text-slate-500">{who}</p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
