import { beforeEach, describe, expect, it, vi } from "vitest";
import { listTenants } from "@/services/api";
import { http } from "@/services/http";

describe("listTenants", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("includes tenants beyond the first 200-row page", async () => {
    const all = Array.from({ length: 206 }, (_, i) => ({ id: `tn_${i + 1}` }));
    const getPaged = vi.spyOn(http, "getPaged").mockImplementation(async (path: string) => {
      const page = Number(new URLSearchParams(path.split("?")[1]).get("page") ?? 1);
      return {
        items: all.slice((page - 1) * 200, page * 200),
        meta: { page, pageSize: 200, total: all.length, totalPages: 2 },
      } as never;
    });

    const tenants = await listTenants();

    expect(tenants).toHaveLength(206);
    expect(tenants[205].id).toBe("tn_206");
    expect(getPaged).toHaveBeenCalledTimes(2);
  });
});
