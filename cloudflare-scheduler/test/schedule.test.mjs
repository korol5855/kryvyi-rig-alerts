import assert from "node:assert/strict";
import test from "node:test";
import { getKyivSchedule, shouldDispatchScheduleCheck } from "../src/schedule.mjs";

test("01:00 starts the five-minute schedule refresh window", () => {
  const time = getKyivSchedule("2026-12-28T23:00:00.000Z");
  assert.deepEqual(time, { hour: 1, minute: 0, intervalMinutes: 5 });
  assert.equal(shouldDispatchScheduleCheck(time), true);
});

test("the daytime schedule refreshes only on five-minute boundaries", () => {
  const due = getKyivSchedule("2026-12-28T15:55:00.000Z");
  const notDue = getKyivSchedule("2026-12-28T15:56:00.000Z");
  assert.deepEqual(due, { hour: 17, minute: 55, intervalMinutes: 5 });
  assert.equal(shouldDispatchScheduleCheck(due), true);
  assert.equal(shouldDispatchScheduleCheck(notDue), false);
});

test("19:00 switches to the three-minute refresh window", () => {
  const time = getKyivSchedule("2026-12-28T17:00:00.000Z");
  assert.deepEqual(time, { hour: 19, minute: 0, intervalMinutes: 3 });
  assert.equal(shouldDispatchScheduleCheck(time), true);
});

test("the three-minute window includes midnight and ends at 01:00", () => {
  const due = getKyivSchedule("2026-12-28T22:57:00.000Z");
  const notDue = getKyivSchedule("2026-12-28T22:58:00.000Z");
  const nextWindow = getKyivSchedule("2026-12-28T23:00:00.000Z");
  assert.deepEqual(due, { hour: 0, minute: 57, intervalMinutes: 3 });
  assert.equal(shouldDispatchScheduleCheck(due), true);
  assert.equal(shouldDispatchScheduleCheck(notDue), false);
  assert.deepEqual(nextWindow, { hour: 1, minute: 0, intervalMinutes: 5 });
});

test("the cadence follows Kyiv local time during summer time as well", () => {
  const beforeSwitch = getKyivSchedule("2026-07-01T15:00:00.000Z");
  const afterSwitch = getKyivSchedule("2026-07-01T16:00:00.000Z");
  assert.equal(beforeSwitch.hour, 18);
  assert.equal(beforeSwitch.intervalMinutes, 5);
  assert.equal(afterSwitch.hour, 19);
  assert.equal(afterSwitch.intervalMinutes, 3);
});
