export const TIME_ZONE = "Europe/Kyiv";

const kyivClock = new Intl.DateTimeFormat("en-GB", {
  timeZone: TIME_ZONE,
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

export function intervalMinutesForHour(hour) {
  if (!Number.isInteger(hour) || hour < 0 || hour > 23) {
    throw new RangeError("Kyiv hour must be an integer from 0 to 23.");
  }
  return hour >= 1 && hour < 19 ? 5 : 3;
}

export function getKyivSchedule(scheduledTime) {
  const date = scheduledTime instanceof Date ? scheduledTime : new Date(scheduledTime);
  if (Number.isNaN(date.getTime())) {
    throw new TypeError("Cloudflare supplied an invalid scheduled time.");
  }

  const parts = kyivClock.formatToParts(date);
  const hour = Number(parts.find((part) => part.type === "hour")?.value);
  const minute = Number(parts.find((part) => part.type === "minute")?.value);
  return { hour, minute, intervalMinutes: intervalMinutesForHour(hour) };
}

export function shouldDispatchScheduleCheck({ hour, minute }) {
  if (!Number.isInteger(minute) || minute < 0 || minute > 59) {
    throw new RangeError("Kyiv minute must be an integer from 0 to 59.");
  }
  return minute % intervalMinutesForHour(hour) === 0;
}
