export const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] as const;
const pad = (n: number): string => String(n).padStart(2, '0');

/** Display-only short local time: `HH:mm:ss` for today, `dd MMM HH:mm` for any other day. Unparseable input is returned unchanged. */
export function formatTime(iso: string, now: Date = new Date()): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) {
    return iso;
  }
  const hm = `${pad(at.getHours())}:${pad(at.getMinutes())}`;
  if (at.toDateString() === now.toDateString()) {
    return `${hm}:${pad(at.getSeconds())}`;
  }
  return `${pad(at.getDate())} ${MONTHS[at.getMonth()]} ${hm}`;
}
