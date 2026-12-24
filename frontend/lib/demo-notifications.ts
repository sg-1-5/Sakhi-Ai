export type ReminderKind = "period" | "observation" | "follow_up";
export type ReminderPreference = {
  optedIn: boolean;
  kinds: Record<ReminderKind, boolean>;
  timezone: string;
  quietStart: string;
  quietEnd: string;
};
export type PreviewReminder = {
  id: ReminderKind;
  title: string;
  read: boolean;
  cancelled: boolean;
};

export const initialPreference = (): ReminderPreference => ({
  optedIn: false,
  kinds: { period: false, observation: false, follow_up: false },
  timezone: "UTC",
  quietStart: "22:00",
  quietEnd: "08:00",
});

export function validatePreference(value: ReminderPreference): string | null {
  try { new Intl.DateTimeFormat("en", { timeZone: value.timezone }).format(new Date()); }
  catch { return "Enter a valid IANA time zone."; }
  const clock = /^(?:[01]\d|2[0-3]):[0-5]\d$/;
  if (!clock.test(value.quietStart) || !clock.test(value.quietEnd) || value.quietStart === value.quietEnd) {
    return "Choose different, valid quiet-hour start and end times.";
  }
  return null;
}

const previewTitles: Record<ReminderKind, string> = {
  period: "Period check-in preview",
  observation: "Observation check-in preview",
  follow_up: "Follow-up check-in preview",
};

// Preview entries have no delivery time, health details, account ID or transport.
export function buildReminderPreview(value: ReminderPreference): PreviewReminder[] {
  if (!value.optedIn || validatePreference(value)) return [];
  return (Object.keys(previewTitles) as ReminderKind[])
    .filter(kind => value.kinds[kind])
    .map(kind => ({ id: kind, title: previewTitles[kind], read: false, cancelled: false }));
}

export function updatePreview(
  items: PreviewReminder[], id: ReminderKind, action: "read" | "cancel",
): PreviewReminder[] {
  return items.map(item => item.id === id
    ? { ...item, read: action === "read" ? true : item.read, cancelled: action === "cancel" ? true : item.cancelled }
    : item);
}
