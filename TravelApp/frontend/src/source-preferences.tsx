import { useState } from "react";
import type { Preferences, Project } from "./model";

export const emptyPreferences: Preferences = { pinned: [], excluded: [] };

export function SourcePreferences({ project, media, patch, action, disabled }: {
  project: Project; media: string; patch(body: object): Promise<void>;
  action(operation: () => Promise<void>): Promise<void>; disabled: boolean;
}) {
  const [pending, setPending] = useState(false);
  const preferences = project.settings.preferences ?? emptyPreferences;

  function toggle(key: keyof Preferences) {
    const opposite = key === "pinned" ? "excluded" : "pinned";
    const present = preferences[key].includes(media);
    setPending(true);
    void action(async () => {
      try {
        await patch({ settings: { preferences: {
          [key]: present ? preferences[key].filter(id => id !== media) : [...preferences[key], media],
          [opposite]: present ? preferences[opposite] : preferences[opposite].filter(id => id !== media),
        } } });
      } finally { setPending(false); }
    });
  }

  return <>
    <button disabled={disabled || pending} onClick={() => toggle("pinned")}>
      {preferences.pinned.includes(media) ? "Unpin" : "Pin"}</button>
    <button disabled={disabled || pending} onClick={() => toggle("excluded")}>
      {preferences.excluded.includes(media) ? "Restore to sampling" : "Exclude"}</button>
  </>;
}
