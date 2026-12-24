/* Shared chat clock/formatter. Both live Testing and stored Conversation
   Review use this module so the same turn always has the same MM:SS.xx label. */

import { NO_TIME, istParts } from "@/services/istTime";

const clockOriginMs = Date.now();
const performanceOriginMs = typeof performance === "undefined" ? 0 : performance.now();
let lastTimestampMicros = 0n;

export function nowWithMicroseconds(): string {
  const elapsedMs = typeof performance === "undefined"
    ? Date.now() - clockOriginMs
    : performance.now() - performanceOriginMs;
  let epochMicros = BigInt(clockOriginMs) * 1_000n
    + BigInt(Math.max(0, Math.floor(elapsedMs * 1_000)));
  if (epochMicros <= lastTimestampMicros) epochMicros = lastTimestampMicros + 1n;
  lastTimestampMicros = epochMicros;

  const iso = new Date(Number(epochMicros / 1_000n)).toISOString();
  const fraction = (epochMicros % 1_000_000n).toString().padStart(6, "0");
  return `${iso.slice(0, 19)}.${fraction}Z`;
}

/** `MM:SS.ff` — the minute, second and hundredths of the India wall clock at
    which a turn happened. India is UTC+05:30, so the minute differs from the
    UTC minute by 30: it is read from India time, never from the device. */
export function formatChatTime(value: string): string {
  const parts = istParts(value);
  if (!parts) return NO_TIME;
  // The wire value carries microseconds; a Date keeps only milliseconds.
  const fraction = (value.match(/\.(\d+)/)?.[1]
    ?? String(parts.millisecond).padStart(3, "0"))
    .padEnd(2, "0")
    .slice(0, 2);
  const two = (n: number) => String(n).padStart(2, "0");
  return `${two(parts.minute)}:${two(parts.second)}.${fraction}`;
}
