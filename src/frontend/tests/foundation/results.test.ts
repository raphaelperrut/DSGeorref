import { expect, test } from "vitest";
import { told } from "../../src/contexts/job_orchestration/features/lotes/compare";
import { folderName } from "../../src/contexts/job_orchestration/features/lotes/files";
import { asked } from "../../src/contexts/job_orchestration/features/lotes/gather";
import { listAddress } from "../../src/contexts/job_orchestration/features/lotes/history";
import { refused } from "../../src/contexts/job_orchestration/features/lotes/moved";
import { day, how } from "../../src/contexts/job_orchestration/features/lotes/result";
import type { LotResultPhoto, PhotoEvent } from "../../src/contexts/operator_experience/contracts/openapi/generated";

test("the list has the same search as the screen", () => {
  expect(listAddress("/api/v1", "csv", "")).toBe("/api/v1/lot-history/list?format=csv");
  expect(listAddress("/api/v1", "gpkg", "foto 1&2")).toBe("/api/v1/lot-history/list?format=gpkg&search=foto+1%262");
});

test("a folder that is not taken says why, and names the file", () => {
  expect(refused("lot_refused", "folder_not_of_lot", "")).toMatch(/^Esta não é a pasta deste lote/);
  expect(refused("lot_refused", "folder_changed:georreferenciadas/a.tif", "")).toContain(": georreferenciadas/a.tif.");
  expect(refused("not_found", "folderEntryId", "")).toBe("Esta pasta não foi encontrada no servidor.");
  expect(refused("offline", "", "sem rede")).toBe("sem rede");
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

test("the marked lots are all asked for, and the history of a photo says who did what", () => {
  expect(asked(["a", "b"], "best")).toBe("lot=a&lot=b&photos=best");
  const event = (given: Partial<PhotoEvent>) => told({ at: "2027-01-01T15:00:00Z", lotName: "Lote 1", by: null, errorMeters: null, ...given } as PhotoEvent);
  expect(event({ kind: "processed", errorMeters: 43.13 })).toMatch(/processada no Lote 1, erro de cerca de 43,1 m$/);
  expect(event({ kind: "chosen", by: "Cap Perrut" })).toMatch(/: Cap Perrut escolheu a do Lote 1$/);
});
