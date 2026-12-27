import { expect, test } from "vitest";
import { folderName } from "../../src/contexts/job_orchestration/features/lotes/files";
import { touching } from "../../src/contexts/job_orchestration/features/lotes/history";
import { day, how } from "../../src/contexts/job_orchestration/features/lotes/result";
import type { LotResultPhoto, PastLot } from "../../src/contexts/operator_experience/contracts/openapi/generated";

const lot = (lotName: string, sheets: string[], sheetNames: string[]) => ({ lotName, found: { sheets, sheetNames } }) as unknown as PastLot;
const lots = [lot("um", ["2336", "2337"], ["SE-22-X-D-I", "SE-22-X-D-II"]), lot("dois", ["2520"], ["SF-21-X-B-III"]), { lotName: "sem pasta", found: null } as unknown as PastLot];
const names = (typed: string) => touching(lots, typed).map(each => each.lotName);

test("a sheet finds every lot that touches it, however it is typed", () => {
  expect(names("")).toEqual(["um", "dois", "sem pasta"]);
  expect(names("2337")).toEqual(["um"]);
  expect(names(" mi 2520 ")).toEqual(["dois"]);
  expect(names("se 22 x d i")).toEqual(["um"]);
  expect(names("233")).toEqual([]);
});

test("one line says which image gave the position and who matched it", () => {
  const photo = (given: Partial<LotResultPhoto>) => how({ state: "ready", provider: null, reference: null, acquired: null, matcher: null, ...given } as LotResultPhoto);
  expect(photo({ provider: "Landsat 4/5 TM", acquired: "1984-07-29", matcher: "disk-lightglue" })).toBe("Landsat de 1984, casada por IA");
  expect(photo({ provider: "INPE — CBERS-4A WPM", acquired: "2023-01-02", matcher: "classico" })).toBe("CBERS de 2023, casada sem IA");
  expect(photo({ reference: "fotos vizinhas do lote", matcher: "loftr" })).toBe("Fotos vizinhas já prontas, casada por IA");
  expect(photo({})).toBe("Não registrado");
});

test("dates and names of folders are written as Windows and people take them", () => {
  expect(day("1964-08-07")).toBe("07/08/1964");
  expect(day("1964")).toBe("1964");
  expect(folderName("AST: Piracanjuba / Lote 1.")).toBe("AST_ Piracanjuba _ Lote 1");
});
