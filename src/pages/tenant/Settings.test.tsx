import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Settings from "@/pages/tenant/Settings";
import * as api from "@/services/api";

/* The dates and the timezone choice on the Settings page: India time is the
   product's own clock, so it leads the timezone list and is the selection
   when nothing is stored; holidays are calendar days shown as DD-MM-YYYY. */

vi.mock("@/services/api", () => ({
  getTenantProfile: vi.fn(),
  getTenantSettings: vi.fn(),
  listLanguages: vi.fn(),
  saveTenantProfile: vi.fn(),
  saveTenantSettings: vi.fn(),
}));
vi.mock("@/state/AppContext", () => ({
  useApp: () => ({ toast: vi.fn(), hasPermission: () => true }),
}));
// The natural-conversation editor has its own tests and no dates.
vi.mock("@/components/HumanSpeechSettings", () => ({
  HumanSpeechSettingsEditor: () => null,
  validateHumanSpeechOverrides: () => [],
}));

const PROFILE = {
  displayName: "Acme", website: "", contactName: "", contactEmail: "", contactPhone: "",
  address: "", country: "India", timezone: "", supportEmail: "", supportPhone: "",
  planName: "Growth", subscriptionStatus: "active", dataRegionName: "Mumbai",
  dataRegionInfrastructureReady: true, code: "acme", status: "active",
};

const SETTINGS = {
  tenantId: "tn_a", displayName: "Acme", timezone: "", defaultLanguages: ["en-IN"],
  branding: {}, businessHours: {},
  holidays: [{ name: "Christmas", date: "2026-12-25" }, { name: "New Year", date: "2027-01-01" }],
  notifications: [{ id: "n1", label: "Escalation alerts", enabled: false }],
  security: {}, retentionDays: 90, humanSpeech: {},
};

const EXISTING_ZONES = [
  "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "Europe/London", "Europe/Berlin",
];

const optionsOf = (select: HTMLElement) => within(select).getAllByRole("option").map((o) => o.textContent);

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getTenantProfile).mockResolvedValue(PROFILE as never);
  vi.mocked(api.getTenantSettings).mockResolvedValue(SETTINGS as never);
  vi.mocked(api.listLanguages).mockResolvedValue([] as never);
  vi.mocked(api.saveTenantSettings).mockImplementation(async (form) => form as never);
  vi.mocked(api.saveTenantProfile).mockImplementation(async (form) => ({ ...PROFILE, ...form }) as never);
});

async function openWorkspace(user: ReturnType<typeof userEvent.setup>) {
  render(<Settings />);
  await user.click(screen.getByText("Workspace settings"));
  return screen.findByLabelText(/Default timezone/);
}

describe("Settings — timezone list", () => {
  it("offers Asia/Kolkata first and selects it when the organization profile stores no timezone", async () => {
    render(<Settings />);
    const select = await screen.findByLabelText(/Time zone/);
    expect(optionsOf(select)).toEqual(["Asia/Kolkata", ...EXISTING_ZONES]);
    expect(select).toHaveValue("Asia/Kolkata");
  });

  it("offers Asia/Kolkata first and selects it when the workspace settings store no timezone", async () => {
    const select = await openWorkspace(userEvent.setup());
    expect(optionsOf(select)).toEqual(["Asia/Kolkata", ...EXISTING_ZONES]);
    expect(select).toHaveValue("Asia/Kolkata");
    // Nothing was edited yet: the default selection alone is not a change to save.
    expect(screen.getByRole("button", { name: "Saved" })).toBeDisabled();
  });

  it("keeps a stored timezone selected, including one that is not in the list", async () => {
    vi.mocked(api.getTenantSettings).mockResolvedValue({ ...SETTINGS, timezone: "Europe/London" } as never);
    const user = userEvent.setup();
    const { unmount } = render(<Settings />);
    await user.click(screen.getByText("Workspace settings"));
    expect(await screen.findByLabelText(/Default timezone/)).toHaveValue("Europe/London");
    unmount();

    // The API stores a saved "UTC" as "Etc/UTC": whatever it returns stays selectable.
    vi.mocked(api.getTenantSettings).mockResolvedValue({ ...SETTINGS, timezone: "Etc/UTC" } as never);
    const select = await openWorkspace(user);
    expect(select).toHaveValue("Etc/UTC");
    expect(optionsOf(select)).toEqual(["Etc/UTC", "Asia/Kolkata", ...EXISTING_ZONES]);
  });

  it("saves the timezone the form shows (Asia/Kolkata) with the next change", async () => {
    const user = userEvent.setup();
    await openWorkspace(user);
    await user.click(screen.getByRole("switch", { name: "Escalation alerts" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.saveTenantSettings).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.saveTenantSettings).mock.calls[0][0]).toMatchObject({ timezone: "Asia/Kolkata" });
  });
});

describe("Settings — holidays are calendar days", () => {
  it("shows a holiday as DD-MM-YYYY, the day that was stored, on every device", async () => {
    await openWorkspace(userEvent.setup());
    // A date-only value is a day, not an instant: 2026-12-25 is the 25th in
    // every zone (it used to show the 24th west of UTC).
    const christmas = screen.getByText("Christmas").closest(".row-between")!;
    expect(within(christmas as HTMLElement).getByText("25-12-2026")).toBeInTheDocument();
    const newYear = screen.getByText("New Year").closest(".row-between")!;
    expect(within(newYear as HTMLElement).getByText("01-01-2027")).toBeInTheDocument();
  });

  it("keeps the day typed into the date field as the day key that is saved", async () => {
    const user = userEvent.setup();
    await openWorkspace(user);
    await user.click(screen.getByRole("button", { name: "Add holiday" }));
    await user.type(screen.getByPlaceholderText("Holiday name"), "Republic Day");
    fireEvent.change(document.querySelector('input[type="date"]')!, { target: { value: "2027-01-26" } });
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(screen.getByText("26-01-2027")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.saveTenantSettings).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.saveTenantSettings).mock.calls[0][0].holidays).toContainEqual({ name: "Republic Day", date: "2027-01-26" });
  });
});
