import { expect, test } from "vitest";
import { drawing, shade } from "../../src/contexts/job_orchestration/features/lotes/search-map";

test("a sheet is grey until it is seen, and greener the more points agreed", () => {
  expect([-1, 0, 9, 10, 30, 99, 444].map(shade)).toEqual([0, 1, 1, 2, 3, 3, 4]);
});

test("the grid is drawn with the north up and nothing outside of it", () => {
  const { paths, box } = drawing({ cells: [[-100, -34, -1], [-99, -33, 444]] });
  expect(paths[0]).toBe("M-100 33h.9v.9h-.9z");
  expect(paths[4]).toBe("M-99 32h.9v.9h-.9z");
  expect(box).toEqual([-101, 31, 4, 4]);
});
